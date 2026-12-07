import { createFileRoute, Link } from "@tanstack/react-router";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { downloadServerExport, lastGpu } from "@/lib/api";
import { allVersions, downloadText, meshToObj } from "@/lib/studio";

export const Route = createFileRoute("/history")({ component: HistoryPage });

function HistoryPage() {
  const ready = useReady();
  useStudio();
  const versions = ready ? allVersions() : [];
  const gpuAsset = ready ? lastGpu() : null;

  return (
    <Shell>
      <h1 className="text-3xl text-fg">History &amp; Export</h1>
      <p className="text-muted">Completed models and backend exports (GLB, OBJ, STL).</p>

      {gpuAsset ? (
        <div className="glass mt-6 flex flex-wrap items-center justify-between gap-3 p-4">
          <div>
            <p className="text-fg">Latest reconstructed asset</p>
            <p className="text-sm text-muted">Asset {gpuAsset.assetId}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link to="/model" search={{ asset: gpuAsset.assetId, version: "" }} className="btn btn-ghost">
              Open
            </Link>
            <button
              className="btn btn-primary"
              onClick={() => void downloadServerExport(gpuAsset.assetId, "model.glb").catch((e) => alert(e instanceof Error ? e.message : "Export failed"))}
            >
              GLB
            </button>
            <button
              className="btn btn-ghost"
              onClick={() => void downloadServerExport(gpuAsset.assetId, "model.obj").catch((e) => alert(e instanceof Error ? e.message : "Export failed"))}
            >
              OBJ
            </button>
            <button
              className="btn btn-ghost"
              onClick={() => void downloadServerExport(gpuAsset.assetId, "model.stl").catch((e) => alert(e instanceof Error ? e.message : "Export failed"))}
            >
              STL
            </button>
          </div>
        </div>
      ) : null}

      <div className="mt-6 grid gap-3">
        {versions.length === 0 && !gpuAsset ? <p className="glass p-6 text-muted">Nothing finished yet.</p> : null}
        {versions.map((v) => (
          <article key={v.id} className="glass flex flex-wrap items-center justify-between gap-3 p-4">
            <div>
              <p className="text-fg">{v.label}</p>
              <p className="text-sm text-muted">{new Date(v.createdAt).toLocaleString()}</p>
            </div>
            <div className="flex gap-2">
              <Link to="/model" search={{ version: v.id, asset: "" }} className="btn btn-ghost">
                Open
              </Link>
              <button
                className="btn btn-primary"
                onClick={() => downloadText(`${v.label}.obj`, meshToObj(v.mesh, v.material), "text/plain")}
              >
                Download
              </button>
            </div>
          </article>
        ))}
      </div>
    </Shell>
  );
}
