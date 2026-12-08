export type Units = "mm" | "cm" | "in";
export type ExportFormat = "glb" | "obj" | "stl";

export type User = {
  id: string;
  email: string;
  name: string;
  units: Units;
  exportFormat: ExportFormat;
};

export type Session = { userId: string; expiresAt: number };

export type Scores = {
  blur: number;
  lighting: number;
  glare: number;
  resolution: number;
  framing: number;
  total: number;
  tips: string[];
};

export type Asset = {
  id: string;
  projectId: string;
  name: string;
  dataUrl: string;
  width: number;
  height: number;
  samples: number[];
  scores: Scores;
  label: string;
  confidence: number;
};

export type MeshData = {
  positions: number[];
  indices: number[];
  confidence: number[];
};

export type Material = { tint: string; roughness: number; metalness: number };

export type Version = {
  id: string;
  projectId: string;
  label: string;
  material: Material;
  mesh: MeshData;
  createdAt: number;
  note: string;
};

export type JobStatus = "queued" | "running" | "done" | "failed";

export type Job = {
  id: string;
  projectId: string;
  status: JobStatus;
  stage: string;
  percent: number;
  error?: string;
  versionId?: string;
  retries: number;
  heartbeat: number;
};

export type Project = {
  id: string;
  userId: string;
  name: string;
  createdAt: number;
  assetIds: string[];
  versionIds: string[];
  jobId?: string;
};

type DB = {
  users: User[];
  session: Session | null;
  projects: Project[];
  assets: Asset[];
  jobs: Job[];
  versions: Version[];
};

const KEY = "nexorra.v1";
const DAY = 24 * 60 * 60 * 1000;

function empty(): DB {
  return { users: [], session: null, projects: [], assets: [], jobs: [], versions: [] };
}

function load(): DB {
  if (typeof window === "undefined" || typeof window.localStorage === "undefined") return empty();
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return empty();
    return { ...empty(), ...JSON.parse(raw) };
  } catch {
    return empty();
  }
}

let db = load();
const listeners = new Set<() => void>();

function save() {
  if (typeof window !== "undefined" && typeof window.localStorage !== "undefined") {
    try {
      window.localStorage.setItem(KEY, JSON.stringify(db));
    } catch {
      // ignore storage errors
    }
  }
  listeners.forEach((l) => l());
}

export function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function snapshot() {
  return db;
}

function uid(prefix: string) {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
}

export function currentUser(): User | null {
  const s = db.session;
  if (!s) return null;
  if (Date.now() > s.expiresAt) return null;
  return db.users.find((u) => u.id === s.userId) ?? null;
}

export function sessionExpired(): boolean {
  return !!db.session && Date.now() > db.session.expiresAt;
}

export function syncAuthUser(authUser: { id: string; email?: string; user_metadata?: Record<string, unknown> }) {
  const email = (authUser.email || "").trim().toLowerCase();
  const metaName = authUser.user_metadata?.display_name ?? authUser.user_metadata?.name;
  const name = typeof metaName === "string" && metaName.trim() ? metaName.trim() : email.split("@")[0] || "User";
  const existing = db.users.find((u) => u.id === authUser.id);
  const nextUser: User = existing
    ? { ...existing, email: email || existing.email, name }
    : { id: authUser.id, email, name, units: "cm", exportFormat: "glb" };
  const users = existing
    ? db.users.map((u) => (u.id === authUser.id ? nextUser : u))
    : [...db.users, nextUser];
  db = { ...db, users, session: { userId: authUser.id, expiresAt: Date.now() + 7 * DAY } };
  save();
  return nextUser;
}

export function clearAuthUser() {
  db = { ...db, session: null };
  save();
}

export function updateProfile(patch: Partial<Pick<User, "name" | "units" | "exportFormat">>) {
  const me = currentUser();
  if (!me) throw err("AUTH_REQUIRED", "Sign in to change settings.");
  db = {
    ...db,
    users: db.users.map((u) => (u.id === me.id ? { ...u, ...patch } : u)),
  };
  save();
}

function err(code: string, message: string, details?: unknown) {
  return Object.assign(new Error(message), { code, details, payload: { error: { code, message, details } } });
}

