import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import "./theme.css";
import { api, JobInfo, longDate, Status } from "./api";
import { PersonDrawer } from "./components";
import { ChangesPage, CompaniesPage, JobPage, OverviewPage, SearchPage, SettingsPage } from "./pages";

const TABS = [
  ["search", "Search"], ["companies", "Companies"], ["job", "Job opening"], ["changes", "Changed jobs"],
  ["overview", "Overview"], ["settings", "Settings"],
] as const;
type Tab = (typeof TABS)[number][0];

function App() {
  const fromHash = (): Tab => {
    const h = location.hash.slice(1);
    return (TABS.some(([k]) => k === h) ? h : "search") as Tab;
  };
  const [tab, setTab] = useState<Tab>(fromHash);
  const [status, setStatus] = useState<Status | null>(null);
  const [statusErr, setStatusErr] = useState("");
  const [open, setOpen] = useState<{ id: number; job?: JobInfo | null } | null>(null);
  const [fresh, setFresh] = useState(0);  // bump to reset the search page
  const go = (k: Tab) => { if (k === "search") setFresh((n) => n + 1); setTab(k); };

  const loadStatus = useCallback(() => {
    api.status().then(setStatus).catch(() => setStatusErr("The app is not running. Start it again with: python3 start.py (on Windows: py start.py)"));
  }, []);
  useEffect(loadStatus, [loadStatus]);
  useEffect(() => { if (location.hash.slice(1) !== tab) location.hash = tab; }, [tab]);
  useEffect(() => {
    const onHash = () => setTab(fromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const onOpen = (id: number, job?: JobInfo | null) => setOpen({ id, job });

  return (
    <div className="shell">
      <header className="topbar">
        <button className="brand" onClick={() => go("search")} aria-label="Network Brain, new search"><span className="brand-mark" aria-hidden />Network Brain</button>
        <nav className="nav" aria-label="Sections">
          {TABS.map(([k, label]) => (
            <button key={k} aria-current={tab === k ? "page" : undefined} onClick={() => go(k)}>{label}</button>
          ))}
        </nav>
        {status?.ready && <span className="asof">Export of {longDate(status.export_date)}</span>}
      </header>
      {statusErr && <div className="error">{statusErr}</div>}
      {status && !status.ready && <div className="error">{status.message}</div>}
      {status?.missing_company_fields && (
        <div className="warnbox">
          Your export doesn't include companies and titles. Exports made after Dec 20, 2026 leave them out.
          Name search and warmth still work.
        </div>
      )}
      <main>
        {tab === "search" && <SearchPage key={fresh} onOpen={onOpen} status={status} />}
        {tab === "job" && <JobPage onOpen={onOpen} />}
        {tab === "companies" && <CompaniesPage onOpen={onOpen} />}
        {tab === "changes" && <ChangesPage onOpen={onOpen} />}
        {tab === "overview" && <OverviewPage status={status} />}
        {tab === "settings" && <SettingsPage status={status} onSaved={loadStatus} />}
      </main>
      {open && <PersonDrawer id={open.id} job={open.job} onClose={() => setOpen(null)} />}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
