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
  watchJobWithRealtime,
  type JobPollView,
  type RealtimeChannelLike,
  type RealtimeClientLike,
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

describe("realtime job subscription and polling fallback", () => {
  it("subscribes to job-<id>, updates stage/percent immediately, and unsubscribes on cleanup", async () => {
    let channelName = "";
    let changeHandler: ((payload: { new?: Record<string, unknown> | null }) => void) | undefined;
    let statusCb: ((status: string) => void) | undefined;
    let unsubscribed = false;
    let removed = false;
    let fetchCalls = 0;
    let loadCalls = 0;
    const updates: Array<{ stage: string; percent: number }> = [];

    const fakeChannel: RealtimeChannelLike = {
      on(_type, _filter, cb) {
        changeHandler = cb;
        return fakeChannel;
      },
      subscribe(cb) {
        statusCb = cb;
        cb?.("SUBSCRIBED");
        return fakeChannel;
      },
      unsubscribe() {
        unsubscribed = true;
      },
    };
    const fakeSupabase: RealtimeClientLike = {
      channel(name) {
        channelName = name;
        return fakeChannel;
      },
      removeChannel() {
        removed = true;
      },
    };

    const stop = watchJobWithRealtime({
      jobId: "job-123",
      supabaseClient: fakeSupabase,
      fetchJob: async () => {
        fetchCalls += 1;
        return { status: "running", stage: "queued", percent: 0 };
      },
      loadGlb: async () => {
        loadCalls += 1;
      },
      onUpdate: (view) => updates.push({ stage: view.stage, percent: view.percent }),
      onStatus: () => {},
      onError: () => {},
      sleep: () => new Promise((r) => setTimeout(r, 25)),
    });

    await new Promise((r) => setTimeout(r, 5));
    assert.equal(channelName, "job-job-123");
    assert.ok(statusCb);
    assert.ok(changeHandler);
    assert.equal(fetchCalls, 1);

    const emit = changeHandler as (payload: { new?: Record<string, unknown> | null }) => void;
    emit({ new: { status: "running", stage: "generating", percent: 55 } });
    await new Promise((r) => setTimeout(r, 5));
    assert.deepEqual(updates[updates.length - 1], { stage: "generating", percent: 55 });

    emit({ new: { status: "done", stage: "uploading", percent: 100 } });
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(loadCalls, 1);

    stop();
    assert.equal(unsubscribed, true);
    assert.equal(removed, true);
  });

  it("falls back to polling when realtime subscription is not SUBSCRIBED", async () => {
    let fetchCalls = 0;
    let loadCalls = 0;
    const sleeps: number[] = [];

    const fakeChannel: RealtimeChannelLike = {
      on() {
        return fakeChannel;
      },
      subscribe(cb) {
        cb?.("CHANNEL_ERROR");
        return fakeChannel;
      },
      unsubscribe() {},
    };
    const fakeSupabase: RealtimeClientLike = {
      channel() {
        return fakeChannel;
      },
    };

    let clock = 0;
    const stop = watchJobWithRealtime({
      jobId: "job-456",
      supabaseClient: fakeSupabase,
      fetchJob: async (): Promise<JobPollView> => {
        fetchCalls += 1;
        if (fetchCalls < 3) {
          return { status: "running", stage: "generating", percent: fetchCalls * 20 };
        }
        return { status: "done", stage: "uploading", percent: 100 };
      },
      loadGlb: async () => {
        loadCalls += 1;
      },
      onStatus: () => {},
      onError: () => {},
      sleep: async (ms) => {
        sleeps.push(ms);
        clock += ms;
      },
      now: () => clock,
    });

    await new Promise((r) => setTimeout(r, 10));
    stop();

    assert.equal(fetchCalls, 3);
    assert.equal(loadCalls, 1);
    assert.deepEqual(sleeps, [POLL_FAST_INTERVAL_MS, POLL_FAST_INTERVAL_MS]);
  });
});

describe("footer, public routes, and tech logos", () => {
  it("footer removes old links, includes all 6 sitemap links with TanStack Link, and renders copyright", () => {
    const footerSrc = readFileSync(join(process.cwd(), "src/components/footer.tsx"), "utf8");
    assert.equal(footerSrc.includes("README"), false);
    assert.equal(footerSrc.includes("Security notes"), false);
    assert.equal(footerSrc.includes("GitHub"), false);
    assert.ok(footerSrc.includes("Explore"));
    assert.ok(footerSrc.includes("Legal &amp; Trust") || footerSrc.includes("Legal & Trust"));
    assert.ok(footerSrc.includes("new Date().getFullYear()"));
    assert.ok(footerSrc.includes("<Link"));
    for (const route of ["/", "/dashboard", "/services", "/faq", "/privacy", "/terms"]) {
      assert.ok(footerSrc.includes(`"${route}"`), `Expected footer to link to ${route}`);
    }
  });

  it("public routes services.tsx, faq.tsx, privacy.tsx, and terms.tsx exist", () => {
    for (const file of ["services.tsx", "faq.tsx", "privacy.tsx", "terms.tsx"]) {
      const src = readFileSync(join(process.cwd(), "src/routes", file), "utf8");
      assert.ok(src.includes("Footer"), `${file} should render shared Footer`);
      assert.ok(src.includes("Navbar"), `${file} should render shared Navbar`);
    }
  });

  it("renders 11 remote tech logos per copy with alt text and no local paths", () => {
    const indexSrc = readFileSync(join(process.cwd(), "src/routes/index.tsx"), "utf8");
    const match = indexSrc.match(/const TECH_LOGOS[^=]*=\s*\[([\s\S]*?)\];/);
    assert.ok(match, "TECH_LOGOS array should exist in index.tsx");
    const block = match[1];
    const urls = [...block.matchAll(/url:\s*"([^"]+)"/g)].map((m) => m[1]);
    const names = [...block.matchAll(/name:\s*"([^"]+)"/g)].map((m) => m[1]);
    assert.equal(names.length, 11);
    assert.equal(urls.length, 11);
    assert.deepEqual(names, [
      "Three.js",
      "React 19",
      "Supabase",
      "Tailwind CSS",
      "FastAPI",
      "TripoSR",
      "OpenCLIP",
      "Python",
      "PostgreSQL",
      "ngrok",
      "Kaggle GPU",
    ]);
    for (const url of urls) {
      assert.ok(url.startsWith("https://"), `Expected remote https URL, got ${url}`);
      assert.equal(url.includes("/tech/"), false);
    }
    assert.ok(indexSrc.includes("[...TECH_LOGOS, ...TECH_LOGOS]"));
    assert.ok(indexSrc.includes("`${name} logo`"));
  });

  it("model.tsx loads model_low.glb sequentially before model.glb", () => {
    const modelSrc = readFileSync(join(process.cwd(), "src/routes/model.tsx"), "utf8");
    const lowIdx = modelSrc.indexOf("export/model_low.glb");
    const highIdx = modelSrc.indexOf("/assets/${activeAssetId}/model`");
    assert.ok(lowIdx > -1 && highIdx > -1 && lowIdx < highIdx);
    assert.equal(modelSrc.includes("lowPromise"), false);
  });
});