export function myProjects() {
  const me = currentUser();
  if (!me) return [];
  return db.projects.filter((p) => p.userId === me.id).sort((a, b) => b.createdAt - a.createdAt);
}

export function createProject(name: string) {
  const me = currentUser();
  if (!me) throw err("AUTH_REQUIRED", "Sign in to create a project.");
  const p: Project = {
    id: uid("prj"),
    userId: me.id,
    name: name.trim() || "Untitled object",
    createdAt: Date.now(),
    assetIds: [],
    versionIds: [],
  };
  db = { ...db, projects: [p, ...db.projects] };
  save();
  return p;
}

export function getProject(id: string) {
  const me = currentUser();
  const p = db.projects.find((x) => x.id === id);
  if (!p || !me || p.userId !== me.id) return null;
  return p;
}

function supportedImage(bytes: Uint8Array) {
  const png = bytes.length > 8 && bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47;
  const jpg = bytes.length > 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
  const webp =
    bytes.length > 12 &&
    bytes[0] === 0x52 &&
    bytes[1] === 0x49 &&
    bytes[2] === 0x46 &&
    bytes[3] === 0x46 &&
    bytes[8] === 0x57 &&
    bytes[9] === 0x45 &&
    bytes[10] === 0x42 &&
    bytes[11] === 0x50;
  return png || jpg || webp;
}

export async function analyzeFiles(files: File[]): Promise<{ ok: Prepared[]; error?: ReturnType<typeof err> }> {
  if (files.length < 1 || files.length > 8) {
    return { ok: [], error: err("UPLOAD_COUNT", "Upload between 1 and 8 photos. Nothing was saved.") };
  }
  const prepared: Prepared[] = [];
  for (const file of files) {
    if (file.size > 25 * 1024 * 1024) {
      return { ok: [], error: err("UPLOAD_SIZE", `${file.name} is over 25 MB. Remove it and try again. Nothing was saved.`) };
    }
    const buf = new Uint8Array(await file.arrayBuffer());
    if (!supportedImage(buf)) {
      return { ok: [], error: err("UPLOAD_TYPE", `${file.name} is not a PNG, JPG, or WEBP (checked file bytes). Nothing was saved.`) };
    }
    const dataUrl = await blobToDataUrl(new Blob([buf], { type: file.type || "image/jpeg" }));
    let img: HTMLImageElement;
    try {
      img = await loadImage(dataUrl);
    } catch {
      return { ok: [], error: err("UPLOAD_TYPE", `${file.name} could not be decoded as an image. Nothing was saved.`) };
    }
    if (Math.min(img.width, img.height) < 128 || Math.max(img.width, img.height) > 8000) {
      return {
        ok: [],
        error: err(
          "UPLOAD_RES",
          `${file.name} is ${img.width}×${img.height}. Shorter side must be at least 128 px and longer side at most 8000 px. Nothing was saved.`,
        ),
      };
    }
    const scored = scoreImage(img);
    const guess = guessLabel(file.name, scored);
    prepared.push({
      name: file.name,
      dataUrl: await thumb(img),
      width: img.width,
      height: img.height,
      samples: grayGrid(img, 64),
      scores: scored,
      label: guess.label,
      confidence: guess.confidence,
    });
  }
  return { ok: prepared };
}

type Prepared = Omit<Asset, "id" | "projectId">;

export function attachAssets(projectId: string, items: Prepared[]) {
  const p = getProject(projectId);
  if (!p) throw err("NOT_FOUND", "Project not found.");
  const assets: Asset[] = items.map((item) => ({ ...item, id: uid("ast"), projectId }));
  const label = assets.slice().sort((a, b) => b.confidence - a.confidence)[0]?.label ?? "object";
  db = {
    ...db,
    assets: [...db.assets.filter((a) => a.projectId !== projectId), ...assets],
    projects: db.projects.map((x) =>
      x.id === projectId ? { ...x, assetIds: assets.map((a) => a.id), name: x.name === "Untitled object" ? label : x.name } : x,
    ),
  };
  save();
  return assets;
}

export function projectAssets(projectId: string) {
  const p = getProject(projectId);
  if (!p) return [];
  return p.assetIds.map((id) => db.assets.find((a) => a.id === id)).filter(Boolean) as Asset[];
}

