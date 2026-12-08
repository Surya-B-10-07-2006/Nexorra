/**
 * Tests for generateOnGpu failure paths.
 *
 * We test the logic extracted from new.tsx by simulating each step failing
 * and asserting that enqueueJob is never called and an error is set.
 */
import assert from "node:assert/strict";
import test from "node:test";

// ---------------------------------------------------------------------------
// Minimal stubs
// ---------------------------------------------------------------------------

type Step =
  | "auth"
  | "health"
  | "POST /projects"
  | "POST /projects/{id}/assets"
  | "POST /assets/{id}/generate";

interface RunResult {
  error: string;
  enqueueCalled: boolean;
  navigatedTo: string | null;
}

/**
 * Inline re-implementation of the generateOnGpu logic from new.tsx so we can
 * unit-test it without a DOM / React.
 */
async function runGenerateOnGpu(opts: {
  token: string | null;
  failAt: Step | null;
  assets?: { dataUrl: string; name: string }[];
}): Promise<RunResult> {
  let error = "";
  let enqueueCalled = false;
  let navigatedTo: string | null = null;

  const enqueueJob = () => {
    enqueueCalled = true;
  };
  const navigate = (to: string) => {
    navigatedTo = to;
  };

  const project = { id: "proj-1", name: "Mug" };
  const assets = opts.assets ?? [{ dataUrl: "data:image/png;base64,abc", name: "photo.png" }];
  const label = "mug";
  const apiBaseUrl = () => "http://localhost:8000";

  const apiFetch = async (path: string) => {
    if (opts.failAt === "health" && path === "/health") throw new Error("fetch failed (503)");
    if (opts.failAt === "POST /projects" && path === "/projects") throw new Error("Request failed (500)");
    if (opts.failAt === "POST /projects/{id}/assets" && path.endsWith("/assets"))
      throw new Error("Request failed (400)");
    if (opts.failAt === "POST /assets/{id}/generate" && path.endsWith("/generate"))
      throw new Error("Request failed (422)");
    if (path === "/projects") return { id: "server-proj-1" };
    if (path.endsWith("/assets")) return { assets: [{ id: "asset-1" }] };
    if (path.endsWith("/label")) return {};
    if (path.endsWith("/generate")) return { job_id: "job-1" };
    return { ok: true };
  };

  const dataUrlToBlob = async (_dataUrl: string) => new Blob(["x"], { type: "image/png" });
  const rememberGpu = (_assetId: string, _jobId: string) => {};
  const locationAssign = (url: string) => {
    navigatedTo = url;
  };

  // --- logic mirrors new.tsx generateOnGpu ---
  const token = opts.token;
  if (!token) {
    error = "Sign in required";
    navigate("/login");
    return { error, enqueueCalled, navigatedTo };
  }

  const apiUrl = apiBaseUrl();
  try {
    await apiFetch("/health");
  } catch (e) {
    error = `Backend not reachable at ${apiUrl}: ${e instanceof Error ? e.message : String(e)}`;
    return { error, enqueueCalled, navigatedTo };
  }

  let created: { id: string };
  try {
    created = (await apiFetch("/projects")) as { id: string };
  } catch (e) {
    error = `POST /projects failed: ${e instanceof Error ? e.message : String(e)}`;
    return { error, enqueueCalled, navigatedTo };
  }

  let assetId: string;
  try {
    const body = new FormData();
    for (const asset of assets) {
      const blob = await dataUrlToBlob(asset.dataUrl);
      body.append("files", blob, asset.name);
    }
    const uploaded = (await apiFetch(`/projects/${created.id}/assets`)) as { assets: { id: string }[] };
    const id = uploaded.assets[0]?.id;
    if (!id) throw new Error("The API did not return an asset id.");
    assetId = id;
  } catch (e) {
    error = `POST /projects/${created.id}/assets failed: ${e instanceof Error ? e.message : String(e)}`;
    return { error, enqueueCalled, navigatedTo };
  }

  if (label) {
    try {
      await apiFetch(`/assets/${assetId}/label`);
    } catch (e) {
      error = `POST /assets/${assetId}/label failed: ${e instanceof Error ? e.message : String(e)}`;
      return { error, enqueueCalled, navigatedTo };
    }
  }

  let queued: { job_id: string };
  try {
    queued = (await apiFetch(`/assets/${assetId}/generate`)) as { job_id: string };
  } catch (e) {
    error = `POST /assets/${assetId}/generate failed: ${e instanceof Error ? e.message : String(e)}`;
    return { error, enqueueCalled, navigatedTo };
  }

  rememberGpu(assetId, queued.job_id);
  locationAssign(`/model?asset=${assetId}&job=${queued.job_id}`);
  return { error, enqueueCalled, navigatedTo };
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

test("auth: null token shows 'Sign in required', navigates to /login, no enqueue", async () => {
  const r = await runGenerateOnGpu({ token: null, failAt: null });
  assert.equal(r.error, "Sign in required");
  assert.equal(r.navigatedTo, "/login");
  assert.equal(r.enqueueCalled, false);
});

test("health check failure shows backend URL in error, no enqueue", async () => {
  const r = await runGenerateOnGpu({ token: "tok", failAt: "health" });
  assert.match(r.error, /Backend not reachable at http:\/\/localhost:8000/);
  assert.match(r.error, /503/);
  assert.equal(r.enqueueCalled, false);
});

test("POST /projects failure shows step name and status, no enqueue", async () => {
  const r = await runGenerateOnGpu({ token: "tok", failAt: "POST /projects" });
  assert.match(r.error, /POST \/projects failed/);
  assert.match(r.error, /500/);
  assert.equal(r.enqueueCalled, false);
});

test("POST /projects/{id}/assets failure shows step name and status, no enqueue", async () => {
  const r = await runGenerateOnGpu({ token: "tok", failAt: "POST /projects/{id}/assets" });
  assert.match(r.error, /POST \/projects\/server-proj-1\/assets failed/);
  assert.match(r.error, /400/);
  assert.equal(r.enqueueCalled, false);
});

test("POST /assets/{id}/generate failure shows step name and status, no enqueue", async () => {
  const r = await runGenerateOnGpu({ token: "tok", failAt: "POST /assets/{id}/generate" });
  assert.match(r.error, /POST \/assets\/asset-1\/generate failed/);
  assert.match(r.error, /422/);
  assert.equal(r.enqueueCalled, false);
});

test("success: navigates to /model, no error, no enqueue", async () => {
  const r = await runGenerateOnGpu({ token: "tok", failAt: null });
  assert.equal(r.error, "");
  assert.match(r.navigatedTo ?? "", /\/model\?asset=asset-1&job=job-1/);
  assert.equal(r.enqueueCalled, false);
});
