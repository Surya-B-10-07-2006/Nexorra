import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { AlertCircle, CheckCircle2, Eye, EyeOff, Loader2, Lock, Mail, User } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { z } from "zod";
import { Navbar } from "@/components/chrome";
import { formatAuthError, getSupabaseClient } from "@/lib/supabase";

const Auth3DScene = lazy(() => import("@/components/auth-3d").then((m) => ({ default: m.Auth3DScene })));

export const Route = createFileRoute("/login")({
  validateSearch: (s: Record<string, unknown>) => ({
    mode: s.mode === "signup" ? ("signup" as const) : ("login" as const),
  }),
  component: Login,
});

const loginSchema = z.object({
  email: z.string().trim().email("Enter a valid email address."),
  password: z.string().min(6, "Password must be at least 6 characters."),
});

const signupSchema = loginSchema.extend({
  name: z.string().trim().max(80, "Name must be 80 characters or fewer.").optional(),
});

function passwordStrength(pw: string): { score: number; label: string; tone: string } {
  if (!pw) return { score: 0, label: "", tone: "bg-border" };
  let score = 0;
  if (pw.length >= 6) score += 1;
  if (pw.length >= 10) score += 1;
  if (/[A-Z]/.test(pw) && /[a-z]/.test(pw)) score += 1;
  if (/[0-9]/.test(pw) && /[^A-Za-z0-9]/.test(pw)) score += 1;

  if (score <= 1) return { score: 1, label: "Weak", tone: "bg-danger" };
  if (score === 2) return { score: 2, label: "Fair", tone: "bg-warn" };
  if (score === 3) return { score: 3, label: "Good", tone: "bg-primary" };
  return { score: 4, label: "Strong", tone: "bg-success" };
}

function isNetworkAuthError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const msg = String((err as { message?: unknown }).message ?? "").toLowerCase();
  const name = String((err as { name?: unknown }).name ?? "").toLowerCase();
  return (
    name === "authretryablefetcherror" ||
    msg.includes("failed to fetch") ||
    msg.includes("networkerror") ||
    msg.includes("err_name_not_resolved") ||
    msg.includes("load failed") ||
    msg.includes("network request failed")
  );
}