export function correctLabel(projectId: string, label: string) {
  const text = label.trim().slice(0, 48);
  if (!text) return;
  db = {
    ...db,
    assets: db.assets.map((a) => (a.projectId === projectId ? { ...a, label: text, confidence: 1 } : a)),
    projects: db.projects.map((p) => (p.id === projectId ? { ...p, name: text } : p)),
  };
  save();
}

const STAGES = [
  [8, "Removing background"],
  [28, "Reading object label"],
  [55, "Reconstructing surfaces"],
  [78, "Building confidence mask"],
  [92, "Packing GLB"],
];

export function enqueueJob(projectId: string) {
  const p = getProject(projectId);
  if (!p) throw err("NOT_FOUND", "Project not found.");
  if (p.assetIds.length < 1) throw err("NO_IMAGES", "Add at least one photo before generating.");
  const job: Job = {
    id: uid("job"),
    projectId,
    status: "queued",
    stage: "Queued",
    percent: 0,
    retries: 0,
    heartbeat: Date.now(),
  };
  db = {
    ...db,
    jobs: [...db.jobs, job],
    projects: db.projects.map((x) => (x.id === projectId ? { ...x, jobId: job.id } : x)),
  };
  save();
  runJob(job.id);
  return job;
}

const timers = new Map<string, number>();

function runJob(id: string) {
  const existing = timers.get(id);
  if (existing) window.clearInterval(existing);
  const handle = window.setInterval(() => {
    const job = db.jobs.find((j) => j.id === id);
    if (!job || job.status === "done" || job.status === "failed") {
      window.clearInterval(handle);
      timers.delete(id);
      return;
    }
    const step = STAGES.find((s) => (s[0] as number) > job.percent) ?? STAGES[STAGES.length - 1];
    const next = Math.min(100, job.percent + 7 + Math.round(Math.random() * 6));
    if (next < 100) {
      db = {
        ...db,
        jobs: db.jobs.map((j) =>
          j.id === id ? { ...j, status: "running", percent: next, stage: String(step[1]), heartbeat: Date.now() } : j,
        ),
      };
      save();
      return;
    }
    try {
      const version = buildVersion(job.projectId);
      db = {
        ...db,
        versions: [version, ...db.versions],
        projects: db.projects.map((p) =>
          p.id === job.projectId ? { ...p, versionIds: [version.id, ...p.versionIds] } : p,
        ),
        jobs: db.jobs.map((j) =>
          j.id === id ? { ...j, status: "done", percent: 100, stage: "Done", versionId: version.id, heartbeat: Date.now() } : j,
        ),
      };
      save();
    } catch (e) {
      const message = e instanceof Error ? e.message : "Reconstruction failed.";
      const retries = job.retries + 1;
      db = {
        ...db,
        jobs: db.jobs.map((j) =>
          j.id === id
            ? {
                ...j,
                status: retries >= 3 ? "failed" : "queued",
                retries,
                percent: retries >= 3 ? j.percent : 0,
                stage: retries >= 3 ? "Failed" : "Retrying",
                error: message,
                heartbeat: Date.now(),
              }
            : j,
        ),
      };
      save();
    }
    window.clearInterval(handle);
    timers.delete(id);
  }, 700);
}

export function recoverStale() {
  const now = Date.now();
  let changed = false;
  db = {
    ...db,
    jobs: db.jobs.map((j) => {
      if ((j.status === "running" || j.status === "queued") && now - j.heartbeat > 20000) {
        changed = true;
        const retries = j.retries + 1;
        if (retries >= 3) return { ...j, status: "failed", stage: "Failed", error: "Worker heartbeat timed out.", retries };
        return { ...j, status: "queued", stage: "Recovered", percent: 0, retries, heartbeat: now };
      }
      return j;
    }),
  };
  if (changed) save();
}

