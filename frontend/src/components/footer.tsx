import { Link } from "@tanstack/react-router";
import { LogoMark } from "@/components/chrome";

const EXPLORE_LINKS = [
  { to: "/", label: "Home" },
  { to: "/dashboard", label: "Studio" },
  { to: "/services", label: "Services" },
  { to: "/faq", label: "FAQs" },
] as const;

const LEGAL_LINKS = [
  { to: "/privacy", label: "Privacy Policy" },
  { to: "/terms", label: "Terms of Use" },
] as const;

export function Footer() {
  const year = new Date().getFullYear();

  return (
    <footer className="border-t border-border bg-surface/60 py-10">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <Link
              to="/"
              className="inline-flex items-center gap-2.5 rounded-md font-display text-lg font-semibold text-fg transition-opacity hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <LogoMark />
              <span>Nexorra</span>
            </Link>
            <p className="mt-2 max-w-sm text-sm text-muted">
              3D Asset Generation Studio — upload a photo, reconstruct meshes asynchronously on GPU, and export GLB, OBJ, or STL.
            </p>
          </div>

          <nav aria-label="Footer sitemap" className="grid grid-cols-2 gap-8 sm:col-span-1 lg:col-span-7 lg:justify-items-end">
            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-fg">Explore</h2>
              <ul className="mt-3 space-y-2 text-sm text-muted">
                {EXPLORE_LINKS.map((item) => (
                  <li key={item.to}>
                    <Link
                      to={item.to}
                      className="rounded-sm transition-colors hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                    >
                      {item.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <h2 className="text-xs font-semibold uppercase tracking-wider text-fg">Legal &amp; Trust</h2>
              <ul className="mt-3 space-y-2 text-sm text-muted">
                {LEGAL_LINKS.map((item) => (
                  <li key={item.to}>
                    <Link
                      to={item.to}
                      className="rounded-sm transition-colors hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                    >
                      {item.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          </nav>
        </div>

        <div className="mt-8 border-t border-border pt-6 text-xs text-muted">
          © {year} Nexorra
        </div>
      </div>
    </footer>
  );
}
