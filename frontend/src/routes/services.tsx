import { createFileRoute, Link } from "@tanstack/react-router";
import { ArrowRight, Box, Cpu, Download, Eraser, Eye, History, Sparkles, UploadCloud } from "lucide-react";
import { useEffect } from "react";
import { Navbar } from "@/components/chrome";
import { Footer } from "@/components/footer";

export const Route = createFileRoute("/services")({
  head: () => ({ meta: [{ title: "Services — Nexorra" }] }),
  component: ServicesPage,
});

const SERVICES = [
  {
    title: "Single-Photo Upload & Quality Check",
    body: "Upload 1 photo of an object (JPEG, PNG, or WebP up to 25 MB). Nexorra scores blur, lighting, glare, resolution, and framing before queueing.",
    Icon: UploadCloud,
  },
  {
    title: "Background Removal",
    body: "The worker isolates the centered subject with rembg, filters speckles, and preserves clean foreground masks for reconstruction.",
    Icon: Eraser,
  },
  {
    title: "Automatic Label Suggestion",
    body: "OpenCLIP classifies the object category (such as mug, chair, figurine, or electronics) to guide category-aware framing and crop ratios.",
    Icon: Sparkles,
  },
  {
    title: "GPU 3D Reconstruction (TripoSR)",
    body: "An asynchronous GPU worker runs TripoSR to reconstruct the 3D mesh, bake a 1024px UV texture atlas when supported, and generate LOD variants.",
    Icon: Cpu,
  },
  {
    title: "Interactive 3D Viewer & Confidence Overlay",
    body: "Orbit, pan, zoom, switch between textured, solid, and wireframe modes, and toggle the confidence overlay to distinguish camera-seen surfaces from inferred back faces.",
    Icon: Eye,
  },
  {
    title: "GLB, OBJ & STL Export + History",
    body: "Run topology and triangle-budget checks, download GLB, OBJ, or STL meshes, and revisit past reconstructions anytime in Project History.",
    Icon: Download,
  },
] as const;

function ServicesPage() {
  useEffect(() => {
    document.title = "Services — Nexorra";
  }, []);

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-12 sm:px-6 lg:px-8">
        <div className="max-w-2xl">
          <p className="text-xs font-semibold uppercase tracking-wider text-primary">Services</p>
          <h1 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">From one object photo to an exportable 3D mesh</h1>
          <p className="mt-3 text-base text-muted">
            Nexorra pairs a React &amp; Three.js Studio with a FastAPI job queue, Supabase Storage, and an asynchronous GPU worker running TripoSR.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {SERVICES.map(({ title, body, Icon }) => (
            <article key={title} className="glass flex flex-col justify-between p-6">
              <div>
                <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-primary/12 text-primary">
                  <Icon className="h-5 w-5" aria-hidden="true" />
                </div>
                <h2 className="mt-4 text-lg font-semibold text-fg">{title}</h2>
                <p className="mt-2 text-sm leading-relaxed text-muted">{body}</p>
              </div>
            </article>
          ))}
        </div>

        <div className="glass mt-12 flex flex-wrap items-center justify-between gap-4 p-6">
          <div className="flex items-center gap-3">
            <Box className="h-6 w-6 text-primary" aria-hidden="true" />
            <div>
              <p className="font-semibold text-fg">Ready to reconstruct an object?</p>
              <p className="text-sm text-muted">Open the Studio or review your past reconstructions in History.</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link to="/dashboard" className="btn btn-primary px-5">
              <span>Open Studio</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
            <Link to="/history" className="btn btn-ghost px-5">
              <History className="h-4 w-4" aria-hidden="true" />
              <span>Project History</span>
            </Link>
          </div>
        </div>
      </main>
      <Footer />
    </div>
  );
}
