import { Link, useRouter } from "@tanstack/react-router";
import { ArrowLeft, Box, Home, LayoutDashboard } from "lucide-react";
import { useEffect, useState } from "react";
import { Navbar } from "@/components/chrome";
import { useCurrentUserState } from "@/lib/auth/use-current-user";

export function NotFound() {
  const router = useRouter();
  const { user } = useCurrentUserState();
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const signedIn = mounted && Boolean(user);

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />

      <main className="mx-auto flex w-full max-w-3xl flex-1 items-center justify-center px-4 py-16">
        <section className="glass w-full max-w-lg p-8 text-center shadow-[var(--shadow-lg)]">
          <div className="mx-auto inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/15 text-primary ring-1 ring-primary/30">
            <Box className="h-7 w-7" aria-hidden="true" />
          </div>
          <p className="mt-4 text-xs font-semibold uppercase tracking-widest text-primary">404</p>
          <h1 className="mt-2 text-3xl font-semibold text-fg">Page not found</h1>
          <p className="mt-2 text-sm text-muted">
            The page or 3D resource you requested doesn&apos;t exist or may have been removed.
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            {signedIn ? (
              <Link to="/dashboard" className="btn btn-primary px-5">
                <LayoutDashboard className="h-4 w-4" aria-hidden="true" />
                <span>Go to dashboard</span>
              </Link>
            ) : (
              <Link to="/" className="btn btn-primary px-5">
                <Home className="h-4 w-4" aria-hidden="true" />
                <span>Go home</span>
              </Link>
            )}
            <button
              type="button"
              onClick={() => {
                if (typeof window !== "undefined" && window.history.length > 1) {
                  router.history.back();
                } else {
                  void router.navigate({ to: "/" });
                }
              }}
              className="btn btn-ghost px-5"
            >
              <ArrowLeft className="h-4 w-4" aria-hidden="true" />
              <span>Back</span>
            </button>
          </div>
        </section>
      </main>
    </div>
  );
}