function Login() {
  const navigate = useNavigate();
  const { mode: initialMode } = Route.useSearch();
  const [mode, setMode] = useState<"login" | "signup">(initialMode);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<{ name?: string; email?: string; password?: string }>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const strength = useMemo(() => passwordStrength(password), [password]);

  function switchMode(next: "login" | "signup") {
    setMode(next);
    setError("");
    setNotice("");
    setFieldErrors({});
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    setFieldErrors({});

    const parsed =
      mode === "signup"
        ? signupSchema.safeParse({ name, email, password })
        : loginSchema.safeParse({ email, password });

    if (!parsed.success) {
      const nextErrors: { name?: string; email?: string; password?: string } = {};
      for (const issue of parsed.error.issues) {
        const key = issue.path[0];
        if (key === "name" || key === "email" || key === "password") {
          if (!nextErrors[key]) nextErrors[key] = issue.message;
        }
      }
      setFieldErrors(nextErrors);
      return;
    }

    setSubmitting(true);
    try {
      const sb = getSupabaseClient();
      const trimmedEmail = parsed.data.email.toLowerCase();
      if (mode === "signup") {
        const { data, error: authError } = await sb.auth.signUp({
          email: trimmedEmail,
          password: parsed.data.password,
          options: {
            data: { display_name: name.trim() || trimmedEmail.split("@")[0] },
          },
        });
        if (authError) {
          setError(
            isNetworkAuthError(authError)
              ? "Can't reach the sign-in server. Check your internet connection or try a different network."
              : formatAuthError(authError),
          );
          return;
        }
        if (data.session) {
          navigate({ to: "/dashboard" });
        } else {
          setNotice("Account created. Check your email to confirm your address before signing in.");
        }
      } else {
        const { error: authError } = await sb.auth.signInWithPassword({
          email: trimmedEmail,
          password: parsed.data.password,
        });
        if (authError) {
          setError(
            isNetworkAuthError(authError)
              ? "Can't reach the sign-in server. Check your internet connection or try a different network."
              : formatAuthError(authError),
          );
          return;
        }
        navigate({ to: "/dashboard" });
      }
    } catch (err) {
      setError(
        isNetworkAuthError(err)
          ? "Can't reach the sign-in server. Check your internet connection or try a different network."
          : err instanceof Error
            ? err.message
            : "Could not sign in.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-bg text-fg">
      <Navbar />

      <main className="mx-auto grid w-full max-w-7xl flex-1 items-stretch gap-8 px-4 py-8 sm:px-6 lg:grid-cols-12 lg:px-8 lg:py-12">
        {/* Left: 3D Scene */}
        <section className="relative hidden overflow-hidden rounded-[var(--radius-lg)] border border-border bg-surface shadow-[var(--shadow-lg)] lg:col-span-6 lg:flex lg:flex-col">
          <div className="relative flex-1">
            <Suspense
              fallback={
                <div className="flex h-full w-full items-center justify-center bg-surface-2 text-sm text-muted">
                  Loading 3D scene...
                </div>
              }
            >
              <Auth3DScene />
            </Suspense>
          </div>
          <div className="border-t border-border bg-surface/90 p-6 backdrop-blur-md">
            <Link to="/" className="text-xs font-semibold uppercase tracking-wider text-primary hover:underline">
              Nexorra Studio
            </Link>
            <h2 className="mt-1 text-xl font-semibold text-fg">
              From Reality to 3D. From Imagination to Production.
            </h2>
            <p className="mt-2 text-sm text-muted">
              Sign in to upload object photos, track asynchronous GPU reconstruction jobs, and export GLB, OBJ, or STL.
            </p>
          </div>
        </section>

        {/* Right: Auth Form */}
        <section className="flex items-center justify-center lg:col-span-6">
          <div className="glass w-full max-w-md p-6 shadow-[var(--shadow-lg)] sm:p-8">
            <div className="flex items-center justify-between gap-2">
              <h1 className="text-2xl font-semibold text-fg sm:text-3xl">
                {mode === "login" ? "Welcome back" : "Create account"}
              </h1>
            </div>
            <p className="mt-1.5 text-sm text-muted">
              {mode === "login"
                ? "Sign in with your Supabase account to access your 3D projects."
                : "Start turning object photos into interactive 3D models."}
            </p>

            {/* Animated Segmented Mode Switcher */}
            <div
              role="tablist"
              aria-label="Authentication mode"
              className="mt-6 grid grid-cols-2 rounded-full border border-border bg-surface-2 p-1"
            >
              <button
                type="button"
                role="tab"
                aria-selected={mode === "login"}
                onClick={() => switchMode("login")}
                className={`rounded-full py-2 text-sm font-semibold transition-[background-color,color,box-shadow] duration-[var(--duration-fast)] ease-[var(--ease-out)] ${
                  mode === "login" ? "bg-surface text-fg shadow-[var(--shadow-sm)]" : "text-muted hover:text-fg"
                }`}
              >
                Sign in
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "signup"}
                onClick={() => switchMode("signup")}
                className={`rounded-full py-2 text-sm font-semibold transition-[background-color,color,box-shadow] duration-[var(--duration-fast)] ease-[var(--ease-out)] ${
                  mode === "signup" ? "bg-surface text-fg shadow-[var(--shadow-sm)]" : "text-muted hover:text-fg"
                }`}
              >
                Create account
              </button>
            </div>

            <form className="mt-6 space-y-4" onSubmit={submit} noValidate>
              {/* Animated Name Field for Sign-up */}
              <div
                aria-hidden={mode !== "signup"}
                className={`grid transition-[grid-template-rows,opacity] duration-[var(--duration-normal)] ease-[var(--ease-out)] ${
                  mode === "signup" ? "grid-rows-[1fr] opacity-100" : "pointer-events-none grid-rows-[0fr] opacity-0"
                }`}
              >
                <div className="overflow-hidden">
                  <label className="block pb-1 text-sm font-medium text-fg" htmlFor="auth-name">
                    Display name
                  </label>
                  <div className="relative">
                    <User
                      className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
                      aria-hidden="true"
                    />
                    <input
                      id="auth-name"
                      type="text"
                      tabIndex={mode === "signup" ? 0 : -1}
                      className="field pl-10"
                      placeholder="Alex Mercer"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </div>
                  {fieldErrors.name ? (
                    <p className="mt-1 text-xs text-danger" role="alert">
                      {fieldErrors.name}
                    </p>
                  ) : null}
                </div>
              </div>

              <div>
                <label className="block pb-1 text-sm font-medium text-fg" htmlFor="auth-email">
                  Email address
                </label>
                <div className="relative">
                  <Mail
                    className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
                    aria-hidden="true"
                  />
                  <input
                    id="auth-email"
                    type="email"
                    autoComplete="email"
                    className="field pl-10"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>
                {fieldErrors.email ? (
                  <p className="mt-1 text-xs text-danger" role="alert">
                    {fieldErrors.email}
                  </p>
                ) : null}
              </div>

              <div>
                <label className="block pb-1 text-sm font-medium text-fg" htmlFor="auth-password">
                  Password
                </label>
                <div className="relative">
                  <Lock
                    className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
                    aria-hidden="true"
                  />
                  <input
                    id="auth-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete={mode === "login" ? "current-password" : "new-password"}
                    className="field pl-10 pr-10"
                    placeholder="At least 6 characters"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-muted hover:text-fg"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" aria-hidden="true" />
                    ) : (
                      <Eye className="h-4 w-4" aria-hidden="true" />
                    )}
                  </button>
                </div>
                {fieldErrors.password ? (
                  <p className="mt-1 text-xs text-danger" role="alert">
                    {fieldErrors.password}
                  </p>
                ) : null}

                {mode === "signup" && password.length > 0 ? (
                  <div className="mt-2">
                    <div className="grid grid-cols-4 gap-1.5">
                      {[1, 2, 3, 4].map((step) => (
                        <span
                          key={step}
                          className={`h-1.5 rounded-full transition-colors duration-[var(--duration-fast)] ${
                            step <= strength.score ? strength.tone : "bg-surface-2"
                          }`}
                        />
                      ))}
                    </div>
                    <p className="mt-1 text-xs text-muted">
                      Password strength: <span className="font-semibold text-fg">{strength.label}</span>
                    </p>
                  </div>
                ) : null}
              </div>

              {error ? (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{error}</span>
                </div>
              ) : null}

              {notice ? (
                <div
                  role="status"
                  className="flex items-start gap-2 rounded-xl border border-primary/30 bg-primary/10 p-3 text-sm text-fg"
                >
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                  <span>{notice}</span>
                </div>
              ) : null}

              <button className="btn btn-primary w-full" type="submit" disabled={submitting}>
                {submitting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    <span>{mode === "login" ? "Signing in..." : "Creating account..."}</span>
                  </>
                ) : mode === "login" ? (
                  "Sign in"
                ) : (
                  "Create account"
                )}
              </button>
            </form>
          </div>
        </section>
      </main>
    </div>
  );
}
