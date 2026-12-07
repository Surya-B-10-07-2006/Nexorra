import { createFileRoute, Link } from "@tanstack/react-router";

export const Route = createFileRoute("/")({ component: Home });

function Home() {
  return (
    <main className="mx-auto max-w-5xl px-4 py-12">
      <p className="text-sm font-semibold tracking-wide text-primary">Nexorra</p>
      <h1 className="mt-3 max-w-xl text-4xl font-semibold text-fg sm:text-5xl">
        Object photos, turned into a model you can turn.
      </h1>
      <p className="mt-4 max-w-xl text-lg text-muted">
        Drop one to eight pictures of a thing. Nexorra scores the shots, estimates a 3D surface,
        and lets you inspect what was seen versus what was guessed.
      </p>
      <div className="mt-8 flex flex-wrap gap-3">
        <Link to="/login" className="btn btn-primary">
          Get started
        </Link>
        <Link to="/dashboard" className="btn btn-ghost">
          Open studio
        </Link>
      </div>
      <section className="mt-14 grid gap-4 sm:grid-cols-3">
        {[
          ["Check the photos", "Blur, light, glare, resolution, and framing, with a retake tip on each frame."],
          ["Watch the job", "Queued, running, done. Stages and a percent, refreshed while it works."],
          ["Inspect the estimate", "Orbit the mesh, fade inferred surfaces, recolor it, then export GLB, OBJ, or STL."],
        ].map(([title, body]) => (
          <article key={title} className="glass p-5">
            <h2 className="text-lg text-fg">{title}</h2>
            <p className="mt-2 text-sm text-muted">{body}</p>
          </article>
        ))}
      </section>
    </main>
  );
}
