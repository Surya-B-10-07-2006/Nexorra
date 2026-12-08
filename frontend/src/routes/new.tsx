import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { apiFetch, apiBaseUrl, apiToken, dataUrlToBlob, rememberGpu } from "@/lib/api";
import {
  analyzeFiles,
  attachAssets,
  correctLabel,
  enqueueJob,
  getProject,
  jobOf,
  projectAssets,
  recoverStale,
} from "@/lib/studio";

export const Route = createFileRoute("/new")({
  validateSearch: (s: Record<string, unknown>) => ({
    project: typeof s.project === "string" ? s.project : "",
  }),
  component: NewPage,
});

function NewPage() {
  const { project: projectId } = Route.useSearch();
  const ready = useReady();
  useStudio();
  const navigate = useNavigate();
  const project = ready ? getProject(projectId) : null;
  const assets = ready && project ? projectAssets(project.id) : [];
  const job = ready && project ? jobOf(project.id) : null;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [label, setLabel] = useState("");
  const [gpuNote, setGpuNote] = useState("");

  useEffect(() => {
    if (!ready || !projectId) return;
    recoverStale();
    const t = window.setInterval(() => {
      const j = jobOf(projectId);
      if (j?.status === "done" && j.versionId) {
        navigate({ to: "/model", search: { version: j.versionId, asset: "", job: "" } });
      }
    }, 3000);
    return () => window.clearInterval(t);
  }, [ready, projectId, navigate, job?.status, job?.versionId]);

  useEffect(() => {
    if (assets[0] && !label) setLabel(assets[0].label);
  }, [assets, label]);

  async function onFiles(list: FileList | null) {
    if (!list || !project) return;
    setBusy(true);
    setError("");
    try {
      const result = await analyzeFiles([...list]);
      if (result.error) {
        setError(result.error.message);
        return;
      }
      const saved = attachAssets(project.id, result.ok);
      setLabel(saved[0]?.label ?? "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function generateOnGpu() {
    if (!project) return;
    setError("");
    setGpuNote("");

    // Step 0: auth guard
    const token = await apiToken();
    if (!token) {
      setError("Sign in required");
      void navigate({ to: "/login", search: { mode: "login" } });
      return;
    }

    // Step 1: backend reachability
    const apiUrl = apiBaseUrl();
    try {
      await apiFetch("/health");
    } catch (e) {
      setError(`Backend not reachable at ${apiUrl}: ${e instanceof Error ? e.message : String(e)}`);
      return;
    }

    // Step 2: POST /projects
    let created: { id: string };
    try {
      created = (await apiFetch("/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: project.name }),
      })) as { id: string };
    } catch (e) {
      setError(`POST /projects failed: ${e instanceof Error ? e.message : String(e)}`);
      return;
    }

    // Step 3: dataUrlToBlob + POST /projects/{id}/assets
    let assetId: string;
    try {
      const body = new FormData();
      for (const asset of assets) {
        const blob = await dataUrlToBlob(asset.dataUrl);
        body.append("files", blob, asset.name.toLowerCase().endsWith(".png") ? asset.name : "photo.jpg");
      }
      const uploaded = (await apiFetch(`/projects/${created.id}/assets`, { method: "POST", body })) as {
        assets: { id: string }[];
      };
      const id = uploaded.assets[0]?.id;
      if (!id) throw new Error("The API did not return an asset id.");
      assetId = id;
    } catch (e) {
      setError(`POST /projects/${created.id}/assets failed: ${e instanceof Error ? e.message : String(e)}`);
      return;
    }

    // Step 4 (optional): save label
    if (label) {
      try {
        await apiFetch(`/assets/${assetId}/label`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ label }),
        });
      } catch (e) {
        setError(`POST /assets/${assetId}/label failed: ${e instanceof Error ? e.message : String(e)}`);
        return;
      }
    }

    // Step 5: POST /assets/{id}/generate
    let queued: { job_id: string };
    try {
      queued = (await apiFetch(`/assets/${assetId}/generate`, { method: "POST" })) as { job_id: string };
    } catch (e) {
      setError(`POST /assets/${assetId}/generate failed: ${e instanceof Error ? e.message : String(e)}`);
      return;
    }

    rememberGpu(assetId, queued.job_id);
    window.location.assign(`/model?asset=${assetId}&job=${queued.job_id}`);
  }

  return (
    <Shell>
      {!project ? (
        <div className="glass mx-auto max-w-md p-6 text-center">
          <h1 className="text-xl font-semibold text-fg">Project not found</h1>
          <p className="mt-2 text-sm text-muted">That project is not on this account.</p>
          <Link to="/dashboard" className="btn btn-primary mt-5">
            Back to dashboard
          </Link>
        </div>
      ) : (
        <div className="grid gap-6">
          <div>
            <h1 className="text-3xl text-fg">{project.name}</h1>
            <p className="text-muted">PNG, JPG, or WEBP, 1–8 files, 128–8000 px and up to 25 MB.</p>
          </div>
          <label className="glass block cursor-pointer p-8 text-center">
            <span className="text-fg">Drop photos or tap to choose</span>
            <span className="mt-1 block text-sm text-muted">Camera roll works on a phone. All files are checked together.</span>
            <input
              className="sr-only"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              multiple
              capture="environment"
              onChange={(e) => onFiles(e.target.files)}
            />
          </label>
          {busy ? <div className="skel h-24 w-full" /> : null}
          {error ? <p className="text-sm text-danger">{error}</p> : null}
          <div className="grid gap-3 sm:grid-cols-2">
            {assets.map((a) => (
              <article key={a.id} className="glass grid grid-cols-[96px_1fr] gap-3 p-3">
                <img src={a.dataUrl} alt="" className="h-24 w-24 rounded-lg object-cover" />
                <div>
                  <p className="text-fg">
                    Quality {a.scores.total}
                    <span className="text-muted">
                      {" "}
                      · {a.width}×{a.height}
                    </span>
                  </p>
                  <p className="text-xs text-muted">
                    Blur {a.scores.blur} · Light {a.scores.lighting} · Glare {a.scores.glare} · Frame {a.scores.framing}
                  </p>
                  <p className="mt-1 text-sm text-muted">{a.scores.tips[0]}</p>
                </div>
              </article>
            ))}
          </div>
          {assets.length > 0 ? (
            <div className="glass p-4">
              <p className="text-sm text-muted">
                Suggested label · confidence {Math.round((assets[0]?.confidence ?? 0) * 100)}%. Correct it before a GPU job so OpenCLIP will not overwrite it.
              </p>
              <div className="mt-2 flex flex-col gap-2 sm:flex-row">
                <input className="field" value={label} onChange={(e) => setLabel(e.target.value)} />
                <button className="btn btn-ghost" type="button" onClick={() => correctLabel(project.id, label)}>
                  Save label
                </button>
                <button className="btn btn-primary" type="button" onClick={() => void generateOnGpu()}>
                  Generate on GPU
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  disabled={job?.status === "running" || job?.status === "queued"}
                  onClick={() => {
                    setError("");
                    try {
                      enqueueJob(project.id);
                    } catch (e) {
                      setError(e instanceof Error ? e.message : "Could not start.");
                    }
                  }}
                >
                  Estimate in browser
                </button>
              </div>
              {gpuNote ? <p className="mt-2 text-sm text-muted">{gpuNote}</p> : null}
            </div>
          ) : null}
          {job ? (
            <div className="glass p-4">
              <p className="text-fg">
                Preview (not reconstructed) · {job.stage} · {job.percent}%
              </p>
              <div className="mt-2 h-2 overflow-hidden rounded-full bg-bg">
                <div className="h-full bg-primary" style={{ width: `${job.percent}%` }} />
              </div>
              <p className="mt-2 text-sm text-muted">
                Status {job.status}
                {job.retries ? ` · retries ${job.retries}/3` : ""}
              </p>
              {job.error ? <p className="mt-1 text-sm text-danger">{job.error}</p> : null}
            </div>
          ) : null}
        </div>
      )}
    </Shell>
  );
}
