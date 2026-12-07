import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { currentUser, updateProfile, type ExportFormat, type Units } from "@/lib/studio";

export const Route = createFileRoute("/settings")({ component: SettingsPage });

function SettingsPage() {
  const ready = useReady();
  useStudio();
  const user = ready ? currentUser() : null;
  const [name, setName] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (user) setName(user.name);
  }, [user]);

  if (!user) return <Shell><p /></Shell>;

  return (
    <Shell>
      <h1 className="text-3xl text-fg">Settings</h1>
      <form
        className="mt-6 grid max-w-md gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          updateProfile({ name });
          setSaved(true);
        }}
      >
        <label className="text-sm text-muted">
          Name
          <input className="field mt-1" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <p className="text-sm text-muted">Email {user.email}</p>
        <label className="text-sm text-muted">
          Units
          <select
            className="field mt-1"
            value={user.units}
            onChange={(e) => updateProfile({ units: e.target.value as Units })}
          >
            <option value="mm">Millimeters</option>
            <option value="cm">Centimeters</option>
            <option value="in">Inches</option>
          </select>
        </label>
        <label className="text-sm text-muted">
          Default export
          <select
            className="field mt-1"
            value={user.exportFormat}
            onChange={(e) => updateProfile({ exportFormat: e.target.value as ExportFormat })}
          >
            <option value="glb">GLB</option>
            <option value="obj">OBJ</option>
            <option value="stl">STL</option>
          </select>
        </label>
        <button className="btn btn-primary" type="submit">
          Save profile
        </button>
        {saved ? <p className="text-sm text-primary">Saved.</p> : null}
      </form>
    </Shell>
  );
}
