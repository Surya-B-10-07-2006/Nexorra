import { createFileRoute, Link } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { apiBaseUrl, apiFetch, apiToken, downloadServerExport, lastGpu } from "@/lib/api";
import { resolveActiveJobId, watchJobWithRealtime, type JobPollView, type MatchScore } from "@/lib/gpu-flow";
import { getSupabaseClient } from "@/lib/supabase";
import {
  currentUser,
  exportCheck,
  getVersion,
  projectVersions,
  saveMaterial,
  type ExportFormat,
  type Material,
} from "@/lib/studio";

import type { RenderMode, ViewerMeshStats, QualityReport } from "@/components/viewer";

const ModelViewer = lazy(() => import("@/components/viewer").then((m) => ({ default: m.ModelViewer })));
const ProcessingStudio = lazy(() =>
  import("@/components/processing-studio").then((m) => ({ default: m.ProcessingStudio })),
);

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
  const [liveStage, setLiveStage] = useState<string>("queued");
  const [livePercent, setLivePercent] = useState<number>(0);
  const [liveState, setLiveState] = useState<string>("queued");
  const [elapsedMs, setElapsedMs] = useState<number>(0);
  const [renderMode, setRenderMode] = useState<RenderMode>("textured");
  const [rotation, setRotation] = useState<[number, number, number]>([0, 0, 0]);
  const [resetSignal, setResetSignal] = useState<number>(0);
  const [meshStats, setMeshStats] = useState<ViewerMeshStats | null>(null);
  const [matchScore, setMatchScore] = useState<MatchScore | null>(null);
  const [qualityReport, setQualityReport] = useState<QualityReport | null>(null);
  const mat = material ?? version?.material ?? { tint: "#d6d3d1", roughness: 0.55, metalness: 0.08 };
  const format: ExportFormat = user?.exportFormat ?? "glb";
  const checks = exportCheck(
    format,
    user?.units ?? "cm",
    meshStats
      ? {
          vertices: meshStats.vertexCount,
          faces: meshStats.triangleCount,
          hasTextures: meshStats.hasTexture,
          hasVertexColors: meshStats.hasVertexColors,
        }
      : null,
  );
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

      // Load low-LOD first if available for fast initial render, then swap to high-LOD model.glb
      let highLoaded = false;
      const lowPromise = fetch(`${apiBaseUrl()}/assets/${activeAssetId}/export/model_low.glb`, { headers })
        .then(async (res) => {
          if (!res.ok) return;
          const lowBuf = await res.arrayBuffer();
          if (!cancelled && !highLoaded && lowBuf.byteLength > 0) {
            setGlbData(lowBuf);
            setJobStatus("Low-LOD preview loaded — loading full model…");
          }
        })
        .catch(() => {
          // Optional LOD — fall back silently to high-LOD model.glb
        });

      const response = await fetch(`${apiBaseUrl()}/assets/${activeAssetId}/model`, { headers });
      if (!response.ok) throw new Error(`Server GLB not ready (${response.status}).`);
      const buf = await response.arrayBuffer();
      highLoaded = true;
      await lowPromise;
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
      // Fetch quality report (non-blocking)
      try {
        const qrRes = await fetch(`${apiBaseUrl()}/assets/${activeAssetId}/quality-report`, { headers });
        if (qrRes.ok) {
          const qrJson = await qrRes.json() as QualityReport;
          if (!cancelled) setQualityReport(qrJson);
        }
      } catch {
        // quality report is optional
      }
    }

    let stopWatching: (() => void) | null = null;
    if (!activeJobId) {
      setJobError("");
      void loadGlb().catch((e) => {
        if (!cancelled) setJobError(e instanceof Error ? e.message : "Could not load GLB.");
      });
    } else {
      setJobError("");
      let supabaseClient = null;
      try {
        supabaseClient = getSupabaseClient();
      } catch {
        supabaseClient = null;
      }
      stopWatching = watchJobWithRealtime({
        jobId: activeJobId,
        supabaseClient,
        fetchJob: async () => (await apiFetch(`/jobs/${activeJobId}`)) as JobPollView,
        loadGlb,
        onUpdate: (view, elapsed) => {
          if (!cancelled) {
            setLiveStage(view.stage);
            setLivePercent(view.percent);
            setLiveState(view.status);
            setElapsedMs(elapsed);
            if (view.match_score) {
              setMatchScore(view.match_score);
            }
          }
        },
        onStatus: (status) => {
          if (!cancelled) setJobStatus(status);
        },
        onError: (err) => {
          if (!cancelled) setJobError(err);
        },
      });
    }

    return () => {
      cancelled = true;
      stopWatching?.();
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
                  renderMode={renderMode}
                  rotation={rotation}
                  resetSignal={resetSignal}
                  onMeshStats={setMeshStats}
                  qualityReport={qualityReport}
                />
              </Suspense>
            ) : (
              <Suspense fallback={<div className="skel h-full w-full" />}>
                <ProcessingStudio
                  stage={liveStage}
                  percent={livePercent}
                  status={liveState}
                  elapsedMs={elapsedMs}
                  error={jobError}
                />
              </Suspense>
            )}
          </div>
          <aside className="glass h-fit space-y-4 p-4">
            <div>
              <h1 className="text-2xl text-fg">Reconstructed model</h1>
              <p className="mt-1 text-sm text-muted">Asset {activeAssetId}</p>
              {jobStatus ? <p className="mt-2 text-sm text-primary">{jobStatus}</p> : null}
              {jobError ? <p className="mt-2 text-sm text-danger">{jobError}</p> : null}
            </div>
            {glbData ? (
              <div className="space-y-3 border-t border-border pt-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-muted">Render mode</span>
                  <div className="flex gap-1">
                    {(["textured", "solid", "wireframe"] as const).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => setRenderMode(mode)}
                        className={`rounded-md px-2 py-1 text-xs capitalize ${
                          renderMode === mode ? "bg-primary text-white" : "bg-surface-2 text-muted"
                        }`}
                      >
                        {mode}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="space-y-1.5 text-xs text-muted">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold uppercase tracking-wider">Orientation (deg)</span>
                    <button
                      type="button"
                      className="text-primary underline"
                      onClick={() => {
                        setRotation([0, 0, 0]);
                        setResetSignal((s) => s + 1);
                      }}
                    >
                      Reset view
                    </button>
                  </div>
                  {(["X", "Y", "Z"] as const).map((axis, idx) => (
                    <label key={axis} className="flex items-center gap-2">
                      <span className="w-4">{axis}</span>
                      <input
                        className="w-full"
                        type="range"
                        min={-180}
                        max={180}
                        step={5}
                        value={rotation[idx]}
                        onChange={(e) => {
                          const next: [number, number, number] = [...rotation];
                          next[idx] = Number(e.target.value);
                          setRotation(next);
                        }}
                      />
                      <span className="w-9 text-right">{rotation[idx]}°</span>
                    </label>
                  ))}
                </div>
                {meshStats ? (
                  <div className="rounded-lg bg-surface-2/70 p-2.5 text-xs text-muted">
                    <p className="font-semibold text-fg">Mesh statistics</p>
                    <p>
                      {meshStats.vertexCount.toLocaleString()} vertices · {meshStats.triangleCount.toLocaleString()} triangles
                    </p>
                    <p>
                      Surface: {meshStats.hasTexture ? "PBR Texture" : meshStats.hasVertexColors ? "Vertex Colors" : "Default"}
                    </p>
                    <p>
                      Bounds: {meshStats.boundingSize[0]} × {meshStats.boundingSize[1]} × {meshStats.boundingSize[2]}
                    </p>
                  </div>
                ) : null}
                {matchScore ? (
                  <div className="rounded-lg bg-surface-2/70 p-2.5 text-xs text-muted">
                    <p className="font-semibold text-fg">Match to photo</p>
                    <p>Overall: {Math.round(matchScore.overall * 100)}%</p>
                    <p>
                      Silhouette IoU: {Math.round(matchScore.silhouette_iou * 100)}% · Color:{" "}
                      {Math.round(matchScore.color_similarity * 100)}%
                    </p>
                  </div>
                ) : null}
                {qualityReport ? (
                  <div className="rounded-lg bg-surface-2/70 p-2.5 text-xs text-muted space-y-1">
                    <p className="font-semibold text-fg">Quality report · {qualityReport.category}</p>
                    {qualityReport.failed.map((f) => (
                      <p key={f} className="text-danger">✗ {f}</p>
                    ))}
                    {qualityReport.warnings.map((w) => (
                      <p key={w} className="text-warn">⚠ {w}</p>
                    ))}
                    {qualityReport.passed.map((p) => (
                      <p key={p} className="text-primary">✓ {p}</p>
                    ))}
                    {qualityReport.limitations.map((l) => (
                      <p key={l} className="text-muted italic">{l}</p>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : null}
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
