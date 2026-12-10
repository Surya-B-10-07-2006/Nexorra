import { createFileRoute, Link } from "@tanstack/react-router";
import {
  ArrowRight,
  Box,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  Eraser,
  Layers,
  Server,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { Navbar, useReady, useStudio } from "@/components/chrome";
import { Footer } from "@/components/footer";
import { Reveal } from "@/components/reveal";
import { useCurrentUserState } from "@/lib/auth/use-current-user";
import { currentUser, jobOf, myProjects, projectAssets } from "@/lib/studio";

const Hero3DScene = lazy(() => import("@/components/hero-3d").then((m) => ({ default: m.Hero3DScene })));

const TECH_LOGOS: ReadonlyArray<{ name: string; url: string }> = [
  {
    name: "Three.js",
    url: "https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3f/Three.js_Icon.svg/500px-Three.js_Icon.svg.png?utm_source=en.wikipedia.org&utm_campaign=parser&utm_content=thumbnail",
  },
  {
    name: "React 19",
    url: "https://thumb.wikimedia.org/wikipedia/commons/thumb/3/30/React_Logo_SVG.svg/330px-React_Logo_SVG.svg.png?utm_source=en.wikipedia.org&utm_campaign=parser&utm_content=thumbnail",
  },
  {
    name: "Supabase",
    url: "https://ph-files.imgix.net/8dff2ac5-c4f0-4b02-9055-a2a0019f139c.jpeg?auto=format",
  },
  {
    name: "Tailwind CSS",
    url: "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSqBp0E90wUQe3uAh3-7RXSKRt0AeWYS4xXjqQf2AKAP808_xJA1KtQOvkb&s=10",
  },
  {
    name: "FastAPI",
    url: "https://cdn.hashnode.com/res/hashnode/image/upload/v1712084815151/dd22a683-6a3c-421f-969a-d87354887e4e.jpeg",
  },
  {
    name: "TripoSR",
    url: "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcRDnt99xwPJIZB60aG7qSmm-TYvp5kILp7enBqPF9TM_4exl-F19IAukwg&s=10",
  },
  {
    name: "OpenCLIP",
    url: "https://openclip.app/favicon/web-app-manifest-512x512.png",
  },
  {
    name: "Python",
    url: "https://cdn.hashnode.com/res/hashnode/image/upload/v1737547325835/8a2b31e2-4f1b-4c48-bba0-838516ece276.png",
  },
  {
    name: "PostgreSQL",
    url: "https://images.icon-icons.com/2415/PNG/512/postgresql_plain_wordmark_logo_icon_146390.png",
  },
  {
    name: "ngrok",
    url: "https://images.seeklogo.com/logo-png/65/2/ngrok-logo-png_seeklogo-653273.png",
  },
  {
    name: "Kaggle GPU",
    url: "https://miro.medium.com/1*JSbnt_mxpFfkGtNtGbR40g.png",
  },
];

function TechLogoTile({ name, url, isDuplicate = false }: { name: string; url: string; isDuplicate?: boolean }) {
  const [failed, setFailed] = useState(false);
  return (
    <div
      aria-hidden={isDuplicate}
      className="flex h-[72px] w-[140px] shrink-0 items-center justify-center rounded-xl border border-border bg-white px-3 py-2 shadow-xs transition-colors hover:border-primary/40 dark:bg-slate-100"
    >
      {failed ? (
        <span className="text-center text-xs font-semibold text-slate-800">{name}</span>
      ) : (
        <img
          src={url}
          alt={isDuplicate ? "" : `${name} logo`}
          referrerPolicy="no-referrer"
          decoding="async"
          onError={() => setFailed(true)}
          className="max-h-12 max-w-full object-contain"
        />
      )}
    </div>
  );
}

export const Route = createFileRoute("/")({ component: Home });

const HOW_IT_WORKS = [
  {
    step: "01",
    title: "Upload photos",
    body: "Drop 1 to 8 pictures of an object. Nexorra checks blur, lighting, glare, resolution, and framing.",
    Icon: UploadCloud,
  },
  {
    step: "02",
    title: "Background removal",
    body: "The worker isolates the subject with rembg and scores semantic alignment with OpenCLIP.",
    Icon: Eraser,
  },
  {
    step: "03",
    title: "AI reconstruction",
    body: "TripoSR generates a 3D mesh asynchronously on a GPU worker while job stages stream live.",
    Icon: Sparkles,
  },
  {
    step: "04",
    title: "View and export",
    body: "Orbit the mesh in the Studio, inspect inferred surfaces, tweak materials, and export GLB, OBJ, or STL.",
    Icon: Download,
  },
];

const FEATURES = [
  {
    title: "3D Studio",
    badge: "frontend/",
    body: "React 19 + Three.js viewer with orbit controls, confidence overlay, inferred-surface ghosting, and live material tuning.",
    Icon: Box,
  },
  {
    title: "FastAPI Backend",
    badge: "backend/",
    body: "Authenticated project & asset API paired with Supabase Postgres and private Storage buckets for photos and outputs.",
    Icon: Server,
  },
  {
    title: "Async GPU Worker",
    badge: "worker/",
    body: "Runs TripoSR (via ImageTo3DProvider), rembg, and OpenCLIP on Kaggle Notebooks T4 GPU (or local GPU) via an API tunnel, reporting stage-by-stage progress.",
    Icon: Cpu,
  },
  {
    title: "Export Formats",
    badge: "GLB · OBJ · STL",
    body: "Download production-ready GLB with vertex colors, OBJ with material properties, or watertight STL for 3D printing.",
    Icon: Layers,
  },
];

const BUILT_ITEMS = [
  "Supabase Auth (email/password) with Row Level Security on profiles, projects, assets, and versions",
  "Photo quality scoring (blur, lighting, glare, resolution, framing) and retake tips",
  "Interactive Three.js Studio with GLB/OBJ/STL export and material controls",
  "Asynchronous FastAPI job queue + GPU worker (SF3D / TripoSR / rembg / OpenCLIP)",
];

const PLANNED_ITEMS = [
  "Owner-scoped DELETE /projects/{id} and DELETE /assets/{id} endpoints with storage cleanup",
  "Supabase Realtime live job progress streaming (pending owner SELECT RLS policy on jobs)",
  "Multi-view consistency improvements and automated mesh decimation presets",
];

function Home() {
  const [pointer, setPointer] = useState({ x: 0, y: 0 });
  const ready = useReady();
  const { user, isPending } = useCurrentUserState();
  useStudio();

  const studioUser = ready ? currentUser() : null;
  const displayName =
    studioUser?.name ||
    (user?.user_metadata?.display_name as string | undefined) ||
    user?.email?.split("@")[0] ||
    "there";
  const recentProjects = ready && user ? myProjects().slice(0, 3) : [];
  const authLoading = !ready || isPending;

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />

      <main className="flex-1">
        {/* Hero Section */}
        <section
          onPointerMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
            const ny = ((e.clientY - rect.top) / rect.height) * 2 - 1;
            setPointer({ x: nx, y: ny });
          }}
          className="relative mx-auto max-w-7xl px-4 pb-16 pt-12 sm:px-6 lg:px-8 lg:pb-24 lg:pt-20"
        >
          <div className="grid items-center gap-10 lg:grid-cols-12">
            <div className="lg:col-span-6">
              {authLoading ? (
                <div className="skel h-7 w-44 rounded-full" aria-hidden="true" />
              ) : user ? (
                <span className="inline-flex items-center gap-2 rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-xs font-semibold tracking-wide text-primary shadow-[var(--shadow-sm)]">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  Welcome back, {displayName}.
                </span>
              ) : (
                <span className="inline-flex items-center gap-2 rounded-full border border-border bg-surface px-3 py-1 text-xs font-semibold tracking-wide text-primary shadow-[var(--shadow-sm)]">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  3D Asset Generation Studio
                </span>
              )}
              <h1 className="mt-5 text-4xl font-bold tracking-tight text-fg sm:text-5xl lg:text-6xl">
                From Reality to 3D. From Imagination to Production.
              </h1>
              <p className="mt-5 max-w-xl text-base text-muted sm:text-lg">
                Turn 1 to 8 object photos into interactive 3D meshes. Nexorra pairs a React &amp; Three.js Studio with
                a FastAPI pipeline and an asynchronous GPU worker.
              </p>
              <div className="mt-8 flex flex-wrap items-center gap-3">
                {authLoading ? (
                  <>
                    <div className="skel h-11 w-40 rounded-full" aria-hidden="true" />
                    <div className="skel h-11 w-32 rounded-full" aria-hidden="true" />
                  </>
                ) : user ? (
                  <>
                    <Link to="/dashboard" className="btn btn-primary px-6">
                      <span>Go to dashboard</span>
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    </Link>
                    <Link to="/new" search={{ project: "" }} className="btn btn-ghost px-6">
                      Open studio
                    </Link>
                  </>
                ) : (
                  <>
                    <Link to="/login" search={{ mode: "signup" }} className="btn btn-primary px-6">
                      <span>Get started</span>
                      <ArrowRight className="h-4 w-4" aria-hidden="true" />
                    </Link>
                    <Link to="/login" search={{ mode: "login" }} className="btn btn-ghost px-6">
                      Open studio
                    </Link>
                  </>
                )}
              </div>
            </div>

            <div className="lg:col-span-6">
              <div className="glass relative aspect-[4/3] w-full overflow-hidden shadow-[var(--shadow-lg)]">
                <Suspense
                  fallback={
                    <div className="flex h-full w-full items-center justify-center bg-surface-2 text-sm text-muted">
                      Loading 3D preview...
                    </div>
                  }
                >
                  <Hero3DScene pointer={pointer} />
                </Suspense>
                <div className="pointer-events-none absolute bottom-3 left-3 right-3 flex items-center justify-between rounded-xl border border-border bg-surface/85 px-3 py-2 text-xs backdrop-blur-md">
                  <span className="font-medium text-fg">Interactive Placeholder Mesh</span>
                  <span className="text-muted">Move pointer to orbit</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Signed-in Recent Projects Strip */}
        {!authLoading && user ? (
          <section className="border-t border-border bg-surface/30 py-10">
            <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
              <div className="flex items-center justify-between gap-4">
                <h2 className="text-xl font-semibold text-fg">Your recent projects</h2>
                <Link to="/dashboard" className="inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">
                  <span>View all</span>
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>
              {recentProjects.length === 0 ? (
                <div className="glass mt-4 flex flex-wrap items-center justify-between gap-3 p-5">
                  <p className="text-sm text-muted">No projects yet. Upload 1 to 8 photos to start your first 3D model.</p>
                  <Link to="/dashboard" className="btn btn-primary min-h-9 px-4 text-sm">
                    Create project
                  </Link>
                </div>
              ) : (
                <div className="mt-4 grid gap-4 sm:grid-cols-3">
                  {recentProjects.map((p) => {
                    const assets = projectAssets(p.id);
                    const job = jobOf(p.id);
                    return (
                      <Link
                        key={p.id}
                        to="/dashboard"
                        className="glass flex items-center gap-3 p-4 transition-colors hover:border-primary/40"
                      >
                        <div className="h-12 w-12 shrink-0 overflow-hidden rounded-lg border border-border bg-surface-2">
                          {assets[0]?.dataUrl ? (
                            <img src={assets[0].dataUrl} alt={p.name} className="h-full w-full object-cover" />
                          ) : (
                            <div className="flex h-full w-full items-center justify-center text-muted">
                              <Box className="h-5 w-5 opacity-60" aria-hidden="true" />
                            </div>
                          )}
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-semibold text-fg">{p.name}</p>
                          <p className="text-xs text-muted">
                            {assets.length} photo{assets.length === 1 ? "" : "s"} · {job?.status ?? "idle"}
                          </p>
                        </div>
                      </Link>
                    );
                  })}
                </div>
              )}
            </div>
          </section>
        ) : null}

        {/* How It Works */}
        <section className="border-t border-border bg-surface/40 py-16 lg:py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <Reveal>
              <div className="max-w-2xl">
                <p className="text-xs font-semibold uppercase tracking-wider text-primary">Pipeline</p>
                <h2 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">How it works</h2>
                <p className="mt-3 text-muted">
                  From raw object photos to an exportable 3D mesh in four structured stages.
                </p>
              </div>
            </Reveal>

            <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
              {HOW_IT_WORKS.map(({ step, title, body, Icon }, idx) => (
                <Reveal key={step} delayMs={idx * 70}>
                  <article className="glass group h-full p-6 transition-[transform,border-color,box-shadow] duration-[var(--duration-normal)] ease-[var(--ease-out)] hover:-translate-y-1 hover:border-primary/50 hover:shadow-[var(--shadow-md)]">
                    <div className="flex items-center justify-between">
                      <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-primary/12 text-primary transition-colors group-hover:bg-primary group-hover:text-primary-ink">
                        <Icon className="h-5 w-5" aria-hidden="true" />
                      </span>
                      <span className="font-display text-sm font-semibold text-muted">{step}</span>
                    </div>
                    <h3 className="mt-5 text-lg font-semibold text-fg">{title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-muted">{body}</p>
                  </article>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* Features */}
        <section className="py-16 lg:py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <Reveal>
              <div className="max-w-2xl">
                <p className="text-xs font-semibold uppercase tracking-wider text-primary">Architecture</p>
                <h2 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">Built for real 3D workflows</h2>
                <p className="mt-3 text-muted">
                  Modular studio frontend, authenticated API, asynchronous GPU worker, and multi-format exports.
                </p>
              </div>
            </Reveal>

            <div className="mt-10 grid gap-5 sm:grid-cols-2">
              {FEATURES.map(({ title, badge, body, Icon }, idx) => (
                <Reveal key={title} delayMs={idx * 70}>
                  <article className="glass h-full p-6 transition-[transform,border-color,box-shadow] duration-[var(--duration-normal)] ease-[var(--ease-out)] hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-[var(--shadow-md)]">
                    <div className="flex items-start justify-between gap-4">
                      <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-primary/12 text-primary">
                        <Icon className="h-5 w-5" aria-hidden="true" />
                      </div>
                      <span className="rounded-full border border-border bg-surface-2 px-2.5 py-0.5 text-xs font-medium text-muted">
                        {badge}
                      </span>
                    </div>
                    <h3 className="mt-4 text-xl font-semibold text-fg">{title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-muted">{body}</p>
                  </article>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* Honest Status */}
        <section className="border-t border-border bg-surface/40 py-16 lg:py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <Reveal>
              <div className="max-w-2xl">
                <p className="text-xs font-semibold uppercase tracking-wider text-primary">Transparency</p>
                <h2 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">Honest project status</h2>
                <p className="mt-3 text-muted">
                  3D reconstruction runs asynchronously on the GPU worker (TripoSR by default via the{" "}
                  <code className="rounded bg-surface-2 px-1.5 py-0.5 text-xs">ImageTo3DProvider</code> interface,
                  configured with <code className="rounded bg-surface-2 px-1.5 py-0.5 text-xs">MODEL_BACKEND</code>).
                </p>
              </div>
            </Reveal>

            <div className="mt-10 grid gap-6 lg:grid-cols-2">
              <Reveal delayMs={50}>
                <div className="glass h-full p-6">
                  <div className="flex items-center gap-2 text-sm font-semibold text-success">
                    <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                    <span>What is built</span>
                  </div>
                  <ul className="mt-4 space-y-3 text-sm text-muted">
                    {BUILT_ITEMS.map((item) => (
                      <li key={item} className="flex items-start gap-2.5">
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-success" aria-hidden="true" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </Reveal>

              <Reveal delayMs={120}>
                <div className="glass h-full p-6">
                  <div className="flex items-center gap-2 text-sm font-semibold text-warn">
                    <Clock className="h-4 w-4" aria-hidden="true" />
                    <span>What is planned</span>
                  </div>
                  <ul className="mt-4 space-y-3 text-sm text-muted">
                    {PLANNED_ITEMS.map((item) => (
                      <li key={item} className="flex items-start gap-2.5">
                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-warn" aria-hidden="true" />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              </Reveal>
            </div>
          </div>
        </section>

        {/* Tech Stack */}
        <section className="py-16 lg:py-20">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <Reveal>
              <div className="max-w-2xl">
                <p className="text-xs font-semibold uppercase tracking-wider text-primary">Stack</p>
                <h2 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">Powered by open tools</h2>
              </div>
            </Reveal>

            <div className="tech-marquee mt-8" aria-label="Open tools powering Nexorra">
              <div className="tech-marquee-track">
                {[...TECH_LOGOS, ...TECH_LOGOS].map(({ name, url }, idx) => (
                  <TechLogoTile
                    key={`${name}-${idx}`}
                    name={name}
                    url={url}
                    isDuplicate={idx >= TECH_LOGOS.length}
                  />
                ))}
              </div>
            </div>
          </div>
        </section>
      </main>

      <Footer />
    </div>
  );
}
