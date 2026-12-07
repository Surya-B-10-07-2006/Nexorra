import type { ReactNode } from "react";
import { useEffect, useState, useSyncExternalStore } from "react";
import { Link, useNavigate } from "@tanstack/react-router";
import { currentUser, logOut, sessionExpired, snapshot, subscribe } from "@/lib/studio";

export function useStudio() {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

export function useReady() {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  return ready;
}

export function Shell({ children }: { children: ReactNode }) {
  const ready = useReady();
  const navigate = useNavigate();
  useStudio();
  const user = ready ? currentUser() : null;
  const expired = ready && sessionExpired();

  useEffect(() => {
    if (ready && !currentUser()) navigate({ to: "/login" });
  }, [ready, navigate, user]);

  if (!ready || !user) {
    return (
      <main className="mx-auto max-w-5xl px-4 py-10">
        <div className="skel h-8 w-40" />
        <div className="skel mt-6 h-40 w-full" />
      </main>
    );
  }

  return (
    <div className="app-shell">
      <header className="sticky top-0 z-20 border-b border-border bg-bg/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-3">
          <Link to="/dashboard" className="font-display text-lg font-semibold text-fg">
            Nexorra
          </Link>
          <nav className="ml-auto flex flex-wrap items-center gap-2 text-sm text-muted">
            <Link to="/dashboard" className="min-h-11 px-2 leading-[2.75rem]">
              Projects
            </Link>
            <Link to="/history" className="min-h-11 px-2 leading-[2.75rem]">
              History
            </Link>
            <Link to="/settings" className="min-h-11 px-2 leading-[2.75rem]">
              Settings
            </Link>
            <button
              className="btn btn-ghost min-h-11"
              onClick={() => {
                logOut();
                navigate({ to: "/" });
              }}
            >
              Log out
            </button>
          </nav>
        </div>
        {expired ? (
          <p className="bg-warn px-4 py-2 text-center text-sm text-primary-ink">
            Session expired. Sign in again to continue.
          </p>
        ) : null}
      </header>
      <div className="mx-auto max-w-6xl px-4 py-6">{children}</div>
    </div>
  );
}
