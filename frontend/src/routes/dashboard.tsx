import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { allVersions, createProject, myProjects } from "@/lib/studio";

export const Route = createFileRoute("/dashboard")({ component: Dashboard });

function Dashboard() {
  const ready = useReady();
  useStudio();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const projects = ready ? myProjects() : [];
  const recent = ready ? allVersions().slice(0, 4) : [];

  return (
    <Shell>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-3xl text-fg">Projects</h1>
          <p className="text-muted">Each project is one object and every version you kept.</p>
        </div>
      </div>
      <form
        className="mt-6 flex flex-col gap-2 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          const p = createProject(name || "Untitled object");
          setName("");
          navigate({ to: "/new", search: { project: p.id } });
        }}
      >
        <input className="field sm:max-w-sm" placeholder="New object name" value={name} onChange={(e) => setName(e.target.value)} />
        <button className="btn btn-primary" type="submit">
          New project
        </button>
      </form>
      <div className="mt-8 grid gap-3">
        {projects.length === 0 ? (
          <p className="glass p-6 text-muted">No projects yet. Name an object and add photos.</p>
        ) : (
          projects.map((p) => (
            <Link key={p.id} to="/new" search={{ project: p.id }} className="glass flex items-center justify-between p-4">
              <span>
                <span className="block text-fg">{p.name}</span>
                <span className="text-sm text-muted">
                  {p.assetIds.length} photos · {p.versionIds.length} versions
                </span>
              </span>
              <span className="text-sm text-primary">Open</span>
            </Link>
          ))
        )}
      </div>
      <h2 className="mt-10 text-xl text-fg">Recent models</h2>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {recent.length === 0 ? <p className="text-muted">Completed models show up here.</p> : null}
        {recent.map((v) => (
          <Link key={v.id} to="/model" search={{ version: v.id }} className="glass p-4">
            <span className="text-fg">{v.label}</span>
            <span className="mt-1 block text-sm text-muted">{new Date(v.createdAt).toLocaleString()}</span>
          </Link>
        ))}
      </div>
    </Shell>
  );
}
