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
  const imgSources = [
    "'self'",
    "data:",
    "blob:",
    "https://thumb.wikimedia.org",
    "https://ph-files.imgix.net",
    "https://encrypted-tbn0.gstatic.com",
    "https://cdn.hashnode.com",
    "https://openclip.app",
    "https://avatars.githubusercontent.com",
    "https://cdn.jsdelivr.net",
    "https://i.pinimg.com",
    "https://miro.medium.com",
  ];
  return [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' https://grok.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    `img-src ${imgSources.join(" ")}`,
    "worker-src 'self' blob:",
    `connect-src ${connectSources.join(" ")}`,
  ].join("; ") + ";";
}
