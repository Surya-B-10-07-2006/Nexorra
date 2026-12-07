const API = (import.meta.env.VITE_API_URL || "/pipeline").replace(/\/$/, "");

export function apiBaseUrl(): string {
  return API;
}

export function apiToken(): string | null {
  if (typeof localStorage === "undefined") return null;
  return localStorage.getItem("nexorra.token");
}

export function setApiToken(token: string | null) {
  if (token) localStorage.setItem("nexorra.token", token);
  else localStorage.removeItem("nexorra.token");
}

export async function apiFetch(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const token = apiToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API}${path}`, { ...init, headers });
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const message =
      body && typeof body === "object" && "error" in body
        ? String((body as { error?: { message?: string } }).error?.message || response.status)
        : `Request failed (${response.status})`;
    throw new Error(message);
  }
  return body;
}

export async function apiAuth(mode: "signup" | "login", payload: { name?: string; email: string; password: string }) {
  const body = await apiFetch(mode === "signup" ? "/auth/signup" : "/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const token = (body as { token: string }).token;
  setApiToken(token);
  return body as { token: string; user: { id: string; email: string; name: string } };
}

export function rememberGpu(assetId: string, jobId: string) {
  localStorage.setItem("nexorra.lastGpu", JSON.stringify({ assetId, jobId }));
}

export function lastGpu(): { assetId: string; jobId: string } | null {
  try {
    const raw = localStorage.getItem("nexorra.lastGpu");
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof (parsed as { assetId?: unknown }).assetId === "string" &&
      typeof (parsed as { jobId?: unknown }).jobId === "string"
    ) {
      return {
        assetId: (parsed as { assetId: string }).assetId,
        jobId: (parsed as { jobId: string }).jobId,
      };
    }
    return null;
  } catch {
    return null;
  }
}

export async function downloadServerExport(assetId: string, filename: "model.glb" | "model.obj" | "model.stl") {
  const headers = new Headers();
  const token = apiToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const path = filename === "model.glb" ? `/assets/${assetId}/model` : `/assets/${assetId}/export/${filename}`;
  const response = await fetch(`${API}${path}`, { headers });
  if (!response.ok) throw new Error(`${filename} is not ready (${response.status}).`);
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
