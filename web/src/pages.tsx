import { useEffect, useRef, useState } from "react";
import {
  api, Changes, CompanyPeople, CompanyRow, Insight, Insights, JobInfo, JobResponse, KV, longDate, SearchResponse, Settings, Stats, Status, warmthColor,
} from "./api";
import { ResultList, Temp } from "./components";

type Open = (id: number, job?: JobInfo | null) => void;

const EXAMPLES = [
  "healthcare people in product or leadership roles",
  "recruiters at big tech",
  "everyone at Google I have actually talked to",
  "AI startup founders I connected with this year",
  "data scientists at Amazon or AWS, senior and above",
  "people who messaged me first but I never replied",
  "people I lost touch with",
  "people I asked for a referral who never replied",
];

export function SearchPage({ onOpen, status }: { onOpen: Open; status: Status | null }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<SearchResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [hint, setHint] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const clear = () => { setQ(""); setRes(null); setErr(""); inputRef.current?.focus(); };

  useEffect(() => {
    if (q) return;
    const t = setInterval(() => setHint((h) => (h + 1) % EXAMPLES.length), 3200);
    return () => clearInterval(t);
  }, [q]);

  const run = async (query: string, extra?: { plan?: Record<string, unknown>; remove?: string }) => {
    setBusy(true); setErr("");
    try {
      setRes(await api.search({ query, ...extra }));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="ask">
        <h1>Who in my network can help with this?</h1>
        <form className="askbar" onSubmit={(e) => { e.preventDefault(); if (q.trim()) run(q); }}>
          <input ref={inputRef} value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Try "${EXAMPLES[hint]}"`}
            aria-label="Search your network" autoFocus onKeyDown={(e) => { if (e.key === "Escape") clear(); }} />
          {(res || q) && <button type="button" className="btn ghost" onClick={clear}>New search</button>}
          <button className="btn" disabled={busy || !q.trim()}>{busy ? "Searching" : "Search"}</button>
        </form>
        {!res && (
          <div className="examples">
            <span>Try</span>
            {EXAMPLES.map((x) => <button key={x} onClick={() => { setQ(x); run(x); }}>{x}</button>)}
          </div>
        )}
      </div>
      {err && <div className="error">{err}</div>}
      {res && (
        <>
          <div className="planline">
            <span className="lead">Understood as</span>
            {res.chips.length === 0 && <span className="notice">no filters</span>}
            {res.chips.map((c) => (
              <span className="chip" key={c.key}>
                {c.label}: <b>{c.value}</b>
                <button title={`Remove ${c.label}`} aria-label={`Remove filter ${c.label}`}
                  onClick={() => run(res.query, { plan: res.plan, remove: c.key })}>×</button>
              </span>
            ))}
            <span className="planner-tag">
              {res.planner === "claude" ? "parsed by Claude" : res.planner === "edited" ? "edited by you" : "parsed offline"}
            </span>
          </div>
          {res.notes.map((n) => <div className="notice" key={n}>{n}</div>)}
          {res.warnings.map((n) => <div className="notice warn" key={n}>{n}</div>)}
          <div className="resultbar">
            <span>{res.total === 0 ? "No matches" : `${res.total} ${res.total === 1 ? "person" : "people"}${res.total > res.results.length ? `, top ${res.results.length} shown` : ""}`}</span>
            <span>Ranked by 60% match and 40% warmth. Data as of {longDate(res.as_of)}.</span>
          </div>
          <ResultList people={res.results} onOpen={(id) => onOpen(id)}
            empty="No one matches every filter. Remove a filter above to widen the search." />
        </>
      )}
      {!res && status?.ready && (
        <p className="notice" style={{ marginTop: 40 }}>
          {status.people.toLocaleString()} connections, {status.two_way} with a two-way thread.
          Searches run on this machine{status.planner === "claude" ? ", and only your question is sent to Claude to parse it" : ""}.
        </p>
      )}
    </>
  );
}

export function JobPage({ onOpen, preset }: { onOpen: Open; preset?: { company: string; title?: string } | null }) {
  const [text, setText] = useState("");
  const [company, setCompany] = useState(preset?.company || "");
  const [title, setTitle] = useState(preset?.title || "");
  const [res, setRes] = useState<JobResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [colleagues, setColleagues] = useState(false);

  const run = async (body: Parameters<typeof api.job>[0]) => {
    setBusy(true); setErr("");
    try {
      const r = await api.job({ ...body, include_colleagues: colleagues });
      setRes(r);
      if (r.job.company) setCompany(r.job.company);
      if (r.job.title) setTitle(r.job.title);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (preset?.company) run({ company: preset.company, title: preset.title });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset]);

  const job = res?.job || null;
  return (
    <>
      <div className="page-head">
        <h1>Job opening</h1>
        <p>Paste a job description. You get the people at that company in three groups, warmest first.
          People at your current employer are left out unless you include them.</p>
      </div>
      <div className="field">
        <label htmlFor="jobtext">Job description</label>
        <textarea id="jobtext" value={text} onChange={(e) => setText(e.target.value)}
          placeholder="Paste the full job description" />
      </div>
      <div className="row-actions" style={{ marginTop: 10 }}>
        <button className="btn" disabled={busy || !text.trim()} onClick={() => run({ text })}>{busy ? "Finding people" : "Find people"}</button>
        <label className="toggle" style={{ margin: 0 }}>
          <input type="checkbox" checked={colleagues} onChange={(e) => setColleagues(e.target.checked)} /> Include my colleagues
        </label>
      </div>
      <div className="inline" style={{ marginTop: 6 }}>
        <div className="field"><label htmlFor="jc">Or type the company</label>
          <input id="jc" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="Stripe" /></div>
        <div className="field"><label htmlFor="jt">Role title (optional)</label>
          <input id="jt" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Senior Product Manager" /></div>
        <button className="btn ghost" style={{ marginBottom: 2 }} disabled={busy || !company.trim()}
          onClick={() => run({ company, title })}>Use these</button>
      </div>
      {err && <div className="error">{err}</div>}
      {res && (
        <>
          <div className="jobcard">
            <dl>
              <div><dt>Company</dt><dd>{res.company_labels.join(", ") || res.job.company || "Not found"}</dd></div>
              <div><dt>Role</dt><dd>{res.job.title || "Not found"}</dd></div>
              {res.job.function && <div><dt>Function</dt><dd>{res.job.function}</dd></div>}
              {res.job.seniority && <div><dt>Level</dt><dd>{res.job.seniority}</dd></div>}
              {res.job.location && <div><dt>Location</dt><dd>{res.job.location}</dd></div>}
              {res.counts && <div><dt>People there</dt><dd>{res.counts.at_company}</dd></div>}
            </dl>
            {res.notes.map((n) => <div className="notice" key={n}>{n}</div>)}
          </div>
          <Tier title="Warm doors" hint="At this company and you have a two-way thread. Start here." people={res.tiers.warm}
            total={res.counts?.warm} onOpen={(id) => onOpen(id, job)} />
          <Tier title="Right people, cold" hint="No real thread yet, but the right function, a recruiter, or a likely hiring manager."
            people={res.tiers.cold} total={res.counts?.cold} onOpen={(id) => onOpen(id, job)} />
          <Tier title="Bridges" hint="Shared school or past employer, group chats, or people you know at a related org."
            people={res.tiers.bridges} total={res.counts?.bridges} onOpen={(id) => onOpen(id, job)} />
        </>
      )}
    </>
  );
}

function Tier({ title, hint, people, total, onOpen }: { title: string; hint: string; people: JobResponse["tiers"]["warm"]; total?: number; onOpen: (id: number) => void }) {
  return (
    <div className="tier">
      <h2>{title} <span className="planner-tag">{total ?? people.length}</span></h2>
      <p className="hint">{hint}</p>
      <ResultList people={people} onOpen={onOpen} empty="No one in this group." />
    </div>
  );
}

export function ChangesPage({ onOpen }: { onOpen: Open }) {
  const [d, setD] = useState<Changes | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.changes().then(setD).catch((e) => setErr(e.message)); }, []);
  return (
    <>
      <div className="page-head">
        <h1>Changed jobs</h1>
        <p>People whose company or title changed between your last two LinkedIn exports. A new role is the easiest reason to reach out.</p>
      </div>
      {err && <div className="error">{err}</div>}
      {d && !d.previous && (
        <div className="list" style={{ marginTop: 22 }}><div className="empty">
          <h3>Only one export so far</h3>
          <p>Your current data is from {longDate(d.current)}. Later, download a new LinkedIn export, drop it in the
            <code> exports</code> folder next to the old one, and run start.py again. Changes show up here.</p>
        </div></div>
      )}
      {d && d.previous && (
        <>
          <p className="notice">{d.changes.length} changes between {longDate(d.previous)} and {longDate(d.current)}, warmest first.</p>
          <table className="table">
            <thead><tr><th>Person</th><th>Before</th><th>Now</th><th>Warmth</th></tr></thead>
            <tbody>
              {d.changes.map((c) => (
                <tr key={c.id} className="clickable" onClick={() => onOpen(c.id)}>
                  <td><b>{c.full_name}</b><div className="planner-tag">{c.kind}</div></td>
                  <td>{c.old_position} at {c.old_company}</td>
                  <td>{c.new_position} at {c.new_company}</td>
                  <td><Temp value={c.warmth} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

function Bars({ data, color, labelKey = "k", colorFor }: { data: KV[]; color?: string; labelKey?: "k" | "label"; colorFor?: (d: KV, i: number) => string }) {
  const max = Math.max(1, ...data.map((d) => d.n));
  return (
    <div className="bars">
      {data.map((d, i) => (
        <div className="b" key={d.k}>
          <span className="lbl" title={String(d[labelKey] ?? d.k)}>{String(d[labelKey] ?? d.k)}</span>
          <span className="t"><i style={{ width: `${(100 * d.n) / max}%`, background: colorFor ? colorFor(d, i) : color }} /></span>
          <span className="n">{d.n}</span>
        </div>
      ))}
    </div>
  );
}

function InsightCard({ i }: { i: Insight }) {
  return (
    <div className={`panel insight ${i.strong ? "" : "quiet"}`}>
      <h3>{i.title}</h3>
      <p className="takeaway">{i.takeaway}</p>
      {i.groups.length > 0 && (
        <div className="rates">
          {i.groups.map((g) => (
            <div className="rate" key={g.label}>
              <span className="lbl">{g.label}</span>
              <span className="t"><i style={{ width: `${Math.max(2, g.rate * 100)}%`, background: warmthColor(15 + g.rate * 85) }} /></span>
              <span className="n"><b>{Math.round(g.rate * 100)}%</b> <span>{g.replied} of {g.n}</span></span>
            </div>
          ))}
        </div>
      )}
      {i.note && <p className="inote">{i.note}</p>}
    </div>
  );
}

function OutreachInsights() {
  const [d, setD] = useState<Insights | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.insights().then(setD).catch((e) => setErr(e.message)); }, []);
  if (err) return <div className="error">{err}</div>;
  if (!d || !d.summary) return null;
  const strong = d.insights.filter((i) => i.strong);
  const quiet = d.insights.filter((i) => !i.strong);
  return (
    <section className="outreach">
      <h2>What your outreach says</h2>
      <p className="lede">{d.summary.text}</p>
      {d.playbook.length > 0 && (
        <div className="playbook">
          <h3>What would raise your reply rate</h3>
          <ol>{d.playbook.map((p) => <li key={p}>{p}</li>)}</ol>
        </div>
      )}
      <div className="insight-grid">{strong.map((i) => <InsightCard key={i.id} i={i} />)}</div>
      {quiet.length > 0 && (
        <details className="quiet-list">
          <summary>{quiet.length} more things I checked, with no clear pattern yet</summary>
          <div className="insight-grid">{quiet.map((i) => <InsightCard key={i.id} i={i} />)}</div>
        </details>
      )}
      <p className="inote">{d.caveat} Reply rate here means they replied after your first ask.</p>
    </section>
  );
}

export function OverviewPage({ status }: { status: Status | null }) {
  const [s, setS] = useState<Stats | null>(null);
  const [err, setErr] = useState("");
  const [view, setView] = useState<"network" | "outreach">(() => (sessionStorage.getItem("overviewView") as "network" | "outreach") || "network");
  useEffect(() => { sessionStorage.setItem("overviewView", view); }, [view]);
  useEffect(() => { api.stats().then(setS).catch((e) => setErr(e.message)); }, []);
  if (err) return <div className="error">{err}</div>;
  if (!s) return <div className="loading">Loading</div>;
  const wb = s.warmth_buckets;
  return (
    <>
      <div className="page-head">
        <h1>Overview</h1>
        <p>{view === "network" ? "What is in your network, and what the data cannot tell you." : "Patterns in how you reach out, and what gets replies."}</p>
      </div>
      <div className="seg subtabs" role="tablist" aria-label="Overview sections">
        <button role="tab" aria-selected={view === "network"} aria-pressed={view === "network"} onClick={() => setView("network")}>Your network</button>
        <button role="tab" aria-selected={view === "outreach"} aria-pressed={view === "outreach"} onClick={() => setView("outreach")}>Outreach patterns</button>
      </div>
      {view === "outreach" && <OutreachInsights />}
      {view === "network" && (<>
      <div className="bignums">
        <div><b>{status?.people.toLocaleString()}</b><span>connections</span></div>
        <div><b style={{ color: warmthColor(70) }}>{wb[0].n}</b><span>warm, 50 or more</span></div>
        <div><b>{status?.two_way}</b><span>two-way threads</span></div>
        <div><b>{s.awaiting_reply}</b><span>awaiting your reply</span></div>
        <div><b>{s.asks.total}</b><span>you asked for help, {s.asks.answered} replied</span></div>
        <div><b>{s.asks.referral_unanswered}</b><span>referral asks with no reply</span></div>
        <div><b>{s.flags.healthcare}</b><span>in healthcare</span></div>
        <div><b>{s.flags.ai}</b><span>at AI companies</span></div>
        <div><b>{s.flags.recruiters}</b><span>recruiters</span></div>
      </div>
      <div className="grid2">
        <div className="panel"><h3>Warmth</h3>
          <Bars data={wb} colorFor={(_, i) => warmthColor([75, 35, 5][i] ?? 5)} />
        </div>
        <div className="panel"><h3>Function</h3><Bars data={s.by_function} /></div>
        <div className="panel"><h3>Seniority</h3><Bars data={s.by_seniority} /></div>
        <div className="panel"><h3>Industry</h3><Bars data={s.by_industry.slice(0, 12)} labelKey="label" /></div>
        <div className="panel"><h3>Top companies</h3><Bars data={s.top_companies} /></div>
        <div className="panel"><h3>Connections added per year</h3><Bars data={s.by_year} /></div>
      </div>
      <div className="panel" style={{ marginTop: 18 }}>
        <h3>What this data cannot tell you</h3>
        <ul className="gaps">
          <li>Titles and companies are as of the {longDate(s.as_of)} export. People change jobs; re-export monthly.</li>
          <li>There is no location field, so the app cannot filter by city.</li>
          <li>There is no education or job history for your connections. "Shared school" only means their current company or title names one of your schools.</li>
          <li>Comments and reactions have no author. Any "possible comment" shown on a person is a first-name guess and labeled that way.</li>
          <li>Some rows in the export are blank (profiles LinkedIn hides) and are skipped. Few connections share an email.</li>
          <li>Function and seniority come from simple title rules, so a few are wrong. Company labels come from company names only.</li>
        </ul>
      </div>
      </>)}
    </>
  );
}

const WEIGHT_LABELS: Record<string, string> = {
  two_way_thread: "Two-way thread", volume_max: "Message volume (max)", recency_90d: "Last message under 90 days",
  recency_1y: "Last message under 1 year", recency_2y: "Last message under 2 years", they_initiated: "They reached out",
  endorsed_me: "Endorsed you", shared_background: "Shared school or employer", new_connection: "New connection, no messages",
};

export function SettingsPage({ status, onSaved }: { status: Status | null; onSaved: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [saved, setSaved] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { api.settings().then(setS).catch((e) => setErr(e.message)); }, []);
  if (!s) return err ? <div className="error">{err}</div> : <div className="loading">Loading</div>;

  const save = async (next: Settings) => {
    setErr("");
    try {
      setS(await api.saveSettings(next));
      setSaved("Saved");
      onSaved();
      setTimeout(() => setSaved(""), 1500);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const setW = (k: string, v: number) => setS({ ...s, warmth: { ...s.warmth, [k]: v } });

  return (
    <>
      <div className="page-head">
        <h1>Settings</h1>
        <p>Every score is a plain weighted sum. Change the weights here; they are stored in settings.json.</p>
      </div>
      {err && <div className="error">{err}</div>}
      <div className="settings-grid">
        <div className="panel">
          <h3>Warmth points</h3>
          {Object.keys(WEIGHT_LABELS).map((k) => (
            <div className="slider" key={k}>
              <label htmlFor={`w-${k}`}>{WEIGHT_LABELS[k]}</label>
              <input id={`w-${k}`} type="range" min={0} max={40} value={s.warmth[k]} onChange={(e) => setW(k, Number(e.target.value))} />
              <output>{s.warmth[k]}</output>
            </div>
          ))}
        </div>
        <div className="panel">
          <h3>Ranking</h3>
          <div className="slider">
            <label htmlFor="rw">Match weight</label>
            <input id="rw" type="range" min={0} max={100} value={Math.round(s.ranking.relevance_weight * 100)}
              onChange={(e) => { const v = Number(e.target.value) / 100; setS({ ...s, ranking: { ...s.ranking, relevance_weight: v, warmth_weight: Math.round((1 - v) * 100) / 100 } }); }} />
            <output>{s.ranking.relevance_weight.toFixed(2)}</output>
          </div>
          <div className="slider"><span>Warmth weight</span><span /><output>{s.ranking.warmth_weight.toFixed(2)}</output></div>
          <h3 style={{ marginTop: 22 }}>Models and privacy</h3>
          <p className="notice">
            Claude API key <span className={`pill ${status?.claude_key ? "on" : "off"}`}>{status?.claude_key ? "found" : "not set"}</span>{" "}
            Ollama <span className={`pill ${status?.ollama ? "on" : "off"}`}>{status?.ollama ? "running" : "not running"}</span>
          </p>
          <label className="toggle">
            <input type="checkbox" checked={s.planner.use_llm_when_available}
              onChange={(e) => setS({ ...s, planner: { use_llm_when_available: e.target.checked } })} />
            <span>Use Claude to parse questions when a key is set. Only the question text is sent.</span>
          </label>
          <label className="toggle">
            <input type="checkbox" checked={s.privacy.allow_claude_for_drafts}
              onChange={(e) => setS({ ...s, privacy: { allow_claude_for_drafts: e.target.checked } })} />
            <span>Allow Claude for drafts.</span>
          </label>
          {s.privacy.allow_claude_for_drafts && (
            <div className="warnbox">When this is on, drafting a note sends your recent messages with that person to the Claude API.
              Leave it off to keep message content on this machine.</div>
          )}
        </div>
      </div>
      <div className="row-actions" style={{ marginTop: 18 }}>
        <button className="btn" onClick={() => save(s)}>Save settings</button>
        <span className="notice">{saved}</span>
      </div>
    </>
  );
}

const INDUSTRY_HUE: Record<string, number> = {
  SW: 220, HW: 260, HC: 160, FIN: 200, CONS: 280, EDU: 35, RET: 330, MFG: 20, ENE: 50, AUTO: 0, MED: 300, TEL: 190,
  GOV: 210, NPO: 120, AERO: 240, RE: 25, LOG: 175, STAFF: 310, HOSP: 15, OTH: 215,
};

export function Monogram({ name, industry, size = 46 }: { name: string; industry: string | null; size?: number }) {
  const hue = INDUSTRY_HUE[industry || "OTH"] ?? 215;
  const letters = name.replace(/[^A-Za-z0-9& ]/g, "").split(/\s+/).filter(Boolean);
  const mono = letters.length > 1 && letters[0].length <= 4 && /^[A-Z&]+$/.test(letters[0]) ? letters[0].slice(0, 3)
    : (letters[0]?.[0] || "?") + (letters[1]?.[0] || "");
  return (
    <span className="monogram" aria-hidden style={{
      width: size, height: size, fontSize: size * (mono.length > 2 ? 0.28 : 0.36),
      background: `linear-gradient(140deg, hsl(${hue} 75% 92%), hsl(${(hue + 30) % 360} 70% 82%))`,
      color: `hsl(${hue} 50% 30%)`,
    }}>{mono.toUpperCase()}</span>
  );
}

type CSort = "people" | "talked" | "leaders" | "name";
const PAGE = 90;

export function CompaniesPage({ onOpen }: { onOpen: Open }) {
  const [rows, setRows] = useState<CompanyRow[] | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<CSort>("people");
  const [industry, setIndustry] = useState("");
  const [flag, setFlag] = useState<"" | "is_healthcare" | "is_ai" | "is_big_tech" | "talked">("");
  const [shown, setShown] = useState(PAGE);
  const [picked, setPicked] = useState<string | null>(null);
  const [people, setPeople] = useState<CompanyPeople | null>(null);

  useEffect(() => { api.companies().then(setRows).catch((e) => setErr(e.message)); }, []);
  useEffect(() => { setShown(PAGE); }, [q, sort, industry, flag]);
  useEffect(() => {
    if (!picked) return;
    setPeople(null);
    api.companyPeople(picked).then(setPeople).catch((e) => setErr(e.message));
  }, [picked]);

  if (err) return <div className="error">{err}</div>;
  if (!rows) return <div className="loading">Loading companies</div>;

  const industries = Array.from(new Map(rows.map((r) => [r.industry || "OTH", r.industry_label])).entries())
    .map(([k, label]) => ({ k, label, n: rows.filter((r) => (r.industry || "OTH") === k).reduce((a, r) => a + r.people, 0) }))
    .sort((a, b) => b.n - a.n);
  const needle = q.trim().toLowerCase();
  let list = rows.filter((r) =>
    (!needle || r.name.toLowerCase().includes(needle) || (r.sub_industry || "").toLowerCase().includes(needle)) &&
    (!industry || (r.industry || "OTH") === industry) &&
    (!flag || (flag === "talked" ? r.talked > 0 : r[flag])));
  list = [...list].sort((a, b) =>
    sort === "name" ? a.name.localeCompare(b.name) : (b[sort] - a[sort]) || (b.people - a.people) || a.name.localeCompare(b.name));
  const totalPeople = list.reduce((a, r) => a + r.people, 0);

  return (
    <>
      <div className="page-head">
        <h1>Companies</h1>
        <p>{rows.length.toLocaleString()} companies where you know someone. Pick one to see everyone there.</p>
      </div>
      <div className="cfilters">
        <input className="cfind" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a company or field"
          aria-label="Find a company" />
        <div className="seg" role="group" aria-label="Sort companies">
          {([["people", "Most people"], ["talked", "Most talked to"], ["leaders", "Most leaders"], ["name", "A to Z"]] as const).map(([k, l]) => (
            <button key={k} aria-pressed={sort === k} onClick={() => setSort(k)}>{l}</button>
          ))}
        </div>
      </div>
      <div className="pillrow" role="group" aria-label="Filter companies">
        {([["", "All"], ["talked", "You've talked to someone"], ["is_healthcare", "Healthcare"], ["is_ai", "AI"], ["is_big_tech", "Big tech"]] as const).map(([k, l]) => (
          <button key={k || "all"} className="pill-btn" aria-pressed={flag === k} onClick={() => setFlag(k)}>{l}</button>
        ))}
        <select className="pill-btn" value={industry} onChange={(e) => setIndustry(e.target.value)} aria-label="Industry">
          <option value="">Every industry</option>
          {industries.map((i) => <option key={i.k} value={i.k}>{i.label} ({i.n})</option>)}
        </select>
      </div>
      <p className="notice">{list.length.toLocaleString()} companies, {totalPeople.toLocaleString()} people</p>
      <div className="cgrid">
        {list.slice(0, shown).map((r) => (
          <button key={r.name} className={`ctile ${picked === r.name ? "on" : ""}`} onClick={() => setPicked(r.name)}>
            <Monogram name={r.name} industry={r.industry} />
            <span className="cinfo">
              <span className="cname">{r.name}</span>
              <span className="cmeta">{r.sub_industry || r.industry_label}</span>
              {r.talked > 0 && <span className="ctalk" style={{ color: warmthColor(60) }}>talked with {r.talked}</span>}
            </span>
            <span className="ccount"><b>{r.people}</b><span>{r.people === 1 ? "person" : "people"}</span></span>
          </button>
        ))}
      </div>
      {list.length > shown && (
        <div style={{ textAlign: "center", marginTop: 18 }}>
          <button className="btn ghost" onClick={() => setShown(shown + PAGE)}>Show {Math.min(PAGE, list.length - shown)} more</button>
        </div>
      )}
      {list.length === 0 && <div className="list"><div className="empty">No company matches. Clear the search or pick All.</div></div>}

      {picked && (
        <>
          <div className="scrim" onClick={() => setPicked(null)} />
          <aside className="drawer" role="dialog" aria-modal="true" aria-label={picked}>
            <button className="btn ghost small close" onClick={() => setPicked(null)}>Close</button>
            {(() => {
              const r = rows.find((x) => x.name === picked);
              return (
                <div className="drawer-head">
                  <Monogram name={picked} industry={r?.industry || null} size={60} />
                  <div>
                    <h2>{picked}</h2>
                    <div className="sub">{r?.sub_industry || r?.industry_label}{r?.parent ? `, part of ${r.parent}` : ""}</div>
                  </div>
                </div>
              );
            })()}
            {!people ? <div className="loading">Loading</div> : (
              <>
                <p className="notice" style={{ marginTop: 16 }}>
                  {people.people.length} {people.people.length === 1 ? "person" : "people"}, most senior first. Titles as of {longDate(people.as_of)}.
                </p>
                <ResultList people={people.people} onOpen={(id) => onOpen(id)} />
                {people.related.length > 0 && (
                  <p className="notice">Related orgs you can also open: {people.related.map((x, i) => (
                    <span key={x.name}>{i > 0 && ", "}<button className="linkish" onClick={() => setPicked(x.name)}>{x.name}</button></span>
                  ))}</p>
                )}
              </>
            )}
          </aside>
        </>
      )}
    </>
  );
}
