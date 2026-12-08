import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import {
  ChevronDown,
  FolderKanban,
  History,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  User as UserIcon,
  X,
} from "lucide-react";
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { ThemeToggle } from "@/components/theme-toggle";
import { useCurrentUserState } from "@/lib/auth/use-current-user";
import { clearAuthUser, currentUser, snapshot, subscribe } from "@/lib/studio";
import { getSupabaseClient } from "@/lib/supabase";

export function useStudio() {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

export function useReady() {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  return ready;
}

const NAV_ITEMS = [
  { to: "/dashboard" as const, label: "Projects", Icon: FolderKanban },
  { to: "/history" as const, label: "History", Icon: History },
  { to: "/settings" as const, label: "Settings", Icon: Settings },
];

const SIDEBAR_COLLAPSED_KEY = "nexorra.sidebarCollapsed";

function LogoMark() {
  return (
    <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-primary/15 text-primary ring-1 ring-primary/30">
      <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M12 2 20 6.5v11L12 22 4 17.5v-11L12 2Z" />
        <path d="M12 22V12M20 6.5 12 12 4 6.5" />
      </svg>
    </span>
  );
}

export function Navbar({
  onMobileMenuToggle,
  showMobileMenuButton = false,
}: {
  onMobileMenuToggle?: () => void;
  showMobileMenuButton?: boolean;
}) {
  const ready = useReady();
  const navigate = useNavigate();
  const { user, isPending } = useCurrentUserState();
  const studioUser = ready ? currentUser() : null;
  const displayName =
    studioUser?.name ||
    (user?.user_metadata?.display_name as string | undefined) ||
    user?.email?.split("@")[0] ||
    "Account";
  const email = user?.email || studioUser?.email || "";
  const initials = displayName.slice(0, 2).toUpperCase();

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-bg/90 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4">
        <div className="flex items-center gap-2.5">
          {showMobileMenuButton ? (
            <button
              type="button"
              onClick={onMobileMenuToggle}
              aria-label="Open navigation menu"
              className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-surface text-fg transition-colors hover:bg-surface-2 lg:hidden"
            >
              <Menu className="h-5 w-5" aria-hidden="true" />
            </button>
          ) : null}
          <Link
            to={user ? "/dashboard" : "/"}
            className="inline-flex items-center gap-2.5 font-display text-lg font-semibold text-fg transition-opacity hover:opacity-90"
          >
            <LogoMark />
            <span>Nexorra</span>
          </Link>
        </div>

        <div className="flex items-center gap-2 sm:gap-3">
          <ThemeToggle />

          {!ready || isPending ? (
            <div className="skel h-10 w-24 rounded-full" aria-hidden="true" />
          ) : user ? (
            <DropdownMenu.Root>
              <DropdownMenu.Trigger asChild>
                <button
                  type="button"
                  aria-label="Account menu"
                  className="inline-flex h-10 items-center gap-2 rounded-full border border-border bg-surface px-2.5 text-sm font-medium text-fg transition-colors hover:bg-surface-2"
                >
                  <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-primary/15 text-xs font-semibold text-primary">
                    {initials}
                  </span>
                  <span className="hidden max-w-[120px] truncate sm:inline">{displayName}</span>
                  <ChevronDown className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
                </button>
              </DropdownMenu.Trigger>
              <DropdownMenu.Portal>
                <DropdownMenu.Content
                  align="end"
                  sideOffset={8}
                  className="z-50 min-w-[210px] rounded-xl border border-border bg-surface p-1.5 shadow-[var(--shadow-lg)]"
                >
                  <div className="border-b border-border px-2.5 py-2">
                    <p className="truncate text-sm font-semibold text-fg">{displayName}</p>
                    {email ? <p className="truncate text-xs text-muted">{email}</p> : null}
                  </div>
                  <DropdownMenu.Item asChild>
                    <Link
                      to="/settings"
                      className="mt-1 flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm text-fg outline-none transition-colors hover:bg-surface-2 focus:bg-surface-2"
                    >
                      <UserIcon className="h-4 w-4 text-muted" aria-hidden="true" />
                      <span>Account &amp; Settings</span>
                    </Link>
                  </DropdownMenu.Item>
                  <DropdownMenu.Separator className="my-1 h-px bg-border" />
                  <DropdownMenu.Item
                    onSelect={async () => {
                      try {
                        await getSupabaseClient().auth.signOut();
                      } finally {
                        clearAuthUser();
                        navigate({ to: "/" });
                      }
                    }}
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-2 text-sm text-danger outline-none transition-colors hover:bg-danger/10 focus:bg-danger/10"
                  >
                    <LogOut className="h-4 w-4" aria-hidden="true" />
                    <span>Log out</span>
                  </DropdownMenu.Item>
                </DropdownMenu.Content>
              </DropdownMenu.Portal>
            </DropdownMenu.Root>
          ) : (
            <Link to="/login" search={{ mode: "login" }} className="btn btn-primary min-h-10 px-4 text-sm">
              Sign in
            </Link>
          )}
        </div>
      </div>
    </header>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const ready = useReady();
  const navigate = useNavigate();
  const { user, isPending } = useCurrentUserState();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const [mobileOpen, setMobileOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  useStudio();

  useEffect(() => {
    try {
      setCollapsed(localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1");
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  useEffect(() => {
    if (ready && !isPending && !user) {
      navigate({ to: "/login", search: { mode: "login" } });
    }
  }, [ready, isPending, user, navigate]);

  function toggleCollapsed() {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        // ignore
      }
      return next;
    });
  }

  if (!ready || isPending || !user) {
    return (
      <main className="mx-auto max-w-5xl px-4 py-10">
        <div className="skel h-8 w-40" />
        <div className="skel mt-6 h-40 w-full" />
      </main>
    );
  }

  return (
    <div className="app-shell flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar showMobileMenuButton onMobileMenuToggle={() => setMobileOpen((v) => !v)} />

      <div className="mx-auto flex w-full max-w-7xl flex-1">
        {/* Desktop Sidebar */}
        <aside
          aria-label="Studio navigation"
          className={`hidden shrink-0 border-r border-border bg-surface/50 transition-[width] duration-[var(--duration-normal)] ease-[var(--ease-out)] lg:flex lg:flex-col ${
            collapsed ? "w-[72px]" : "w-60"
          }`}
        >
          <nav className="flex flex-1 flex-col gap-1.5 p-3">
            {NAV_ITEMS.map(({ to, label, Icon }) => {
              const active = pathname === to || (to === "/dashboard" && (pathname === "/new" || pathname === "/model"));
              return (
                <Link
                  key={to}
                  to={to}
                  title={collapsed ? label : undefined}
                  aria-current={active ? "page" : undefined}
                  className={`group relative flex h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium transition-colors duration-[var(--duration-fast)] ease-[var(--ease-out)] ${
                    active
                      ? "bg-primary/12 text-primary"
                      : "text-muted hover:bg-surface-2 hover:text-fg"
                  } ${collapsed ? "justify-center px-0" : ""}`}
                >
                  <span
                    aria-hidden="true"
                    className={`absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-primary transition-all duration-[var(--duration-normal)] ease-[var(--ease-out)] ${
                      active ? "scale-y-100 opacity-100" : "scale-y-0 opacity-0"
                    }`}
                  />
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  {!collapsed ? <span className="truncate">{label}</span> : null}
                </Link>
              );
            })}
          </nav>

          <div className="border-t border-border p-3">
            <button
              type="button"
              onClick={toggleCollapsed}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              className={`flex h-10 w-full items-center gap-2 rounded-xl px-3 text-xs font-medium text-muted transition-colors hover:bg-surface-2 hover:text-fg ${
                collapsed ? "justify-center px-0" : ""
              }`}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4 shrink-0" aria-hidden="true" />
              ) : (
                <>
                  <PanelLeftClose className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>Collapse</span>
                </>
              )}
            </button>
          </div>
        </aside>

        {/* Mobile Drawer Backdrop */}
        <div
          aria-hidden={!mobileOpen}
          onClick={() => setMobileOpen(false)}
          className={`fixed inset-0 z-40 bg-black/50 backdrop-blur-xs transition-opacity duration-[var(--duration-normal)] ease-[var(--ease-out)] lg:hidden ${
            mobileOpen ? "pointer-events-auto opacity-100" : "pointer-events-none opacity-0"
          }`}
        />

        {/* Mobile Slide-in Drawer */}
        <aside
          aria-label="Mobile navigation"
          aria-hidden={!mobileOpen}
          className={`fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-border bg-surface shadow-[var(--shadow-lg)] transition-transform duration-[var(--duration-normal)] ease-[var(--ease-out)] lg:hidden ${
            mobileOpen ? "translate-x-0" : "-translate-x-full"
          }`}
        >
          <div className="flex h-16 items-center justify-between border-b border-border px-4">
            <Link to="/dashboard" className="inline-flex items-center gap-2.5 font-display text-lg font-semibold text-fg">
              <LogoMark />
              <span>Nexorra</span>
            </Link>
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation menu"
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-border text-muted hover:bg-surface-2 hover:text-fg"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
          <nav className="flex flex-1 flex-col gap-1.5 p-4">
            {NAV_ITEMS.map(({ to, label, Icon }) => {
              const active = pathname === to || (to === "/dashboard" && (pathname === "/new" || pathname === "/model"));
              return (
                <Link
                  key={to}
                  to={to}
                  aria-current={active ? "page" : undefined}
                  className={`relative flex h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium transition-colors duration-[var(--duration-fast)] ${
                    active
                      ? "bg-primary/12 text-primary"
                      : "text-muted hover:bg-surface-2 hover:text-fg"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-primary transition-all duration-[var(--duration-normal)] ease-[var(--ease-out)] ${
                      active ? "scale-y-100 opacity-100" : "scale-y-0 opacity-0"
                    }`}
                  />
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{label}</span>
                </Link>
              );
            })}
          </nav>
        </aside>

        {/* Main Content (16px side gutter via px-4) */}
        <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8">{children}</main>
      </div>
    </div>
  );
}
