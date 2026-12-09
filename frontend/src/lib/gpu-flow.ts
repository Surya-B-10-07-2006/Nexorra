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
