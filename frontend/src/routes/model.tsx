import { createFileRoute, Link } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { apiBaseUrl, apiFetch, apiToken, downloadServerExport, lastGpu } from "@/lib/api";
import { pollJobUntilDone, resolveActiveJobId, type JobPollView } from "@/lib/gpu-flow";
import {
  currentUser,
  exportCheck,
  getVersion,
  projectVersions,
  saveMaterial,
  type ExportFormat,
  type Material,
} from "@/lib/studio";

const ModelViewer = lazy(() => import("@/components/viewer").then((m) => ({ default: m.ModelViewer })));

export const Route = createFileRoute("/model")({
  validateSearch: (s: Record<string, unknown>) => ({
    version: typeof s.version === "string" ? s.version : "",
    asset: typeof s.asset === "string" ? s.asset : "",
    job: typeof s.job === "string" ? s.job : "",
  }),
  component: ModelPage,
});

function ModelPage() {
  const { version: versionId, asset: assetFromSearch, job: jobFromSearch } = Route.useSearch();
  const ready = useReady();
  useStudio();
  const version = ready ? getVersion(versionId) : null;
  const user = ready ? currentUser() : null;
  const [overlay, setOverlay] = useState(false);
  const [material, setMaterial] = useState<Material | null>(null);
  const [glbData, setGlbData] = useState<ArrayBuffer | null>(null);
  const [confidenceData, setConfidenceData] = useState<Float32Array | null>(null);
  const [jobStatus, setJobStatus] = useState<string>("");
  const [jobError, setJobError] = useState<string>("");
  const mat = material ?? version?.material ?? { tint: "#d6d3d1", roughness: 0.55, metalness: 0.08 };
  const format: ExportFormat = user?.exportFormat ?? "glb";
  const checks = exportCheck(format, user?.units ?? "cm");
  const siblings = version ? projectVersions(version.projectId) : [];

  const storedGpu = !version ? lastGpu() : null;
  const activeAssetId = assetFromSearch || storedGpu?.assetId || "";
  const activeJobId = resolveActiveJobId(jobFromSearch, storedGpu?.jobId);

  useEffect(() => {
    if (!activeAssetId) return;
    let cancelled = false;

    async function loadGlb() {
      const headers = new Headers();
      const token = await apiToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const response = await fetch(`${apiBaseUrl()}/assets/${activeAssetId}/model`, { headers });
      if (!response.ok) throw new Error(`Server GLB not ready (${response.status}).`);
      const buf = await response.arrayBuffer();
      let parsedConfidence: Float32Array | null = null;
      try {
        const confRes = await fetch(`${apiBaseUrl()}/assets/${activeAssetId}/confidence`, { headers });
        if (confRes.ok) {
          const confBuf = await confRes.arrayBuffer();
          if (confBuf.byteLength > 0 && confBuf.byteLength % 4 === 0) {
            parsedConfidence = new Float32Array(confBuf);
          }
        }
      } catch {
        parsedConfidence = null;
      }
      if (!cancelled) {
        setGlbData(buf);
        setConfidenceData(parsedConfidence);
        setJobStatus("Reconstructed GLB loaded");
      }
    }

    async function pollAndLoad() {
      setJobError("");
      if (!activeJobId) {
        try {
          await loadGlb();
        } catch (e) {
          if (!cancelled) setJobError(e instanceof Error ? e.message : "Could not load GLB.");
        }
        return;
      }

      await pollJobUntilDone({
        fetchJob: () => apiFetch(`/jobs/${activeJobId}`) as Promise<JobPollView>,
        loadGlb,
        onStatus: (status) => {
          if (!cancelled) setJobStatus(status);
        },
        onError: (err) => {
          if (!cancelled) setJobError(err);
        },
        isCancelled: () => cancelled,
      });
    }

    void pollAndLoad();
    return () => {
      cancelled = true;
    };
  }, [activeAssetId, activeJobId]);

  async function downloadServerGlb() {
    const assetId = activeAssetId || lastGpu()?.assetId;
    if (!assetId) return;
    const headers = new Headers();
    const token = await apiToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(`${apiBaseUrl()}/assets/${assetId}/model`, { headers });
    if (!response.ok) throw new Error("Server GLB is not ready.");
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "model.glb";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <Shell>
      {!version && !activeAssetId ? (
        <div className="glass mx-auto max-w-md p-6 text-center">
          <h1 className="text-xl font-semibold text-fg">Model not found</h1>
          <p className="mt-2 text-sm text-muted">
            That model version or asset is not available on this account.
          </p>
          <Link to="/dashboard" className="btn btn-primary mt-5">
            Back to dashboard
          </Link>
        </div>
      ) : !version ? (
        <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
          <div className="glass h-[70vh] min-h-80 overflow-hidden">
            {glbData ? (
              <Suspense fallback={<div className="skel h-full w-full" />}>
                <ModelViewer
                  glbData={glbData}
                  material={mat}
                  confidenceOverlay={overlay}
                  confidenceData={confidenceData}
                />
              </Suspense>
            ) : (
              <div className="flex h-full items-center justify-center p-6 text-center text-muted">
                {jobError ? <span className="text-danger">{jobError}</span> : jobStatus || "Waiting for worker output…"}
              </div>
            )}
          </div>
          <aside className="glass h-fit p-4">
            <h1 className="text-2xl text-fg">Reconstructed model</h1>
            <p className="mt-1 text-sm text-muted">Asset {activeAssetId}</p>
            {jobStatus ? <p className="mt-2 text-sm text-primary">{jobStatus}</p> : null}
            {jobError ? <p className="mt-2 text-sm text-danger">{jobError}</p> : null}
            {glbData ? (
              confidenceData ? (
                <div className="mt-3 space-y-1.5">
                  <label className="flex items-center gap-2 text-sm text-fg">
                    <input type="checkbox" checked={overlay} onChange={(e) => setOverlay(e.target.checked)} />
                    Confidence overlay (teal observed · amber AI-inferred)
                  </label>
                  {overlay ? (
                    <p className="text-xs text-muted">
                      Teal surfaces were observed in your photo; pale amber surfaces (such as the back or occluded interior) are AI-inferred rather than captured geometry.
                    </p>
                  ) : null}
                </div>
              ) : (
                <p className="mt-3 text-xs text-muted">Confidence data unavailable for this model.</p>
              )
            ) : null}
            <div className="mt-4 flex flex-wrap gap-2">
              <button
                className="btn btn-primary"
                onClick={() => void downloadServerExport(activeAssetId, "model.glb").catch((e) => alert(e instanceof Error ? e.message : "No server GLB"))}
              >
                Export GLB
              </button>
              <button
                className="btn btn-ghost"
                onClick={() => void downloadServerExport(activeAssetId, "model.obj").catch((e) => alert(e instanceof Error ? e.message : "No server OBJ"))}
              >
                Export OBJ
              </button>
              <button
                className="btn btn-ghost"
                onClick={() => void downloadServerExport(activeAssetId, "model.stl").catch((e) => alert(e instanceof Error ? e.message : "No server STL"))}
              >
                Export STL
              </button>
            </div>
          </aside>
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
          <div className="glass h-[70vh] min-h-80 overflow-hidden">
            {glbData ? (
              <Suspense fallback={<div className="skel h-full w-full" />}>
                <ModelViewer
                  glbData={glbData}
                  material={mat}
                  confidenceOverlay={overlay}
                  confidenceData={confidenceData}
                />
              </Suspense>
            ) : (
              <div className="flex h-full items-center justify-center p-6 text-center text-muted">
                {jobError ? <span className="text-danger">{jobError}</span> : jobStatus || "Waiting for GPU model…"}
              </div>
            )}
          </div>
          <aside className="grid gap-4">
            <div className="glass p-4">
              <h1 className="text-2xl text-fg">{version.label}</h1>
              <p className="mt-1 text-sm text-muted">
                {glbData ? "Reconstructed GLB loaded." : "No GPU-reconstructed GLB loaded for this version."}
              </p>
              {confidenceData ? (
                <div className="mt-3 space-y-1.5">
                  <label className="flex items-center gap-2 text-sm text-fg">
                    <input type="checkbox" checked={overlay} onChange={(e) => setOverlay(e.target.checked)} />
                    Confidence overlay (teal observed · amber AI-inferred)
                  </label>
                  {overlay ? (
                    <p className="text-xs text-muted">
                      Teal surfaces were observed in your photo; pale amber surfaces (such as the back or occluded interior) are AI-inferred rather than captured geometry.
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>
            <div className="glass p-4">
              <h2 className="text-lg text-fg">Material</h2>
              <label className="mt-2 block text-sm text-muted">
                Tint
                <input className="field mt-1" type="color" value={mat.tint} onChange={(e) => setMaterial({ ...mat, tint: e.target.value })} />
              </label>
              <label className="mt-2 block text-sm text-muted">
                Roughness {mat.roughness.toFixed(2)}
                <input className="w-full" type="range" min={0} max={1} step={0.01} value={mat.roughness} onChange={(e) => setMaterial({ ...mat, roughness: Number(e.target.value) })} />
              </label>
              <label className="mt-2 block text-sm text-muted">
                Metalness {mat.metalness.toFixed(2)}
                <input className="w-full" type="range" min={0} max={1} step={0.01} value={mat.metalness} onChange={(e) => setMaterial({ ...mat, metalness: Number(e.target.value) })} />
              </label>
              <button
                className="btn btn-ghost mt-3 w-full"
                onClick={() => {
                  const next = saveMaterial(version.id, mat);
                  setMaterial(null);
                  window.history.replaceState(null, "", `/model?version=${next.id}`);
                  window.location.assign(`/model?version=${next.id}`);
                }}
              >
                Save as new version
              </button>
            </div>
            <div className="glass p-4">
              <h2 className="text-lg text-fg">Export check</h2>
              <ul className="mt-2 grid gap-1 text-sm">
                {checks.map((c) => (
                  <li key={c.text} className={c.level === "pass" ? "text-primary" : "text-warn"}>
                    {c.level === "pass" ? "Pass" : "Warning"} · {c.text}
                  </li>
                ))}
              </ul>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  className="btn btn-primary"
                  onClick={() => {
                    void downloadServerGlb().catch((e) => alert(e instanceof Error ? e.message : "No server GLB"));
                  }}
                >
                  GLB from GPU
                </button>
              </div>
              <p className="mt-2 text-xs text-muted">
                Exports use the GPU-reconstructed mesh from the worker.
              </p>
            </div>
            <div className="glass p-4">
              <h2 className="text-lg text-fg">Versions</h2>
              <ul className="mt-2 grid gap-1 text-sm">
                {siblings.map((v) => (
                  <li key={v.id}>
                    <Link to="/model" search={{ version: v.id, asset: "", job: "" }} className="text-primary">
                      {new Date(v.createdAt).toLocaleString()}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          </aside>
        </div>
      )}
    </Shell>
  );
}
