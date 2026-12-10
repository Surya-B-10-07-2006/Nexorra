import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import { Navbar } from "@/components/chrome";
import { Footer } from "@/components/footer";

export const Route = createFileRoute("/terms")({
  head: () => ({ meta: [{ title: "Terms of Use — Nexorra" }] }),
  component: TermsPage,
});

function TermsPage() {
  useEffect(() => {
    document.title = "Terms of Use — Nexorra";
  }, []);

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-12 sm:px-6 lg:px-8">
        <p className="text-xs font-semibold uppercase tracking-wider text-primary">Legal &amp; Trust</p>
        <h1 className="mt-2 text-3xl font-semibold text-fg sm:text-4xl">Terms of Use</h1>
        <p className="mt-2 text-sm text-muted">Last updated: December 10, 2026</p>

        <div className="glass mt-8 space-y-6 p-6 text-sm leading-relaxed text-muted sm:p-8">
          <section>
            <h2 className="text-base font-semibold text-fg">1. Acceptable Use &amp; Content Ownership</h2>
            <p className="mt-1.5">
              Only upload photos that you own or have explicit permission to use. Do not upload unlawful, abusive, or infringing material. You retain all rights to your uploaded photos and the 3D models generated from them.
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">2. Estimates &amp; No Warranty</h2>
            <p className="mt-1.5">
              Single-view 3D reconstructions are AI-generated estimates provided &ldquo;as is&rdquo; without warranty of geometric accuracy, dimensional scale, or fitness for a particular purpose. Hidden surfaces are inferred, and the service may be temporarily unavailable during maintenance or GPU worker downtime.
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">3. Account Suspension</h2>
            <p className="mt-1.5">
              Accounts may be suspended or removed for misuse, automated abuse of the GPU worker queue, or violation of these terms.
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">4. Third-Party Model Licenses</h2>
            <p className="mt-1.5">
              Reconstructions rely on open-source models and libraries—including TripoSR, rembg, and OpenCLIP—and remain subject to their respective upstream licenses.
            </p>
          </section>

          <section>
            <h2 className="text-base font-semibold text-fg">5. Contact</h2>
            <p className="mt-1.5">
              Questions about these terms can be sent to{" "}
              <span className="font-mono text-fg">[CONTACT_EMAIL_PLACEHOLDER]</span>.
            </p>
          </section>
        </div>
      </main>
      <Footer />
    </div>
  );
}
