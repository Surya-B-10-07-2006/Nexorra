import * as AlertDialog from "@radix-ui/react-alert-dialog";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Download, ExternalLink, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { apiBaseUrl, apiToken, downloadServerExport, lastGpu } from "@/lib/api";
import {
  allJobs,
  allVersions,
  deleteJob,
  downloadText,
  getProject,
  meshToObj,
  recoverStale,
  type JobStatus,
} from "@/lib/studio";

export const Route = createFileRoute("/history")({ component: HistoryPage });

const STATUS_FILTERS: Array<{ value: "all" | JobStatus; label: string }> = [
  { value: "all", label: "All" },
  { value: "queued", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "done", label: "Done" },
  { value: "failed", label: "Failed" },
];

function badgeTone(status: JobStatus) {
  switch (status) {
    case "done":
      return "border-success/30 bg-success/10 text-success";
    case "running":
    case "queued":
      return "border-primary/30 bg-primary/10 text-primary";
    case "failed":
      return "border-danger/30 bg-danger/10 text-danger";
  }
}

function HistoryPage() {
  const ready = useReady();
  useStudio();
  const [statusFilter, setStatusFilter] = useState<"all" | JobStatus>("all");
  const [query, setQuery] = useState("");
  const [pendingDeleteJob, setPendingDeleteJob] = useState<{ id: string; projectId: string } | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [exportError, setExportError] = useState("");

  const jobs = ready ? allJobs() : [];
  const versions = ready ? allVersions() : [];
  const gpuAsset = ready ? lastGpu() : null;

  const hasRunning = useMemo(
    () => jobs.some((j) => j.status === "queued" || j.status === "running"),
    [jobs],
  );

  // Poll every 3 seconds while any job is running; stop when all jobs are done.
  useEffect(() => {
    if (!ready) return;
    recoverStale();
    if (!hasRunning) return;
    const id = window.setInterval(() => {
      recoverStale();
    }, 3000);
    return () => window.clearInterval(id);
  }, [ready, hasRunning]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return jobs
      .map((job) => {
        const project = getProject(job.projectId);
        const version = job.versionId ? versions.find((v) => v.id === job.versionId) : undefined;
        const name = version?.label || project?.name || `Job ${job.id.slice(0, 8)}`;
        const createdAt = project?.createdAt ?? job.heartbeat;
        const durationSec = Math.max(0, Math.round((job.heartbeat - createdAt) / 1000));
        return { job, project, version, name, createdAt, durationSec };
      })
      .filter(({ job, name }) => {
        if (statusFilter !== "all" && job.status !== statusFilter) return false;
        if (q && !name.toLowerCase().includes(q)) return false;
        return true;
      });
  }, [jobs, versions, statusFilter, query]);

  return (
    <Shell>
      <div className="space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold text-fg">History &amp; Export</h1>
            <p className="mt-1 text-sm text-muted">
              Track past reconstruction jobs, inspect stages, and export GLB, OBJ, or STL.
            </p>
          </div>
          {hasRunning ? (
            <span className="inline-flex items-center gap-2 rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-medium text-primary">
              <span className="h-2 w-2 animate-pulse rounded-full bg-primary" aria-hidden="true" />
              Polling every 3s
            </span>
          ) : null}
        </div>

        {/* Latest GPU Asset Card */}
        {gpuAsset ? (
          <div className="glass flex flex-wrap items-center justify-between gap-3 p-4">
            <div>
              <p className="font-medium text-fg">Latest GPU reconstructed asset</p>
              <p className="text-xs text-muted">Asset {gpuAsset.assetId}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                to="/model"
                search={{ asset: gpuAsset.assetId, version: "", job: gpuAsset.jobId }}
                className="btn btn-ghost min-h-9 px-3 text-sm"
              >
                <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Open</span>
              </Link>
              {(["model.glb", "model.obj", "model.stl"] as const).map((file, idx) => (
                <button
                  key={file}
                  type="button"
                  className={idx === 0 ? "btn btn-primary min-h-9 px-3 text-sm" : "btn btn-ghost min-h-9 px-3 text-sm"}
                  onClick={() => {
                    setExportError("");
                    void downloadServerExport(gpuAsset.assetId, file).catch((e) =>
                      setExportError(e instanceof Error ? e.message : "Export failed"),
                    );
                  }}
                >
                  {file.split(".")[1].toUpperCase()}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {exportError ? (
          <p role="alert" className="rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger">
            {exportError}
          </p>
        ) : null}

        {/* Filter & Search Bar */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div role="tablist" aria-label="Filter jobs by status" className="flex flex-wrap gap-1.5">
            {STATUS_FILTERS.map(({ value, label }) => {
              const active = statusFilter === value;
              return (
                <button
                  key={value}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setStatusFilter(value)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-semibold transition-colors ${
                    active
                      ? "border-primary bg-primary text-primary-ink"
                      : "border-border bg-surface text-muted hover:text-fg"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>

          <div className="relative w-full sm:max-w-xs">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
            <input
              type="search"
              className="field pl-9"
              placeholder="Search by project name..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        </div>

        {/* Jobs List / Table */}
        {rows.length === 0 ? (
          <div className="glass p-8 text-center text-sm text-muted">
            {jobs.length === 0
              ? "No reconstruction jobs yet. Create a project and upload photos to see job history."
              : "No jobs match your current filter."}
          </div>
        ) : (
          <>
            {/* Desktop Table */}
            <div className="glass hidden overflow-x-auto md:block">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-surface-2/60 text-xs uppercase tracking-wider text-muted">
                  <tr>
                    <th className="px-4 py-3 font-semibold">Project / Model</th>
                    <th className="px-4 py-3 font-semibold">Status</th>
                    <th className="px-4 py-3 font-semibold">Stage</th>
                    <th className="px-4 py-3 font-semibold">Duration</th>
                    <th className="px-4 py-3 font-semibold">Created</th>
                    <th className="px-4 py-3 text-right font-semibold">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {rows.map(({ job, version, name, createdAt, durationSec }) => (
                    <tr key={job.id} className="transition-colors hover:bg-surface-2/40">
                      <td className="px-4 py-3 font-medium text-fg">{name}</td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${badgeTone(
                            job.status,
                          )}`}
                        >
                          {job.status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-muted">
                        {job.stage} ({job.percent}%)
                      </td>
                      <td className="px-4 py-3 text-muted">{durationSec}s</td>
                      <td className="px-4 py-3 text-muted">{new Date(createdAt).toLocaleString()}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-2">
                          {version ? (
                            <>
                              <Link
                                to="/model"
                                search={{ version: version.id, asset: "", job: "" }}
                                className="btn btn-ghost min-h-8 px-2.5 text-xs"
                              >
                                Open
                              </Link>
                              <button
                                type="button"
                                className="btn btn-primary min-h-8 px-2.5 text-xs"
                                onClick={() =>
                                  downloadText(`${version.label}.obj`, meshToObj(version.mesh, version.material), "text/plain")
                                }
                              >
                                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>OBJ</span>
                              </button>
                            </>
                          ) : null}
                          <button
                            type="button"
                            aria-label={`Delete ${name}`}
                            onClick={() => {
                              setDeleteError("");
                              setPendingDeleteJob({ id: job.id, projectId: job.projectId });
                            }}
                            className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-border text-muted transition-colors hover:border-danger/40 hover:bg-danger/10 hover:text-danger"
                          >
                            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile Cards */}
            <div className="grid gap-3 md:hidden">
              {rows.map(({ job, version, name, createdAt, durationSec }) => (
                <article key={job.id} className="glass p-4">
                  <div className="flex items-start justify-between gap-2">
                    <h2 className="font-semibold text-fg">{name}</h2>
                    <span
                      className={`shrink-0 rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${badgeTone(
                        job.status,
                      )}`}
                    >
                      {job.status}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    Stage: {job.stage} ({job.percent}%) · {durationSec}s
                  </p>
                  <p className="mt-0.5 text-xs text-muted">{new Date(createdAt).toLocaleString()}</p>
                  <div className="mt-3 flex items-center gap-2">
                    {version ? (
                      <>
                        <Link
                          to="/model"
                          search={{ version: version.id, asset: "", job: "" }}
                          className="btn btn-ghost min-h-9 flex-1 px-3 text-xs"
                        >
                          Open
                        </Link>
                        <button
                          type="button"
                          className="btn btn-primary min-h-9 flex-1 px-3 text-xs"
                          onClick={() =>
                            downloadText(`${version.label}.obj`, meshToObj(version.mesh, version.material), "text/plain")
                          }
                        >
                          Download OBJ
                        </button>
                      </>
                    ) : null}
                    <button
                      type="button"
                      aria-label={`Delete ${name}`}
                      onClick={() => {
                        setDeleteError("");
                        setPendingDeleteJob({ id: job.id, projectId: job.projectId });
                      }}
                      className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-border text-muted hover:border-danger/40 hover:bg-danger/10 hover:text-danger"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </div>
                </article>
              ))}
            </div>
          </>
        )}
      </div>

      {/* Delete Confirmation Dialog */}
      <AlertDialog.Root
        open={pendingDeleteJob !== null}
        onOpenChange={(open) => {
          if (!open && !deleting) {
            setPendingDeleteJob(null);
            setDeleteError("");
          }
        }}
      >
        <AlertDialog.Portal>
          <AlertDialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-xs" />
          <AlertDialog.Content className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 rounded-[var(--radius)] border border-border bg-surface p-6 shadow-[var(--shadow-lg)]">
            <AlertDialog.Title className="text-lg font-semibold text-fg">Delete project &amp; job?</AlertDialog.Title>
            <AlertDialog.Description className="mt-2 text-sm text-muted">
              This permanently deletes the project, its database records, and all stored photos and 3D output files.
            </AlertDialog.Description>
            {deleteError ? (
              <p role="alert" className="mt-3 rounded-lg border border-danger/30 bg-danger/10 p-2.5 text-xs text-danger">
                {deleteError}
              </p>
            ) : null}
            <div className="mt-6 flex justify-end gap-2">
              <AlertDialog.Cancel asChild>
                <button type="button" disabled={deleting} className="btn btn-ghost min-h-9 px-4 text-sm">
                  Cancel
                </button>
              </AlertDialog.Cancel>
              <button
                type="button"
                disabled={deleting}
                className="btn min-h-9 bg-danger px-4 text-sm text-white hover:brightness-110"
                onClick={async () => {
                  if (!pendingDeleteJob) return;
                  setDeleting(true);
                  setDeleteError("");
                  try {
                    const headers = new Headers();
                    const token = await apiToken();
                    if (token) headers.set("Authorization", `Bearer ${token}`);
                    const res = await fetch(`${apiBaseUrl()}/projects/${pendingDeleteJob.projectId}`, {
                      method: "DELETE",
                      headers,
                    });
                    if (res.status !== 204) {
                      let msg = `Delete failed (${res.status})`;
                      try {
                        const body = (await res.json()) as { error?: { message?: string } };
                        if (body?.error?.message) msg = body.error.message;
                      } catch {
                        // ignore non-json error body
                      }
                      setDeleteError(msg);
                      return;
                    }
                    deleteJob(pendingDeleteJob.id);
                    setPendingDeleteJob(null);
                  } catch (err) {
                    setDeleteError(err instanceof Error ? err.message : "Could not delete project.");
                  } finally {
                    setDeleting(false);
                  }
                }}
              >
                {deleting ? "Deleting..." : "Delete"}
              </button>
            </div>
          </AlertDialog.Content>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </Shell>
  );
}
