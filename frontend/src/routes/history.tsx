import { createFileRoute, Link } from "@tanstack/react-router";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { allVersions, downloadText, meshToObj } from "@/lib/studio";

export const Route = createFileRoute("/history")({ component: HistoryPage });

function HistoryPage() {
  const ready = useReady();
  useStudio();
  const versions = ready ? allVersions() : [];
  return (
    <Shell>
      <h1 className="text-3xl text-fg">History</h1>
      <p className="text-muted">Every completed model stays. Open it or download that version again.</p>
      <div className="mt-6 grid gap-3">
        {versions.length === 0 ? <p className="glass p-6 text-muted">Nothing finished yet.</p> : null}
        {versions.map((v) => (
          <article key={v.id} className="glass flex flex-wrap items-center justify-between gap-3 p-4">
            <div>
              <p className="text-fg">{v.label}</p>
              <p className="text-sm text-muted">{new Date(v.createdAt).toLocaleString()}</p>
            </div>
            <div className="flex gap-2">
              <Link to="/model" search={{ version: v.id }} className="btn btn-ghost">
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
