import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { buildContentSecurityPolicy } from "./csp.ts";

describe("Content-Security-Policy", () => {
  it("includes worker-src with 'self' and blob:", () => {
    const policy = buildContentSecurityPolicy();
    assert.match(policy, /worker-src 'self' blob:;/);
  });

  it("includes img-src with data: and blob: and connect-src with API URL", () => {
    const policy = buildContentSecurityPolicy("https://api.example.com/pipeline");
    assert.match(policy, /img-src 'self' data: blob:;/);
    assert.match(policy, /connect-src [^;]*http:\/\/localhost:8000/);
    assert.match(policy, /connect-src [^;]*https:\/\/api\.example\.com/);
  });

  it("is wired into __root.tsx", () => {
    const rootSrc = readFileSync(
      join(import.meta.dirname, "..", "routes", "__root.tsx"),
      "utf8",
    );
    assert.match(rootSrc, /buildContentSecurityPolicy\(import\.meta\.env\.VITE_API_URL\)/);
  });
});
