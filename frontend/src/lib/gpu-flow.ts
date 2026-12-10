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

export interface MatchScore {
  silhouette_iou: number;
  color_similarity: number;
  overall: number;
}

export interface JobPollView {
  status: string;
  stage: string;
  percent: number;
  error?: string;
  match_score?: MatchScore | null;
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

export interface RealtimeChannelLike {
  on(
    type: "postgres_changes",
    filter: {
      event: "*";
      schema: string;
      table: string;
      filter?: string;
    },
    callback: (payload: { new?: Record<string, unknown> | null }) => void
  ): any;
  subscribe(callback?: (status: any) => void): any;
  unsubscribe?: () => any;
}

export interface RealtimeClientLike {
  channel(name: string): RealtimeChannelLike;
  removeChannel?: (channel: any) => any;
}

function parseRealtimeJobRow(row: Record<string, unknown>): JobPollView {
  return {
    status: String(row.status ?? "queued"),
    stage: String(row.stage ?? "queued"),
    percent: typeof row.percent === "number" ? row.percent : Number(row.percent ?? 0),
    error: typeof row.error === "string" ? row.error : undefined,
    match_score: (row.match_score as MatchScore | null | undefined) ?? undefined,
  };
}

/**
 * Subscribe to Supabase Realtime updates on `public.jobs` (`job-<id>`),
 * falling back to 2s–4s polling whenever the channel is not `SUBSCRIBED`.
 * Returns an unsubscribe/cleanup function for useEffect unmount.
 */
export function watchJobWithRealtime(opts: {
  jobId: string;
  supabaseClient?: RealtimeClientLike | null;
  fetchJob: () => Promise<JobPollView>;
  loadGlb: () => Promise<void>;
  onUpdate?: (view: JobPollView, elapsedMs: number) => void;
  onStatus: (status: string) => void;
  onError: (error: string) => void;
  sleep?: (ms: number) => Promise<void>;
  now?: () => number;
  maxDurationMs?: number;
}): () => void {
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const now = opts.now ?? (() => Date.now());
  const maxDurationMs = opts.maxDurationMs ?? POLL_MAX_DURATION_MS;
  const startedAt = now();

  let cancelled = false;
  let settled = false;
  let subscribed = false;
  let channel: RealtimeChannelLike | null = null;

  async function handleView(view: JobPollView) {
    if (cancelled || settled) return;
    const elapsed = Math.max(0, now() - startedAt);
    opts.onUpdate?.(view, elapsed);
    opts.onStatus(`${view.stage} · ${view.percent}% · ${view.status} · ${formatElapsed(elapsed)}`);
    if (view.status === "done") {
      settled = true;
      try {
        await opts.loadGlb();
      } catch (e) {
        if (!cancelled) {
          opts.onError(e instanceof Error ? e.message : "Could not load GLB.");
        }
      }
      return;
    }
    if (view.status === "failed") {
      settled = true;
      opts.onError(`Failed at stage "${view.stage}": ${view.error || "Worker job failed."}`);
    }
  }

  if (opts.supabaseClient) {
    try {
      channel = opts.supabaseClient
        .channel(`job-${opts.jobId}`)
        .on(
          "postgres_changes",
          {
            event: "*",
            schema: "public",
            table: "jobs",
            filter: `id=eq.${opts.jobId}`,
          },
          (payload) => {
            if (!payload?.new || cancelled || settled) return;
            void handleView(parseRealtimeJobRow(payload.new));
          }
        )
        .subscribe((status: string) => {
          subscribed = status === "SUBSCRIBED";
        });
    } catch {
      subscribed = false;
      channel = null;
    }
  }

  async function loop() {
    let first = true;
    while (!cancelled && !settled) {
      if (first || !subscribed) {
        first = false;
        try {
          const view = await opts.fetchJob();
          await handleView(view);
        } catch (e) {
          if (!cancelled && !settled) {
            settled = true;
            opts.onError(e instanceof Error ? e.message : "Could not poll job.");
          }
          return;
        }
        if (cancelled || settled) return;
      }

      if (now() - startedAt >= maxDurationMs) {
        if (!settled) {
          opts.onStatus("Still running. Reload this page or open it from History.");
        }
        return;
      }

      await sleep(pollIntervalMs(now() - startedAt));
    }
  }

  void loop();

  return () => {
    cancelled = true;
    if (channel) {
      try {
        channel.unsubscribe?.();
      } catch {
        // ignore unsubscribe errors on teardown
      }
      try {
        opts.supabaseClient?.removeChannel?.(channel);
      } catch {
        // ignore removeChannel errors on teardown
      }
    }
  };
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
  if (s === "postprocessing") return 4;
  if (s === "confidence") return 6;
  if (s === "uploading") return 7;
  return 0;
}

export function estimateRemainingMs(elapsedMs: number, percent: number): number | null {
  if (elapsedMs < 2000 || percent <= 5 || percent >= 100) return null;
  return Math.round((elapsedMs * (100 - percent)) / percent);
}

export interface ScorableAsset {
  name: string;
  width: number;
  height: number;
  scores: {
    blur: number;
    lighting: number;
    glare: number;
    resolution: number;
    framing: number;
    total: number;
  };
}

export function scoreAssetForReconstruction(asset: ScorableAsset): number {
  const s = asset.scores;
  return s.total || Math.round((s.blur + s.lighting + s.glare + s.resolution + s.framing) / 5);
}

export function pickBestAsset<T extends ScorableAsset>(assets: T[]): { asset: T; index: number } | null {
  if (!assets.length) return null;
  let bestIdx = 0;
  let bestScore = scoreAssetForReconstruction(assets[0]);
  for (let i = 1; i < assets.length; i++) {
    const score = scoreAssetForReconstruction(assets[i]);
    if (score > bestScore) {
      bestScore = score;
      bestIdx = i;
    }
  }
  return { asset: assets[bestIdx], index: bestIdx };
}

export function collectInputWarnings(asset: ScorableAsset): string[] {
  const warnings: string[] = [];
  const s = asset.scores;
  if (Math.min(asset.width, asset.height) < 512) {
    warnings.push(`Low resolution (${asset.width}×${asset.height})`);
  }
  if (s.glare < 55) {
    warnings.push("Strong glare detected");
  }
  if (s.framing < 55) {
    warnings.push("Several objects or off-center framing");
  }
  if (s.lighting < 55) {
    warnings.push("Busy background or uneven lighting");
  }
  if (warnings.length > 0) {
    warnings.push("Use one centered object on a plain background with even light.");
  }
  return warnings;
}