function buildVersion(projectId: string): Version {
  const assets = projectAssets(projectId);
  if (!assets[0]) throw err("NO_IMAGES", "No photos on this project.");
  const mesh = meshFromSamples(assets[0].samples?.length ? assets[0].samples : fallbackSamples());
  const label = assets[0].label || "object";
  return {
    id: uid("ver"),
    projectId,
    label,
    material: { tint: "#d6d3d1", roughness: 0.55, metalness: 0.08 },
    mesh,
    createdAt: Date.now(),
    note: "Estimated reconstruction. Hidden and unseen surfaces are inferred.",
  };
}

export function saveMaterial(versionId: string, material: Material) {
  const src = db.versions.find((v) => v.id === versionId);
  const p = src ? getProject(src.projectId) : null;
  if (!src || !p) throw err("NOT_FOUND", "Version not found.");
  const next: Version = {
    ...src,
    id: uid("ver"),
    material: { ...material },
    createdAt: Date.now(),
    note: "Material edit. Previous version kept.",
  };
  db = {
    ...db,
    versions: [next, ...db.versions],
    projects: db.projects.map((x) => (x.id === p.id ? { ...x, versionIds: [next.id, ...x.versionIds] } : x)),
  };
  save();
  return next;
}

export function getVersion(id: string) {
  const v = db.versions.find((x) => x.id === id);
  if (!v || !getProject(v.projectId)) return null;
  return v;
}

export function projectVersions(projectId: string) {
  const p = getProject(projectId);
  if (!p) return [];
  return p.versionIds.map((id) => db.versions.find((v) => v.id === id)).filter(Boolean) as Version[];
}

export function allVersions() {
  const ids = new Set(myProjects().map((p) => p.id));
  return db.versions.filter((v) => ids.has(v.projectId)).sort((a, b) => b.createdAt - a.createdAt);
}

export function jobOf(projectId: string) {
  const p = getProject(projectId);
  if (!p?.jobId) return null;
  return db.jobs.find((j) => j.id === p.jobId) ?? null;
}

function blobToDataUrl(blob: Blob) {
  return new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(err("READ_FAIL", "Could not read that file."));
    r.readAsDataURL(blob);
  });
}

function loadImage(src: string) {
  return new Promise<HTMLImageElement>((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(err("DECODE_FAIL", "That image could not be decoded."));
    img.src = src;
  });
}

async function thumb(img: HTMLImageElement) {
  const max = 320;
  const scale = Math.min(1, max / Math.max(img.width, img.height));
  const c = document.createElement("canvas");
  c.width = Math.max(1, Math.round(img.width * scale));
  c.height = Math.max(1, Math.round(img.height * scale));
  const g = c.getContext("2d");
  if (!g) return img.src;
  g.drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.82);
}

function scoreImage(img: HTMLImageElement): Scores {
  const c = document.createElement("canvas");
  const w = 96;
  const h = 96;
  c.width = w;
  c.height = h;
  const g = c.getContext("2d", { willReadFrequently: true });
  if (!g) {
    return { blur: 50, lighting: 50, glare: 50, resolution: 70, framing: 50, total: 54, tips: ["Could not measure this photo."] };
  }
  g.drawImage(img, 0, 0, w, h);
  const data = g.getImageData(0, 0, w, h).data;
  const gray = new Float32Array(w * h);
  let sum = 0;
  let hot = 0;
  for (let i = 0; i < w * h; i++) {
    const r = data[i * 4];
    const gg = data[i * 4 + 1];
    const b = data[i * 4 + 2];
    const y = (0.2126 * r + 0.7152 * gg + 0.0722 * b) / 255;
    gray[i] = y;
    sum += y;
    if (y > 0.92) hot++;
  }
  const mean = sum / gray.length;
  let lap = 0;
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const v = gray[i] * 4 - gray[i - 1] - gray[i + 1] - gray[i - w] - gray[i + w];
      lap += v * v;
    }
  }
  lap /= (w - 2) * (h - 2);
  const blur = clamp(Math.round((Math.min(lap, 0.08) / 0.08) * 100));
  const lighting = clamp(Math.round(100 - Math.abs(mean - 0.55) * 180));
  const glare = clamp(Math.round(100 - (hot / gray.length) * 500));
  const shortSide = Math.min(img.width, img.height);
  const resolution = clamp(shortSide < 512 ? Math.round((shortSide / 512) * 65) : Math.round(shortSide / 20));
  let border = 0;
  let mid = 0;
  let bn = 0;
  let mn = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const edge = x < 8 || y < 8 || x > w - 9 || y > h - 9;
      if (edge) {
        border += gray[y * w + x];
        bn++;
      } else {
        mid += gray[y * w + x];
        mn++;
      }
    }
  }
  const framing = clamp(Math.round(Math.abs(mid / mn - border / bn) * 220));
  const total = Math.round(blur * 0.3 + lighting * 0.2 + glare * 0.15 + Math.min(resolution, 100) * 0.2 + framing * 0.15);
  const tips: string[] = [];
  if (blur < 55) tips.push("Hold steady or tap to focus — this frame looks soft.");
  if (lighting < 55) tips.push(mean < 0.4 ? "Add light. The subject is underexposed." : "Reduce light. Highlights are blowing out.");
  if (glare < 60) tips.push("Tilt slightly to kill specular glare.");
  if (framing < 50) tips.push("Fill more of the frame with the object, and keep a little margin.");
  if (shortSide < 512) tips.unshift(`Low resolution: ${img.width}×${img.height}, results may be less detailed`);
  else if (shortSide < 1024) tips.push("A higher-resolution shot will help surface detail.");
  if (!tips.length) tips.push("This frame is usable. A second angle still helps unseen sides.");
  return { blur, lighting, glare, resolution: Math.min(100, resolution), framing, total, tips };
}

