import { getSupabaseClient } from "@/lib/supabase";

const API = (import.meta.env.VITE_API_URL || "/pipeline").replace(/\/$/, "");

export function apiBaseUrl(): string {
  return API;
}

export async function apiToken(): Promise<string | null> {
  try {
    const { data } = await getSupabaseClient().auth.getSession();
    return data.session?.access_token ?? null;
  } catch {
    return null;
  }
}

export async function apiFetch(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const token = await apiToken();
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

export async function dataUrlToBlob(dataUrl: string): Promise<Blob> {
  if (!dataUrl.startsWith("data:")) {
    return (await fetch(dataUrl)).blob();
  }
  const comma = dataUrl.indexOf(",");
  if (comma === -1) throw new Error("Invalid data URL");
  const header = dataUrl.slice(5, comma);
  const body = dataUrl.slice(comma + 1);
  const mime = header.split(";")[0] || "application/octet-stream";
  const isBase64 = header.split(";").includes("base64");
  if (!isBase64) {
    return new Blob([decodeURIComponent(body)], { type: mime });
  }
  const binary = atob(body);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Blob([bytes], { type: mime });
}

export async function downloadServerExport(assetId: string, filename: "model.glb" | "model.obj" | "model.stl") {
  const headers = new Headers();
  const token = await apiToken();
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
