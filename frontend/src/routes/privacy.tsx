import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import { Navbar } from "@/components/chrome";
import { Footer } from "@/components/footer";

export const Route = createFileRoute("/privacy")({
  head: () => ({ meta: [{ title: "Privacy Policy — Nexorra" }] }),
  component: PrivacyPage,
});

function PrivacyPage() {
  useEffect(() => {
    document.title = "Privacy Policy — Nexorra";
  }, []);

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-12 sm:px-6 lg:px-8">
        <p className="text-xs font-semibold uppercase tracking-wider text-primary">Legal &amp; Trust</p>
        <h1 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">Privacy Policy</h1>
        <p className="mt-2 text-sm text-muted">Last updated: December 10, 2026</p>

        <div className="glass mt-8 space-y-6 p-6 text-sm leading-relaxed text-muted sm:p-8">
          <p className="rounded-lg border border-border bg-surface-2/60 px-4 py-3 text-fg">
            <strong>Student Project Notice:</strong> Nexorra is an independent student engineering project built for 3D reconstruction research and demonstration.
          </p>

          <section>
            <h2 className="text-base font-semibold text-fg">1. Data We Collect</h2>
            <p className="mt-1.5">
              When you create an account, we collect your email address and optional display name through Supabase Auth. When you use the Studio, we store the object photos you upload, generated 3D models (GLB, OBJ, STL, confidence masks, and quality reports), and job metadata (stage, status, and timestamps).
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">2. Where Data Is Stored &amp; Processed</h2>
            <p className="mt-1.5">
              Account records, project metadata, and private file buckets are stored in Supabase (Postgres with Row Level Security and private Supabase Storage). Uploaded photos are temporarily fetched by an asynchronous GPU worker (running TripoSR, rembg, and OpenCLIP) solely to generate your 3D mesh and upload outputs back to your account.
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">3. No Sale or Advertising Sharing</h2>
            <p className="mt-1.5">
              Your email, uploaded photos, and generated 3D assets are never sold, rented, or shared with third parties for advertising or marketing.
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">4. Deletion &amp; Upload Rights</h2>
            <p className="mt-1.5">
              Deleting a project or asset in Nexorra permanently deletes its associated photos, generated models, and metadata. Only upload photos that you own or have permission to use.
            </p>
          </section>
        </div>
      </main>
      <Footer />
    </div>
  );
}
