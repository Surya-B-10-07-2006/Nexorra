export function buildContentSecurityPolicy(viteApiUrl?: string): string {
  const connectSources = [
    "'self'",
    "https://grok.com",
    "https://*.supabase.co",
    "wss://*.supabase.co",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
  ];
  const trimmed = viteApiUrl?.trim();
  if (trimmed && /^https?:\/\//i.test(trimmed)) {
    try {
      const origin = new URL(trimmed).origin;
      if (!connectSources.includes(origin)) {
        connectSources.push(origin);
      }
    } catch {
      // Ignore malformed VITE_API_URL
    }
  }
  return [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' https://grok.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: blob:",
    "worker-src 'self' blob:",
    `connect-src ${connectSources.join(" ")}`,
  ].join("; ") + ";";
}
