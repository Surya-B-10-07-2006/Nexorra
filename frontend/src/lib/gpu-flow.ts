export function gpuModelUrl(assetId: string, jobId: string): string {
  return `/model?asset=${encodeURIComponent(assetId)}&job=${encodeURIComponent(jobId)}`;
}

export function resolveActiveJobId(jobFromSearch: string, storedJobId?: string | null): string {
  return jobFromSearch || storedJobId || "";
}

export function formatGlbLoadError(err: unknown): string {
  const detail = err instanceof Error ? err.message : String(err || "Unknown error");
  return `Could not load the 3D model: ${detail}`;
}

export function shouldRenderBrowserEstimate(glbData: ArrayBuffer | null | undefined, hasMesh: boolean): boolean {
  return !glbData && hasMesh;
}

export interface JobPollView {
  status: string;
  stage: string;
  percent: number;
  error?: string;
}

export const POLL_FAST_WINDOW_MS = 60_000;
export const POLL_FAST_INTERVAL_MS = 2_000;
export const POLL_SLOW_INTERVAL_MS = 4_000;
export const POLL_MAX_DURATION_MS = 15 * 60_000;

export function formatElapsed(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return mins > 0 ? `${mins}m ${String(secs).padStart(2, "0")}s` : `${secs}s`;
}

export function pollIntervalMs(elapsedMs: number): number {
  return elapsedMs < POLL_FAST_WINDOW_MS ? POLL_FAST_INTERVAL_MS : POLL_SLOW_INTERVAL_MS;
}

export async function pollJobUntilDone(opts: {
  fetchJob: () => Promise<JobPollView>;
  loadGlb: () => Promise<void>;
  onStatus: (status: string) => void;
  onError: (error: string) => void;
  isCancelled?: () => boolean;
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
  maxDurationMs?: number;
}): Promise<void> {
  const isCancelled = opts.isCancelled ?? (() => false);
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const now = opts.now ?? (() => Date.now());
  const maxDurationMs = opts.maxDurationMs ?? POLL_MAX_DURATION_MS;
  const startedAt = now();

  while (!isCancelled()) {
    const elapsed = Math.max(0, now() - startedAt);
    let view: JobPollView;
    try {
      view = await opts.fetchJob();
    } catch (e) {
      if (!isCancelled()) {
        opts.onError(e instanceof Error ? e.message : "Could not poll job.");
      }
      return;
    }
    if (isCancelled()) return;

    opts.onStatus(`${view.stage} · ${view.percent}% · ${view.status} · ${formatElapsed(elapsed)}`);
    if (view.status === "done") {
      await opts.loadGlb();
      return;
    }
    if (view.status === "failed") {
      opts.onError(`Failed at stage "${view.stage}": ${view.error || "Worker job failed."}`);
      return;
    }

    if (now() - startedAt >= maxDurationMs) {
      opts.onStatus("Still running. Reload this page or open it from History.");
      return;
    }

    await sleep(pollIntervalMs(now() - startedAt));
  }
}

export const STUDIO_STAGES = [
  "Image Analysis",
  "Segmentation",
  "Preprocessing",
  "3D Reconstruction",
  "Mesh Refinement",
  "Texture Generation",
  "Validation",
  "GLB Export",
] as const;

export function mapJobToStudioStageIndex(stage: string, percent: number): number {
  const s = stage.toLowerCase();
  if (s === "queued" || (s === "removing_background" && percent < 5)) return 0;
  if (s === "removing_background") return percent < 12 ? 1 : 2;
  if (s === "recognizing") return 2;
  if (s === "generating") {
    if (percent < 52) return 3;
    if (percent < 66) return 4;
    return 5;
  }
  if (s === "confidence") return 6;
  if (s === "uploading") return 7;
  return 0;
}

export function estimateRemainingMs(elapsedMs: number, percent: number): number | null {
  if (elapsedMs < 2000 || percent <= 5 || percent >= 100) return null;
  return Math.round((elapsedMs * (100 - percent)) / percent);
}
