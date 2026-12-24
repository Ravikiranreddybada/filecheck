// The staff dashboard (plan 7.7). Every /api/ops route needs a login; the demo role sees sample orders only.
import { useEffect, useState, type FormEvent } from "react";
import { NavLink, Route, Routes } from "react-router";
import { api, ApiError } from "../shared/api";
import { Button, Card, ErrorText, Notice, Spinner } from "../shared/ui";
import { AnalyticsPage, AutoPage } from "./Analytics";
import { AlertsPage, JobsPage, SpecsPage } from "./Pages";
import { QueuePage } from "./Queue";

export type Me = { email: string; role: "operator" | "admin" | "demo" };

export function OpsApp() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);

  useEffect(() => {
    api<Me>("/api/ops/me").then(setMe).catch(() => setMe(null));
  }, []);

  if (me === undefined) return <div className="grid min-h-dvh place-items-center"><Spinner /></div>;
  if (me === null) return <Login onIn={setMe} />;

  const logout = async () => {
    await api("/api/ops/logout", { method: "POST" }).catch(() => undefined);
    setMe(null);
  };
  const tab = ({ isActive }: { isActive: boolean }) =>
    `rounded-lg px-3 py-2 text-sm font-semibold ${isActive ? "bg-brand text-white" : "text-brand hover:bg-brand/10"}`;

  return (
    <div className="min-h-dvh">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-2 px-4 py-3">
          <span className="mr-3 font-bold text-brand">FileCheck ops</span>
          <nav className="flex flex-wrap gap-1" aria-label="Ops">
            <NavLink to="/ops" end className={tab}>Queue</NavLink>
            <NavLink to="/ops/alerts" className={tab}>Alerts</NavLink>
            <NavLink to="/ops/analytics" className={tab}>Analytics</NavLink>
            <NavLink to="/ops/auto" className={tab}>Auto-approve</NavLink>
            {me.role === "admin" && <NavLink to="/ops/jobs" className={tab}>Failed jobs</NavLink>}
            <NavLink to="/ops/specs" className={tab}>Specs</NavLink>
          </nav>
          <span className="ml-auto text-xs text-muted" data-testid="ops-me">{me.email} · {me.role}</span>
          <Button tone="ghost" onClick={logout}>Log out</Button>
        </div>
      </header>
      {me.role === "demo" && (
        <div className="mx-auto max-w-7xl px-4 pt-3">
          <Notice tone="brand">Demo role: you see sample orders only, and you cannot change alerts, refunds or specs.</Notice>
        </div>
      )}
      <main className="mx-auto max-w-7xl px-4 py-5">
        <Routes>
          <Route index element={<QueuePage me={me} />} />
          <Route path="alerts" element={<AlertsPage me={me} />} />
          <Route path="analytics" element={<AnalyticsPage me={me} />} />
          <Route path="auto" element={<AutoPage me={me} />} />
          <Route path="jobs" element={<JobsPage />} />
          <Route path="specs" element={<SpecsPage me={me} />} />
        </Routes>
      </main>
    </div>
  );
}

function Login({ onIn }: { onIn: (m: Me) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onIn(await api<Me>("/api/ops/login", { method: "POST", json: { email, password } }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not log in.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-dvh place-items-center px-4">
      <Card className="w-full max-w-sm">
        <h1 className="mb-4 text-xl font-bold text-brand">Staff log in</h1>
        <form onSubmit={submit} className="space-y-3">
          <label className="block text-sm font-medium">Email
            <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-lg border border-line px-3 py-2" />
          </label>
          <label className="block text-sm font-medium">Password
            <input type="password" required autoComplete="current-password" value={password}
              onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-line px-3 py-2" />
          </label>
          <ErrorText error={error} />
          <Button type="submit" busy={busy} className="w-full">Log in</Button>
        </form>
        <p className="mt-4 text-xs text-muted">Demo login: demo@example.com / demo-pass-123 (sample orders only).</p>
      </Card>
    </div>
  );
}
