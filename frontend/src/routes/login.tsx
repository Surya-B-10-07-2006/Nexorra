import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { formatAuthError, getSupabaseClient } from "@/lib/supabase";

export const Route = createFileRoute("/login")({ component: Login });

function Login() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      const sb = getSupabaseClient();
      const trimmedEmail = email.trim().toLowerCase();
      if (mode === "signup") {
        const { data, error: authError } = await sb.auth.signUp({
          email: trimmedEmail,
          password,
          options: {
            data: { display_name: name.trim() || trimmedEmail.split("@")[0] },
          },
        });
        if (authError) {
          setError(formatAuthError(authError));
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
          password,
        });
        if (authError) {
          setError(formatAuthError(authError));
          return;
        }
        navigate({ to: "/dashboard" });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-4 py-10">
      <Link to="/" className="font-display text-lg text-fg">
        Nexorra
      </Link>
      <h1 className="mt-6 text-3xl text-fg">{mode === "signup" ? "Create your studio" : "Welcome back"}</h1>
      <p className="mt-2 text-muted">
        {mode === "signup"
          ? "Create an account with your email and password."
          : "Sign in with your email and password to open your studio."}
      </p>
      <form onSubmit={submit} className="mt-6 grid gap-3">
        {mode === "signup" ? (
          <input
            className="field"
            placeholder="Name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        ) : null}
        <input
          className="field"
          type="email"
          placeholder="Email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          className="field"
          type="password"
          placeholder="Password"
          required
          minLength={6}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        {notice ? <p className="text-sm text-primary">{notice}</p> : null}
        <button className="btn btn-primary" type="submit" disabled={submitting}>
          {submitting ? "Please wait..." : mode === "signup" ? "Sign up" : "Log in"}
        </button>
      </form>
      <button
        className="mt-4 text-left text-sm text-primary"
        type="button"
        onClick={() => {
          setError("");
          setNotice("");
          setMode(mode === "signup" ? "login" : "signup");
        }}
      >
        {mode === "signup" ? "Already have an account? Log in" : "New here? Create an account"}
      </button>
    </main>
  );
}
