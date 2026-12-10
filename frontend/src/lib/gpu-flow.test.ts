import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  collectInputWarnings,
  estimateRemainingMs,
  formatElapsed,
  formatGlbLoadError,
  gpuModelUrl,
  mapJobToStudioStageIndex,
  pickBestAsset,
  POLL_FAST_INTERVAL_MS,
  POLL_MAX_DURATION_MS,
  POLL_SLOW_INTERVAL_MS,
  pollJobUntilDone,
  resolveActiveJobId,
  shouldRenderBrowserEstimate,
  STUDIO_STAGES,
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

describe("model job polling", () => {
  it("continues polling past 60 iterations while running and calls loadGlb only when done", async () => {
    let clock = 0;
    let polls = 0;
    let loadCalls = 0;
    const sleeps: number[] = [];
    const statuses: string[] = [];
    const errors: string[] = [];

    await pollJobUntilDone({
      fetchJob: async () => {
        polls += 1;
        if (polls <= 70) {
          return { status: "running", stage: "generating", percent: 55 };
        }
        return { status: "done", stage: "uploading", percent: 100 };
      },
      loadGlb: async () => {
        loadCalls += 1;
      },
      onStatus: (s) => statuses.push(s),
      onError: (e) => errors.push(e),
      sleep: async (ms) => {
        sleeps.push(ms);
        clock += ms;
      },
      now: () => clock,
    });

    assert.equal(polls, 71);
    assert.equal(loadCalls, 1);
    assert.deepEqual(errors, []);
    assert.equal(sleeps[0], POLL_FAST_INTERVAL_MS);
    assert.equal(sleeps[sleeps.length - 1], POLL_SLOW_INTERVAL_MS);
    assert.match(statuses[statuses.length - 1], /uploading · 100% · done · /);
    assert.equal(formatElapsed(65_000), "1m 05s");
  });

  it("loads GLB immediately when job is already done on first poll", async () => {
    let loadCalls = 0;
    const sleeps: number[] = [];

    await pollJobUntilDone({
      fetchJob: async () => ({ status: "done", stage: "uploading", percent: 100 }),
      loadGlb: async () => {
        loadCalls += 1;
      },
      onStatus: () => {},
      onError: () => {},
      sleep: async (ms) => {
        sleeps.push(ms);
      },
      now: () => 0,
    });

    assert.equal(loadCalls, 1);
    assert.equal(sleeps.length, 0);
  });

  it("shows still-running message after 15 minutes without marking failed", async () => {
    let clock = 0;
    let loadCalls = 0;
    const statuses: string[] = [];
    const errors: string[] = [];

    await pollJobUntilDone({
      fetchJob: async () => ({ status: "running", stage: "generating", percent: 55 }),
      loadGlb: async () => {
        loadCalls += 1;
      },
      onStatus: (s) => statuses.push(s),
      onError: (e) => errors.push(e),
      sleep: async (ms) => {
        clock += ms;
      },
      now: () => clock,
      maxDurationMs: POLL_MAX_DURATION_MS,
    });

    assert.equal(loadCalls, 0);
    assert.deepEqual(errors, []);
    assert.equal(statuses[statuses.length - 1], "Still running. Reload this page or open it from History.");
  });
});

describe("processing studio mapping & ETA", () => {
  it("maps backend stages and percents across all 8 studio stages", () => {
    assert.equal(STUDIO_STAGES.length, 8);
    assert.equal(mapJobToStudioStageIndex("queued", 0), 0);
    assert.equal(mapJobToStudioStageIndex("removing_background", 7), 1);
    assert.equal(mapJobToStudioStageIndex("recognizing", 28), 2);
    assert.equal(mapJobToStudioStageIndex("generating", 45), 3);
    assert.equal(mapJobToStudioStageIndex("generating", 58), 4);
    assert.equal(mapJobToStudioStageIndex("generating", 70), 5);
    assert.equal(mapJobToStudioStageIndex("confidence", 78), 6);
    assert.equal(mapJobToStudioStageIndex("uploading", 95), 7);
  });

  it("estimates remaining time only when measurable", () => {
    assert.equal(estimateRemainingMs(1000, 10), null);
    assert.equal(estimateRemainingMs(10_000, 5), null);
    assert.equal(estimateRemainingMs(10_000, 100), null);
    assert.equal(estimateRemainingMs(10_000, 50), 10_000);
  });
});

describe("best input selection & input warnings", () => {
  it("picks the highest-scoring photo when a project has several photos", () => {
    const picked = pickBestAsset([
      {
        name: "blurry.jpg",
        width: 300,
        height: 300,
        scores: { blur: 35, lighting: 50, glare: 40, resolution: 40, framing: 45, total: 42 },
      },
      {
        name: "sharp.png",
        width: 1024,
        height: 1024,
        scores: { blur: 90, lighting: 85, glare: 88, resolution: 95, framing: 85, total: 89 },
      },
    ]);
    assert.ok(picked);
    assert.equal(picked.index, 1);
    assert.equal(picked.asset.name, "sharp.png");
  });

  it("warns on low resolution, glare, framing/several objects, and busy background", () => {
    const warnings = collectInputWarnings({
      name: "bad.jpg",
      width: 320,
      height: 240,
      scores: { blur: 60, lighting: 40, glare: 45, resolution: 30, framing: 40, total: 43 },
    });
    assert.ok(warnings.some((w) => w.includes("Low resolution")));
    assert.ok(warnings.some((w) => w.includes("glare")));
    assert.ok(warnings.some((w) => w.includes("Several objects")));
    assert.ok(warnings.some((w) => w.includes("Busy background")));
    assert.ok(warnings.some((w) => w.includes("Use one centered object on a plain background with even light.")));
  });
});
