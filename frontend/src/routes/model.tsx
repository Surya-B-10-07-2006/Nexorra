import { createFileRoute, Link } from "@tanstack/react-router";
import { lazy, Suspense, useState } from "react";
import { apiToken, lastGpu } from "@/lib/api";
import {
  currentUser,
  downloadText,
  exportCheck,
  getVersion,
  meshToObj,
  meshToStl,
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
  }),
  component: ModelPage,
});

function ModelPage() {
  const { version: versionId, asset: assetFromSearch } = Route.useSearch();
  const ready = useReady();
  useStudio();
  const version = ready ? getVersion(versionId) : null;
  const user = ready ? currentUser() : null;
  const [ghost, setGhost] = useState(0.45);
  const [overlay, setOverlay] = useState(false);
  const [material, setMaterial] = useState<Material | null>(null);
  const mat = material ?? version?.material ?? { tint: "#d6d3d1", roughness: 0.55, metalness: 0.08 };
  const format: ExportFormat = user?.exportFormat ?? "glb";
  const checks = exportCheck(format, user?.units ?? "cm");
  const siblings = version ? projectVersions(version.projectId) : [];

  async function downloadServerGlb() {
    const assetId = assetFromSearch || lastGpu()?.assetId;
    if (!assetId) return;
    const headers = new Headers();
    const token = apiToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(`/pipeline/assets/${assetId}/model`, { headers });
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
      {!version && !assetFromSearch ? (
        <p className="text-muted">That version is not available.</p>
      ) : !version ? (
        <div className="glass max-w-lg p-6">
          <h1 className="text-2xl text-fg">GPU model</h1>
          <p className="mt-2 text-sm text-muted">This page has a server asset id but no in-browser estimate. Download the worker GLB.</p>
          <button className="btn btn-primary mt-4" onClick={() => void downloadServerGlb().catch((e) => alert(e instanceof Error ? e.message : "No server GLB"))}>
            GLB from GPU
          </button>
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
          <div className="glass h-[70vh] min-h-80 overflow-hidden">
            <Suspense fallback={<div className="skel h-full w-full" />}>
              <ModelViewer mesh={version.mesh} material={mat} ghost={ghost} confidenceOverlay={overlay} />
            </Suspense>
          </div>
          <aside className="grid gap-4">
            <div className="glass p-4">
              <h1 className="text-2xl text-fg">{version.label}</h1>
              <p className="mt-1 text-sm text-muted">{version.note} Ghost surfaces are estimates, not measurements.</p>
              <label className="mt-4 block text-sm text-muted">
                Ghost reveal {ghost.toFixed(2)}
                <input
                  className="mt-1 w-full"
                  type="range"
                  min={0}
                  max={1}
                  step={0.01}
                  value={ghost}
                  onChange={(e) => setGhost(Number(e.target.value))}
                />
              </label>
              <label className="mt-3 flex items-center gap-2 text-sm text-fg">
                <input type="checkbox" checked={overlay} onChange={(e) => setOverlay(e.target.checked)} />
                Confidence color (teal seen, pale inferred)
              </label>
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
                <button className="btn btn-ghost" onClick={() => version && downloadText(`${version.label}.obj`, meshToObj(version.mesh, mat), "text/plain")}>
                  Browser OBJ preview
                </button>
                <button className="btn btn-ghost" onClick={() => version && downloadText(`${version.label}.stl`, meshToStl(version.mesh), "model/stl")}>
                  Browser STL
                </button>
              </div>
              <p className="mt-2 text-xs text-muted">
                GLB from GPU is the worker file when a job has finished. Browser OBJ and STL are the in-browser estimate, not the TripoSR mesh.
              </p>
            </div>
            <div className="glass p-4">
              <h2 className="text-lg text-fg">Versions</h2>
              <ul className="mt-2 grid gap-1 text-sm">
                {siblings.map((v) => (
                  <li key={v.id}>
                    <Link to="/model" search={{ version: v.id }} className="text-primary">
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
