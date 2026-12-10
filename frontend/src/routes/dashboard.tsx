import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import {
  Box,
  CheckCircle2,
  Clock,
  FolderPlus,
  ImagePlus,
  Loader2,
  Trash2,
  UploadCloud,
  X,
  AlertCircle,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { apiFetch, apiToken, dataUrlToBlob, rememberGpu } from "@/lib/api";
import { gpuModelUrl, pickBestAsset } from "@/lib/gpu-flow";
import {
  allJobs,
  allVersions,
  analyzeFiles,
  attachAssets,
  createProject,
  deleteProject,
  jobOf,
  myProjects,
  projectAssets,
  recoverStale,
  type JobStatus,
} from "@/lib/studio";

export const Route = createFileRoute("/dashboard")({ component: Dashboard });

function statusBadge(status: JobStatus | "idle") {
  switch (status) {
    case "done":
      return "border-success/30 bg-success/10 text-success";
    case "running":
    case "queued":
      return "border-primary/30 bg-primary/10 text-primary";
    case "failed":
      return "border-danger/30 bg-danger/10 text-danger";
    default:
      return "border-border bg-surface-2 text-muted";
  }
}

function Dashboard() {
  const ready = useReady();
  useStudio();
  const navigate = useNavigate();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [name, setName] = useState("");
  const [selectedFiles, setSelectedFiles] = useState<Array<{ file: File; previewUrl: string }>>([]);
  const [dragging, setDragging] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [uploadNotice, setUploadNotice] = useState("");
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const projects = ready ? myProjects() : [];
  const versions = ready ? allVersions() : [];
  const jobs = ready ? allJobs() : [];

  const inProgressCount = useMemo(
    () => jobs.filter((j) => j.status === "queued" || j.status === "running").length,
    [jobs],
  );

  // Poll/refresh studio state while any job is running
  useEffect(() => {
    if (!ready) return;
    recoverStale();
    if (inProgressCount === 0) return;
    const id = window.setInterval(() => {
      recoverStale();
    }, 2000);
    return () => window.clearInterval(id);
  }, [ready, inProgressCount]);

  // Revoke object URLs on unmount
  useEffect(() => {
    return () => {
      selectedFiles.forEach((f) => URL.revokeObjectURL(f.previewUrl));
    };
  }, [selectedFiles]);

  function addFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    setUploadError("");
    setUploadNotice("");

    const incoming = [...fileList];
    const combined = [...selectedFiles];
    for (const file of incoming) {
      if (combined.length >= 8) {
        setUploadError("You can attach up to 8 photos per project.");
        break;
      }
      const lower = file.name.toLowerCase();
      const validType =
        file.type === "image/png" ||
        file.type === "image/jpeg" ||
        file.type === "image/webp" ||
        lower.endsWith(".png") ||
        lower.endsWith(".jpg") ||
        lower.endsWith(".jpeg") ||
        lower.endsWith(".webp");
      if (!validType) {
        setUploadError(`${file.name} is not a PNG, JPG, or WEBP image.`);
        continue;
      }
      if (file.size > 25 * 1024 * 1024) {
        setUploadError(`${file.name} exceeds 25 MB.`);
        continue;
      }
      combined.push({ file, previewUrl: URL.createObjectURL(file) });
    }
    setSelectedFiles(combined);
  }

  function removeFile(idx: number) {
    setSelectedFiles((prev) => {
      const target = prev[idx];
      if (target) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((_, i) => i !== idx);
    });
  }

  async function handleCreateAndUpload(e: React.FormEvent) {
    e.preventDefault();
    setUploadError("");
    setUploadNotice("");

    if (selectedFiles.length === 0) {
      // Quick project creation without files -> go to /new
      const p = createProject(name || "Untitled object");
      setName("");
      navigate({ to: "/new", search: { project: p.id } });
      return;
    }

    setSubmitting(true);
    setUploadProgress(15);
    try {
      const result = await analyzeFiles(selectedFiles.map((s) => s.file));
      if (result.error) {
        setUploadError(result.error.message);
        setUploadProgress(null);
        return;
      }
      setUploadProgress(45);
      const project = createProject(name || "Untitled object");
      const savedAssets = attachAssets(project.id, result.ok);
      setUploadProgress(70);

      // Clear selected files
      selectedFiles.forEach((f) => URL.revokeObjectURL(f.previewUrl));
      setSelectedFiles([]);
      setName("");

      const token = await apiToken();
      if (token) {
        try {
          const created = (await apiFetch("/projects", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: project.name }),
          })) as { id: string };

          const body = new FormData();
          for (const asset of savedAssets) {
            const blob = await dataUrlToBlob(asset.dataUrl);
            body.append("files", blob, asset.name.toLowerCase().endsWith(".png") ? asset.name : "photo.jpg");
          }
          const uploaded = (await apiFetch(`/projects/${created.id}/assets`, { method: "POST", body })) as {
            assets: { id: string }[];
          };
          const bestIdx = pickBestAsset(savedAssets)?.index ?? 0;
          const assetId = uploaded.assets[bestIdx]?.id ?? uploaded.assets[0]?.id;
          if (assetId) {
            const queued = (await apiFetch(`/assets/${assetId}/generate`, { method: "POST" })) as { job_id: string };
            rememberGpu(assetId, queued.job_id);
            window.location.assign(gpuModelUrl(assetId, queued.job_id));
            return;
          }
          setUploadProgress(100);
          setUploadNotice("Photos uploaded and GPU reconstruction queued.");
        } catch (err) {
          setUploadError(err instanceof Error ? err.message : "GPU upload failed.");
          setUploadProgress(null);
        }
      } else {
        setUploadError("Sign in required to run GPU reconstruction.");
        setUploadProgress(null);
      }
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed.");
      setUploadProgress(null);
    } finally {
      setSubmitting(false);
      window.setTimeout(() => setUploadProgress(null), 1500);
    }
  }

  return (
    <Shell>
      <div className="space-y-8">
        {/* Header */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold text-fg">Projects</h1>
            <p className="mt-1 text-sm text-muted">
              Upload 1 to 8 photos of an object, monitor reconstruction jobs, and open 3D models.
            </p>
          </div>
        </div>

        {/* Stat Cards */}
        <section aria-label="Studio statistics" className="grid gap-4 sm:grid-cols-3">
          <div className="glass p-5">
            <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-muted">
              <span>Total projects</span>
              <Box className="h-4 w-4 text-primary" aria-hidden="true" />
            </div>
            <p className="mt-2 font-display text-3xl font-semibold text-fg">{projects.length}</p>
          </div>
          <div className="glass p-5">
            <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-muted">
              <span>Models completed</span>
              <CheckCircle2 className="h-4 w-4 text-success" aria-hidden="true" />
            </div>
            <p className="mt-2 font-display text-3xl font-semibold text-fg">{versions.length}</p>
          </div>
          <div className="glass p-5">
            <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-muted">
              <span>Jobs in progress</span>
              <Clock className="h-4 w-4 text-warn" aria-hidden="true" />
            </div>
            <p className="mt-2 font-display text-3xl font-semibold text-fg">{inProgressCount}</p>
          </div>
        </section>

        {/* Drag-and-drop Upload & Create Project */}
        <section className="glass p-5 sm:p-6">
          <h2 className="text-lg font-semibold text-fg">New 3D project</h2>
          <p className="mt-1 text-sm text-muted">
            Name your object and drop 1 to 8 PNG, JPG, or WEBP photos (up to 25 MB each).
          </p>

          <form className="mt-4 space-y-4" onSubmit={handleCreateAndUpload}>
            <div className="flex flex-col gap-3 sm:flex-row">
              <input
                className="field sm:max-w-sm"
                placeholder="Object name (e.g. Ceramic mug)"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <button className="btn btn-primary shrink-0" type="submit" disabled={submitting}>
                {submitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>Uploading...</span>
                  </>
                ) : selectedFiles.length > 0 ? (
                  <>
                    <UploadCloud className="h-4 w-4" aria-hidden="true" />
                    <span>Create &amp; Reconstruct ({selectedFiles.length})</span>
                  </>
                ) : (
                  <>
                    <FolderPlus className="h-4 w-4" aria-hidden="true" />
                    <span>New empty project</span>
                  </>
                )}
              </button>
            </div>

            {/* Dropzone */}
            <div
              role="button"
              tabIndex={0}
              onClick={() => fileInputRef.current?.click()}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                addFiles(e.dataTransfer.files);
              }}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-6 text-center transition-colors ${
                dragging
                  ? "border-primary bg-primary/10"
                  : "border-border bg-surface-2/40 hover:border-primary/50 hover:bg-surface-2/70"
              }`}
            >
              <ImagePlus className="h-8 w-8 text-primary" aria-hidden="true" />
              <p className="mt-2 text-sm font-medium text-fg">
                Drag and drop 1–8 photos here, or click to browse
              </p>
              <p className="mt-1 text-xs text-muted">PNG, JPG, or WEBP · 128px–8000px · max 25 MB per file</p>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept="image/png,image/jpeg,image/webp"
                className="sr-only"
                onChange={(e) => {
                  addFiles(e.target.files);
                  e.target.value = "";
                }}
              />
            </div>

            {/* Selected Thumbnails */}
            {selectedFiles.length > 0 ? (
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 md:grid-cols-8">
                {selectedFiles.map((item, idx) => (
                  <div
                    key={`${item.file.name}-${idx}`}
                    className="group relative aspect-square overflow-hidden rounded-xl border border-border bg-surface-2"
                  >
                    <img
                      src={item.previewUrl}
                      alt={item.file.name}
                      className="h-full w-full object-cover"
                    />
                    <button
                      type="button"
                      onClick={() => removeFile(idx)}
                      aria-label={`Remove ${item.file.name}`}
                      className="absolute right-1.5 top-1.5 inline-flex h-6 w-6 items-center justify-center rounded-full bg-black/70 text-white transition-opacity hover:bg-danger"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                ))}
              </div>
            ) : null}

            {/* Upload Progress Bar */}
            {uploadProgress !== null ? (
              <div className="space-y-1.5" aria-live="polite">
                <div className="flex items-center justify-between text-xs text-muted">
                  <span>Processing photos...</span>
                  <span>{uploadProgress}%</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-[var(--duration-normal)] ease-[var(--ease-out)]"
                    style={{ width: `${uploadProgress}%` }}
                  />
                </div>
              </div>
            ) : null}

            {uploadError ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{uploadError}</span>
              </div>
            ) : null}

            {uploadNotice ? (
              <div
                role="status"
                className="flex items-start gap-2 rounded-xl border border-primary/30 bg-primary/10 p-3 text-sm text-fg"
              >
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                <span>{uploadNotice}</span>
              </div>
            ) : null}
          </form>
        </section>

        {/* Project Grid */}
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-xl font-semibold text-fg">Your projects</h2>
            <span className="text-xs text-muted">{projects.length} total</span>
          </div>

          {projects.length === 0 ? (
            <div className="glass mt-4 flex flex-col items-center justify-center px-6 py-12 text-center">
              <svg
                viewBox="0 0 120 90"
                className="h-20 w-28 text-primary/70"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                aria-hidden="true"
              >
                <rect x="14" y="18" width="92" height="58" rx="10" className="stroke-border fill-surface-2" />
                <path d="M60 28 80 39.5v23L60 74 40 62.5v-23L60 28Z" />
                <path d="M60 74V51M80 39.5 60 51 40 39.5" />
              </svg>
              <h3 className="mt-4 text-lg font-semibold text-fg">No projects yet</h3>
              <p className="mt-1 max-w-sm text-sm text-muted">
                Drop 1 to 8 photos above or create an empty project to start your first 3D reconstruction.
              </p>
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="btn btn-primary mt-5"
              >
                <UploadCloud className="h-4 w-4" aria-hidden="true" />
                <span>Upload photos</span>
              </button>
            </div>
          ) : (
            <div className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {projects.map((p) => {
                const assets = projectAssets(p.id);
                const job = jobOf(p.id);
                const status: JobStatus | "idle" = job?.status ?? "idle";
                const thumbUrl = assets[0]?.dataUrl;

                return (
                  <article
                    key={p.id}
                    className="glass flex flex-col overflow-hidden transition-[border-color,box-shadow] duration-[var(--duration-fast)] hover:border-primary/40 hover:shadow-[var(--shadow-md)]"
                  >
                    <div className="relative aspect-[16/10] w-full overflow-hidden border-b border-border bg-surface-2">
                      {thumbUrl ? (
                        <img src={thumbUrl} alt={p.name} className="h-full w-full object-cover" />
                      ) : (
                        <div className="flex h-full w-full items-center justify-center text-muted">
                          <Box className="h-10 w-10 opacity-50" aria-hidden="true" />
                        </div>
                      )}
                      <span
                        className={`absolute right-3 top-3 rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize backdrop-blur-md ${statusBadge(
                          status,
                        )}`}
                      >
                        {status === "running" || status === "queued" ? `${status} (${job?.percent ?? 0}%)` : status}
                      </span>
                    </div>

                    <div className="flex flex-1 flex-col justify-between p-4">
                      <div>
                        <h3 className="truncate text-base font-semibold text-fg">{p.name}</h3>
                        <p className="mt-1 text-xs text-muted">
                          {assets.length} photo{assets.length === 1 ? "" : "s"} · {p.versionIds.length} version
                          {p.versionIds.length === 1 ? "" : "s"} · {new Date(p.createdAt).toLocaleDateString()}
                        </p>
                      </div>

                      <div className="mt-4 flex items-center gap-2">
                        <Link
                          to="/new"
                          search={{ project: p.id }}
                          className="btn btn-primary min-h-9 flex-1 px-3 text-sm"
                        >
                          Open
                        </Link>
                        {job?.versionId ? (
                          <Link
                            to="/model"
                            search={{ version: job.versionId, asset: "", job: "" }}
                            className="btn btn-ghost min-h-9 px-3 text-sm"
                          >
                            3D
                          </Link>
                        ) : null}
                        <button
                          type="button"
                          onClick={() => deleteProject(p.id)}
                          aria-label={`Delete ${p.name}`}
                          className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-border text-muted transition-colors hover:border-danger/40 hover:bg-danger/10 hover:text-danger"
                        >
                          <Trash2 className="h-4 w-4" aria-hidden="true" />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {/* Recent Completed Models */}
        {versions.length > 0 ? (
          <section>
            <h2 className="text-xl font-semibold text-fg">Recent models</h2>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {versions.slice(0, 4).map((v) => (
                <Link
                  key={v.id}
                  to="/model"
                  search={{ version: v.id, asset: "", job: "" }}
                  className="glass p-4 transition-colors hover:border-primary/40"
                >
                  <span className="block truncate font-medium text-fg">{v.label}</span>
                  <span className="mt-1 block text-xs text-muted">{new Date(v.createdAt).toLocaleString()}</span>
                </Link>
              ))}
            </div>
          </section>
        ) : null}
      </div>
    </Shell>
  );
}