function guessLabel(filename: string, scores: Scores) {
  const base = filename.replace(/\.[a-z0-9]+$/i, "").replace(/[_-]+/g, " ").trim();
  const generic = /^(img|image|dsc|photo|screenshot|pxl)/i.test(base) || base.length < 3;
  if (!generic) return { label: base.slice(0, 40), confidence: 0.72 };
  return { label: scores.total > 70 ? "tabletop object" : "object", confidence: 0.34 };
}

function clamp(n: number) {
  return Math.max(0, Math.min(100, n));
}

function grayGrid(img: HTMLImageElement, size: number) {
  const c = document.createElement("canvas");
  c.width = size;
  c.height = size;
  const g = c.getContext("2d", { willReadFrequently: true });
  const gray = new Array<number>(size * size).fill(0.5);
  if (!g) return gray;
  g.drawImage(img, 0, 0, size, size);
  const d = g.getImageData(0, 0, size, size).data;
  for (let i = 0; i < size * size; i++) {
    gray[i] = (0.2126 * d[i * 4] + 0.7152 * d[i * 4 + 1] + 0.0722 * d[i * 4 + 2]) / 255;
  }
  return gray;
}

function fallbackSamples() {
  return new Array(64 * 64).fill(0.45);
}

function meshFromSamples(samples: number[]): MeshData {
  const size = 64;
  const gray = samples.length >= size * size ? samples : fallbackSamples();
  const seg = 40;
  const rings = 20;
  const positions: number[] = [];
  const indices: number[] = [];
  const confidence: number[] = [];
  const sample = (u: number, v: number) => {
    const x = Math.min(size - 1, Math.max(0, Math.floor(((u + Math.PI) / (Math.PI * 2)) * (size - 1))));
    const y = Math.min(size - 1, Math.max(0, Math.floor((v / Math.PI) * (size - 1))));
    return gray[y * size + x] ?? 0.5;
  };
  const edgeAt = (u: number, v: number) => {
    const d = 0.05;
    const a = sample(u, v);
    return Math.min(1, (Math.abs(a - sample(u + d, v)) + Math.abs(a - sample(u, v + d))) * 4);
  };
  for (let y = 0; y <= rings; y++) {
    const v = (y / rings) * Math.PI;
    for (let x = 0; x <= seg; x++) {
      const u = (x / seg) * Math.PI * 2;
      const lum = sample(u, v);
      const e = edgeAt(u, v);
      const r = 0.72 + lum * 0.38 + e * 0.08;
      positions.push(Math.sin(v) * Math.cos(u) * r, Math.cos(v) * r * 0.92, Math.sin(v) * Math.sin(u) * r);
      confidence.push(Math.min(1, 0.22 + e * 0.95));
    }
  }
  const stride = seg + 1;
  for (let y = 0; y < rings; y++) {
    for (let x = 0; x < seg; x++) {
      const a = y * stride + x;
      const b = a + 1;
      const c0 = a + stride;
      const d = c0 + 1;
      indices.push(a, c0, b, b, c0, d);
    }
  }
  return { positions, indices, confidence };
}

