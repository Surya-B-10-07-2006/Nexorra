import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { apiAuth } from "@/lib/api";
import { logIn, signUp } from "@/lib/studio";

export const Route = createFileRoute("/login")({ component: Login });

function Login() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"login" | "signup">("signup");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      try {
        await apiAuth(mode === "signup" ? "signup" : "login", { name, email, password });
      } catch {
        // API offline: keep a local account so the studio still opens.
      }
      if (mode === "signup") await signUp(name, email, password);
      else await logIn(email, password);
      navigate({ to: "/dashboard" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-4 py-10">
      <Link to="/" className="font-display text-lg text-fg">
        Nexorra
      </Link>
      <h1 className="mt-6 text-3xl text-fg">{mode === "signup" ? "Create your studio" : "Welcome back"}</h1>
      <p className="mt-2 text-muted">Sign-in tries the pipeline API first, then keeps a copy in this browser so the studio still opens if the API is down.</p>
      <form onSubmit={submit} className="mt-6 grid gap-3">
        {mode === "signup" ? (
          <input className="field" placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
        ) : null}
        <input className="field" type="email" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <input
          className="field"
          type="password"
          placeholder="Password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        <button className="btn btn-primary" type="submit">
          {mode === "signup" ? "Sign up" : "Log in"}
        </button>
      </form>
      <button
        className="mt-4 text-left text-sm text-primary"
        onClick={() => setMode(mode === "signup" ? "login" : "signup")}
      >
        {mode === "signup" ? "Already have an account? Log in" : "New here? Create an account"}
      </button>
    </main>
  );
}
