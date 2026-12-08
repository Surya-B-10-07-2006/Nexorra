import { createFileRoute } from "@tanstack/react-router";
import { AlertCircle, CheckCircle2, Globe, Lock, Palette, ShieldCheck, User as UserIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { Shell, useReady, useStudio } from "@/components/chrome";
import { ThemeToggle } from "@/components/theme-toggle";
import { useCurrentUserState } from "@/lib/auth/use-current-user";
import { currentUser, updateProfile, type ExportFormat, type Units } from "@/lib/studio";
import { getSupabaseClient } from "@/lib/supabase";

export const Route = createFileRoute("/settings")({ component: SettingsPage });

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "es", label: "Español" },
  { value: "fr", label: "Français" },
  { value: "de", label: "Deutsch" },
  { value: "ja", label: "日本語" },
];

const TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Kolkata",
  "Asia/Tokyo",
];

function SettingsPage() {
  const ready = useReady();
  useStudio();
  const { user: authUser } = useCurrentUserState();
  const studioUser = ready ? currentUser() : null;

  // Section 1: Account & Profile
  const [displayName, setDisplayName] = useState("");
  const [language, setLanguage] = useState("en");
  const [timezone, setTimezone] = useState("UTC");
  const [units, setUnits] = useState<Units>("cm");
  const [exportFormat, setExportFormat] = useState<ExportFormat>("glb");
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileMsg, setProfileMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Section 3: Privacy & Security
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordSaving, setPasswordSaving] = useState(false);
  const [passwordMsg, setPasswordMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    if (studioUser) {
      setDisplayName(studioUser.name);
      setUnits(studioUser.units);
      setExportFormat(studioUser.exportFormat);
    }
    if (authUser) {
      const meta = authUser.user_metadata ?? {};
      if (typeof meta.display_name === "string" && meta.display_name) setDisplayName(meta.display_name);
      if (typeof meta.language === "string") setLanguage(meta.language);
      if (typeof meta.timezone === "string") setTimezone(meta.timezone);
    }
  }, [studioUser, authUser]);

  if (!studioUser && !authUser) {
    return (
      <Shell>
        <p />
      </Shell>
    );
  }

  const email = authUser?.email || studioUser?.email || "";

  async function saveProfileSection(e: React.FormEvent) {
    e.preventDefault();
    setProfileMsg(null);
    setProfileSaving(true);
    try {
      const trimmed = displayName.trim();
      updateProfile({ name: trimmed || email.split("@")[0], units, exportFormat });

      const sb = getSupabaseClient();
      if (authUser?.id) {
        // Save display_name to public.profiles (and units)
        const { error: dbErr } = await sb
          .from("profiles")
          .update({ display_name: trimmed || null, units })
          .eq("id", authUser.id);
        if (dbErr) throw dbErr;

        // Persist language & timezone in user metadata (and try profiles if columns exist)
        const { error: metaErr } = await sb.auth.updateUser({
          data: { display_name: trimmed, language, timezone },
        });
        if (metaErr) throw metaErr;
      }
      setProfileMsg({ type: "ok", text: "Profile preferences saved." });
    } catch (err) {
      setProfileMsg({
        type: "err",
        text: err instanceof Error ? err.message : "Could not save profile.",
      });
    } finally {
      setProfileSaving(false);
    }
  }

  async function savePasswordSection(e: React.FormEvent) {
    e.preventDefault();
    setPasswordMsg(null);

    if (newPassword.length < 8) {
      setPasswordMsg({ type: "err", text: "Password must be at least 8 characters long." });
      return;
    }
    if (!/[A-Z]/.test(newPassword) || !/[a-z]/.test(newPassword) || !/[0-9]/.test(newPassword)) {
      setPasswordMsg({
        type: "err",
        text: "Include at least one uppercase letter, one lowercase letter, and one number.",
      });
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordMsg({ type: "err", text: "Passwords do not match." });
      return;
    }

    setPasswordSaving(true);
    try {
      const sb = getSupabaseClient();
      const { error } = await sb.auth.updateUser({ password: newPassword });
      if (error) throw error;
      setNewPassword("");
      setConfirmPassword("");
      setPasswordMsg({ type: "ok", text: "Password updated successfully." });
    } catch (err) {
      setPasswordMsg({
        type: "err",
        text: err instanceof Error ? err.message : "Could not update password.",
      });
    } finally {
      setPasswordSaving(false);
    }
  }

  return (
    <Shell>
      <div className="mx-auto max-w-3xl space-y-6">
        <div>
          <h1 className="text-3xl font-semibold text-fg">Settings</h1>
          <p className="mt-1 text-sm text-muted">Manage your profile, theme appearance, and account security.</p>
        </div>

        {/* 1. Account & Profile */}
        <section className="glass p-6">
          <div className="flex items-center gap-2.5">
            <UserIcon className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-xl font-semibold text-fg">Account &amp; Profile</h2>
          </div>
          <p className="mt-1 text-sm text-muted">Your public display name, locale preferences, and studio defaults.</p>

          <form className="mt-5 grid gap-4" onSubmit={saveProfileSection}>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-fg">
                Display name
                <input
                  className="field mt-1.5"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Your name"
                />
              </label>

              <label className="block text-sm font-medium text-fg">
                Email address
                <input
                  className="field mt-1.5 cursor-not-allowed opacity-75"
                  value={email}
                  readOnly
                  aria-readonly="true"
                />
                <span className="mt-1 block text-xs text-muted">Used for sign-in and security alerts.</span>
              </label>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-fg">
                <span className="inline-flex items-center gap-1.5">
                  <Globe className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
                  Language
                </span>
                <select
                  className="field mt-1.5"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                >
                  {LANGUAGES.map((l) => (
                    <option key={l.value} value={l.value}>
                      {l.label}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block text-sm font-medium text-fg">
                Timezone
                <select
                  className="field mt-1.5"
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                >
                  {TIMEZONES.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-fg">
                Studio units
                <select
                  className="field mt-1.5"
                  value={units}
                  onChange={(e) => setUnits(e.target.value as Units)}
                >
                  <option value="mm">Millimeters (mm)</option>
                  <option value="cm">Centimeters (cm)</option>
                  <option value="in">Inches (in)</option>
                </select>
              </label>

              <label className="block text-sm font-medium text-fg">
                Default export format
                <select
                  className="field mt-1.5"
                  value={exportFormat}
                  onChange={(e) => setExportFormat(e.target.value as ExportFormat)}
                >
                  <option value="glb">GLB</option>
                  <option value="obj">OBJ</option>
                  <option value="stl">STL</option>
                </select>
              </label>
            </div>

            {profileMsg ? (
              <div
                role={profileMsg.type === "err" ? "alert" : "status"}
                className={`flex items-center gap-2 rounded-xl border p-3 text-sm ${
                  profileMsg.type === "ok"
                    ? "border-primary/30 bg-primary/10 text-fg"
                    : "border-danger/30 bg-danger/10 text-danger"
                }`}
              >
                {profileMsg.type === "ok" ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                ) : (
                  <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                <span>{profileMsg.text}</span>
              </div>
            ) : null}

            <div>
              <button className="btn btn-primary" type="submit" disabled={profileSaving}>
                {profileSaving ? "Saving..." : "Save profile"}
              </button>
            </div>
          </form>
        </section>

        {/* 2. Appearance */}
        <section className="glass p-6">
          <div className="flex items-center gap-2.5">
            <Palette className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-xl font-semibold text-fg">Appearance</h2>
          </div>
          <p className="mt-1 text-sm text-muted">
            Choose Light, Dark, or match your system preference. Updates the Studio, sidebar, and 3D viewer immediately.
          </p>
          <div className="mt-4">
            <ThemeToggle showLabels />
          </div>
        </section>

        {/* 3. Privacy & Security */}
        <section className="glass p-6">
          <div className="flex items-center gap-2.5">
            <Lock className="h-5 w-5 text-primary" aria-hidden="true" />
            <h2 className="text-xl font-semibold text-fg">Privacy &amp; Security</h2>
          </div>
          <p className="mt-1 text-sm text-muted">Update your password and review how your Nexorra account is protected.</p>

          <form className="mt-5 grid gap-4" onSubmit={savePasswordSection}>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block text-sm font-medium text-fg">
                New password
                <input
                  type="password"
                  autoComplete="new-password"
                  className="field mt-1.5"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="••••••••"
                />
              </label>

              <label className="block text-sm font-medium text-fg">
                Confirm new password
                <input
                  type="password"
                  autoComplete="new-password"
                  className="field mt-1.5"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="••••••••"
                />
              </label>
            </div>

            <p className="text-xs text-muted">
              Requirements: at least 8 characters, including one uppercase letter, one lowercase letter, and one number.
            </p>

            {passwordMsg ? (
              <div
                role={passwordMsg.type === "err" ? "alert" : "status"}
                className={`flex items-center gap-2 rounded-xl border p-3 text-sm ${
                  passwordMsg.type === "ok"
                    ? "border-primary/30 bg-primary/10 text-fg"
                    : "border-danger/30 bg-danger/10 text-danger"
                }`}
              >
                {passwordMsg.type === "ok" ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                ) : (
                  <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                <span>{passwordMsg.text}</span>
              </div>
            ) : null}

            <div>
              <button className="btn btn-primary" type="submit" disabled={passwordSaving}>
                {passwordSaving ? "Updating..." : "Update password"}
              </button>
            </div>
          </form>

          <div className="mt-6 flex items-start gap-3 rounded-xl border border-border bg-surface-2/60 p-4 text-xs text-muted">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
            <p>
              Your account is protected by Supabase Auth JWT sessions, Postgres Row Level Security (isolating your
              profiles, projects, assets, and versions), and private storage buckets served only through authenticated
              API routes.
            </p>
          </div>
        </section>
      </div>
    </Shell>
  );
}