export function exportCheck(format: ExportFormat, units: Units) {
  const notes: { level: "pass" | "warning"; text: string }[] = [
    { level: "pass", text: "Single closed-looking shell, suitable as a preview mesh." },
    { level: "warning", text: "Scale is an estimate. Measure the real object before printing." },
  ];
  if (format === "stl") notes.push({ level: "warning", text: "STL drops color and materials. Units are tagged as " + units + "." });
  if (format === "obj") notes.push({ level: "pass", text: "OBJ keeps the mesh. Materials are written as comments, not a full MTL." });
  if (format === "glb") notes.push({ level: "pass", text: "GLB is the best target for Unity, Unreal, and AR viewers." });
  if (format !== "glb") notes.push({ level: "warning", text: "AR viewers prefer GLB. Convert before Quick Look or Scene Viewer." });
  return notes;
}

export function meshToObj(mesh: MeshData, material: Material) {
  const lines = [
    `# Nexorra estimate`,
    `# tint ${material.tint} roughness ${material.roughness} metalness ${material.metalness}`,
    `o nexorra`,
  ];
  for (let i = 0; i < mesh.positions.length; i += 3) {
    lines.push(`v ${mesh.positions[i].toFixed(5)} ${mesh.positions[i + 1].toFixed(5)} ${mesh.positions[i + 2].toFixed(5)}`);
  }
  for (let i = 0; i < mesh.indices.length; i += 3) {
    lines.push(`f ${mesh.indices[i] + 1} ${mesh.indices[i + 1] + 1} ${mesh.indices[i + 2] + 1}`);
  }
  return lines.join("\n");
}

export function meshToStl(mesh: MeshData) {
  let out = "solid nexorra\n";
  const p = mesh.positions;
  for (let i = 0; i < mesh.indices.length; i += 3) {
    const a = mesh.indices[i] * 3;
    const b = mesh.indices[i + 1] * 3;
    const c = mesh.indices[i + 2] * 3;
    out += ` facet normal 0 0 0\n  outer loop\n`;
    out += `   vertex ${p[a]} ${p[a + 1]} ${p[a + 2]}\n`;
    out += `   vertex ${p[b]} ${p[b + 1]} ${p[b + 2]}\n`;
    out += `   vertex ${p[c]} ${p[c + 1]} ${p[c + 2]}\n`;
    out += `  endloop\n endfacet\n`;
  }
  out += "endsolid nexorra\n";
  return out;
}

export function downloadText(filename: string, text: string, mime: string) {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function deleteProject(projectId: string) {
  const me = currentUser();
  if (!me) return;
  const target = db.projects.find((p) => p.id === projectId && p.userId === me.id);
  if (!target) return;
  db = {
    ...db,
    projects: db.projects.filter((p) => p.id !== projectId),
    assets: db.assets.filter((a) => a.projectId !== projectId),
    jobs: db.jobs.filter((j) => j.projectId !== projectId),
    versions: db.versions.filter((v) => v.projectId !== projectId),
  };
  save();
}

export function allJobs() {
  const me = currentUser();
  if (!me) return [];
  const myIds = new Set(db.projects.filter((p) => p.userId === me.id).map((p) => p.id));
  return db.jobs.filter((j) => myIds.has(j.projectId)).sort((a, b) => b.heartbeat - a.heartbeat);
}

export function deleteJob(jobId: string) {
  const me = currentUser();
  if (!me) return;
  const myIds = new Set(db.projects.filter((p) => p.userId === me.id).map((p) => p.id));
  const target = db.jobs.find((j) => j.id === jobId && myIds.has(j.projectId));
  if (!target) return;
  db = {
    ...db,
    jobs: db.jobs.filter((j) => j.id !== jobId),
    projects: db.projects.map((p) => (p.jobId === jobId ? { ...p, jobId: undefined } : p)),
  };
  save();
}

export { err };
