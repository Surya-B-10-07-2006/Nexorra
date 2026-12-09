import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  formatGlbLoadError,
  gpuModelUrl,
  resolveActiveJobId,
  shouldRenderBrowserEstimate,
} from "./gpu-flow.ts";

describe("dashboard GPU navigation", () => {
  it("builds /model URL with asset and job search params", () => {
    assert.equal(
      gpuModelUrl("asset-123", "job-456"),
      "/model?asset=asset-123&job=job-456",
    );
  });

  it("navigates to /model with asset and job id after rememberGpu in dashboard.tsx", () => {
    const dashboardSrc = readFileSync(
      join(import.meta.dirname, "..", "routes", "dashboard.tsx"),
      "utf8",
    );
    assert.match(dashboardSrc, /rememberGpu\(assetId,\s*queued\.job_id\)/);
    assert.match(dashboardSrc, /window\.location\.assign\(gpuModelUrl\(assetId,\s*queued\.job_id\)\)/);
  });

  it("resolves active job id from search params before localStorage", () => {
    assert.equal(resolveActiveJobId("job-url", "job-local"), "job-url");
    assert.equal(resolveActiveJobId("", "job-local"), "job-local");
    assert.equal(resolveActiveJobId("", null), "");
  });
});

describe("viewer GLB error & browser-estimate fallback", () => {
  it("formats GLTFLoader errors with the required prefix", () => {
    assert.equal(
      formatGlbLoadError(new Error("Unexpected end of file")),
      "Could not load the 3D model: Unexpected end of file",
    );
    assert.equal(
      formatGlbLoadError("corrupt binary"),
      "Could not load the 3D model: corrupt binary",
    );
  });

  it("never renders browser-estimate mesh when glbData is present", () => {
    const fakeGlb = new ArrayBuffer(16);
    assert.equal(shouldRenderBrowserEstimate(fakeGlb, true), false);
    assert.equal(shouldRenderBrowserEstimate(fakeGlb, false), false);
    assert.equal(shouldRenderBrowserEstimate(null, true), true);
    assert.equal(shouldRenderBrowserEstimate(undefined, true), true);
    assert.equal(shouldRenderBrowserEstimate(null, false), false);
  });

  it("wires GLTFLoader error callback to visible error state in viewer.tsx", () => {
    const viewerSrc = readFileSync(
      join(import.meta.dirname, "..", "components", "viewer.tsx"),
      "utf8",
    );
    assert.match(viewerSrc, /onError\(formatGlbLoadError\(err\)\)/);
    assert.match(viewerSrc, /role="alert"[\s\S]*\{loadError\}/);
  });
});
