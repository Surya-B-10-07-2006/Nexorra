import { createFileRoute } from "@tanstack/react-router";
import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { Navbar } from "@/components/chrome";
import { Footer } from "@/components/footer";

export const Route = createFileRoute("/faq")({
  head: () => ({ meta: [{ title: "FAQs — Nexorra" }] }),
  component: FaqPage,
});

const FAQS = [
  {
    q: "What image formats and file sizes are supported?",
    a: "Nexorra accepts standard JPEG, PNG, and WebP photos up to 25 MB per upload. For best results, upload a clear shot at 512 px or higher on the short side.",
  },
  {
    q: "How long does it take to generate a 3D model?",
    a: "Most jobs complete in roughly 30 to 90 seconds on the T4 GPU worker, depending on queue load and marching-cubes resolution. Job progress updates live in the Studio via Supabase Realtime and polling.",
  },
  {
    q: "How do I get the best reconstruction result?",
    a: "Use one centered object on a plain, uncluttered background with even, diffused lighting and minimal glare. Avoid busy backgrounds or multiple overlapping objects in the frame.",
  },
  {
    q: "What are the accuracy limits of single-photo reconstruction?",
    a: "Single-view reconstruction cannot directly observe occluded areas such as the back of an object or deep interior cavities. Unseen surfaces are AI-inferred by TripoSR and highlighted as inferred in the Studio confidence overlay.",
  },
  {
    q: "How do I delete a project and its uploaded files?",
    a: "You can delete any project or asset from your Dashboard or History. Deleting a project removes its database records as well as its uploaded photos and generated mesh outputs from storage.",
  },
  {
    q: "What does a preview or low-LOD load mean?",
    a: "When opening a finished model, the viewer loads the lightweight low-LOD GLB first for fast display and swaps to the full-resolution GLB as soon as it finishes downloading.",
  },
  {
    q: "Which export format should I use (GLB, OBJ, or STL)?",
    a: "Use GLB for Unity, Unreal Engine, other 3D editors, and web/AR viewers because it preserves textures and vertex colors. Use OBJ for general 3D DCC tools, and STL for 3D printing slicers (STL does not store color or units).",
  },
] as const;

function FaqPage() {
  const [openIdx, setOpenIdx] = useState<number | null>(0);

  useEffect(() => {
    document.title = "FAQs — Nexorra";
  }, []);

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-12 sm:px-6 lg:px-8">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-primary">Support</p>
          <h1 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">Frequently Asked Questions</h1>
          <p className="mt-3 text-base text-muted">
            Practical answers about photo uploads, GPU reconstruction time, accuracy, and 3D exports.
          </p>
        </div>

        <div className="mt-8 space-y-3">
          {FAQS.map((item, idx) => {
            const isOpen = openIdx === idx;
            const panelId = `faq-panel-${idx}`;
            return (
              <div key={item.q} className="glass overflow-hidden">
                <button
                  type="button"
                  aria-expanded={isOpen}
                  aria-controls={panelId}
                  onClick={() => setOpenIdx(isOpen ? null : idx)}
                  className="flex w-full items-center justify-between gap-4 px-5 py-4 text-left font-semibold text-fg transition-colors hover:bg-surface-2/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                >
                  <span>{item.q}</span>
                  <ChevronDown
                    className={`h-4 w-4 shrink-0 text-muted transition-transform duration-200 ${isOpen ? "rotate-180" : ""}`}
                    aria-hidden="true"
                  />
                </button>
                {isOpen ? (
                  <div id={panelId} className="border-t border-border px-5 py-4 text-sm leading-relaxed text-muted">
                    {item.a}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </main>
      <Footer />
    </div>
  );
}
