import { Fragment, useEffect, useRef, useState } from "react";
import { api, Draft, JobInfo, longDate, monthYear, Person, PersonDetail, warmthColor, warmthWord } from "./api";

export function Temp({ value }: { value: number }) {
  const c = warmthColor(value);
  return (
    <div className="temp" title={`Warmth ${value} of 100`}>
      <span className="num" style={{ color: c }}>{value}</span>
      <span className="bar" aria-hidden><i style={{ width: `${Math.max(4, value)}%`, background: c }} /></span>
    </div>
  );
}

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return Math.abs(h);
}

export function initials(name: string): string {
  const parts = name.replace(/[^\p{L}\s-]/gu, " ").split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return ((parts[0][0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

/** Initials on a soft two-tone gradient picked from the name; the ring shows warmth. */
export function Avatar({ name, warmth, size = 44 }: { name: string; warmth?: number; size?: number }) {
  const h = hash(name);
  const hue = h % 360;
  const hue2 = (hue + 40 + (h >> 8) % 60) % 360;
  return (
    <span className="avatar" aria-hidden style={{
      width: size, height: size, fontSize: size * 0.36,
      background: `linear-gradient(135deg, hsl(${hue} 70% 86%), hsl(${hue2} 65% 76%))`,
      color: `hsl(${hue} 45% 28%)`,
      boxShadow: warmth === undefined ? undefined : `0 0 0 2px #fff, 0 0 0 4px ${warmthColor(warmth)}`,
    }}>{initials(name)}</span>
  );
}

export function ResultRow({ p, onOpen }: { p: Person; onOpen: (id: number) => void }) {
  const tags: string[] = [];
  if (p.is_recruiter) tags.push("Recruiter");
  else if (p.is_hiring_manager_likely) tags.push("Likely hiring manager");
  if (p.is_colleague) tags.push("Colleague");
  if (p.seniority && !p.relevance_reasons.some((r) => r.startsWith(p.seniority as string))) tags.push(p.seniority);
  if (p.industry) tags.push(p.industry);
  return (
    <button className="row" onClick={() => onOpen(p.id)} aria-label={`Open ${p.name}`}>
      <span className="edge"><Avatar name={p.name} warmth={p.warmth} /></span>
      <div className="body">
        <div className="name">{p.name}</div>
        <div className="role">{p.title || "No title listed"}{p.company ? ` at ${p.company}` : ""}</div>
        <div className="why">{p.line}</div>
        <div className="tags">
          {p.relevance_reasons.map((r) => <span key={r} className="tag reason">{r}</span>)}
          {tags.filter((t) => !p.relevance_reasons.some((r) => r.toLowerCase() === t.toLowerCase()))
            .map((t) => <span key={t} className="tag">{t}</span>)}
        </div>
      </div>
      <div className="meter">
        <Temp value={p.warmth} />
        <span className="word">{warmthWord(p.warmth)}</span>
        {p.relevance > 0 && <span className="rel">match {p.relevance}</span>}
      </div>
    </button>
  );
}

export function ResultList({ people, onOpen, empty }: { people: Person[]; onOpen: (id: number) => void; empty?: string }) {
  if (!people.length) return <div className="list"><div className="empty">{empty || "No one here."}</div></div>;
  return <div className="list">{people.map((p) => <ResultRow key={p.id} p={p} onOpen={onOpen} />)}</div>;
}

const PURPOSE_LABEL: Record<string, string> = {
  reconnect: "Reconnect", referral: "Ask about a role", congrats: "Congratulate", reply: "Reply late", followup: "Follow up", intro: "Introduce myself",
};

export function PersonDrawer({ id, job, onClose }: { id: number; job?: JobInfo | null; onClose: () => void }) {
  const [d, setD] = useState<PersonDetail | null>(null);
  const [err, setErr] = useState("");
  const [purpose, setPurpose] = useState<string>("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [extra, setExtra] = useState("");
  const [copied, setCopied] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setD(null); setDraft(null); setErr("");
    api.person(id, true).then((x) => {
      setD(x);
      setPurpose(job ? "referral" : x.suggested_purpose);
    }).catch((e) => setErr(String(e.message || e)));
  }, [id, job]);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const makeDraft = async () => {
    if (!d) return;
    setDrafting(true); setCopied(false);
    try {
      setDraft(await api.draft({ person_id: d.id, purpose, job: job || null, extra }));
    } catch (e) {
      setErr(String((e as Error).message));
    } finally {
      setDrafting(false);
    }
  };

  const it = d?.interactions || {};
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={d ? d.name : "Person"}>
        <button ref={closeRef} className="btn ghost small close" onClick={onClose}>Close</button>
        {err && <div className="error">{err}</div>}
        {!d ? <div className="loading">Loading</div> : (
          <>
            <div className="drawer-head">
              <Avatar name={d.name} warmth={d.warmth} size={60} />
              <h2>{d.name}</h2>
            </div>
            <div className="sub">{d.title || "No title listed"}{d.company ? ` at ${d.company}` : ""}</div>
            <div className="draftmeta">Title and company as of {longDate(d.as_of)} export. Titles go stale.</div>
            <div className="row-actions" style={{ marginTop: 14 }}>
              <a className="btn ghost small" href={d.url} target="_blank" rel="noreferrer" style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}>Open LinkedIn profile</a>
              {d.email && <span className="tag">{d.email}</span>}
            </div>

            <section>
              <h4>Warmth {d.warmth} of 100</h4>
              <p style={{ margin: "0 0 10px", fontSize: 14 }}>{d.line}</p>
              <div className="breakdown">
                {d.warmth_components.length === 0 && <div className="item">No warmth signals yet.<span /></div>}
                {d.warmth_components.map((c) => (
                  <div className="item" key={c.key}>
                    <div>{c.label}{c.detail ? <span>, {c.detail}</span> : null}</div>
                    <b>+{c.points}</b>
                  </div>
                ))}
              </div>
            </section>

            {d.ask && (
              <section>
                <h4>Your last ask {d.ask.answered ? <span className="pill on">they replied</span> : <span className="pill off">no reply</span>}</h4>
                <div className="summary">{d.ask.text}</div>
                <div className="draftmeta">
                  Asked for {d.ask.kind === "referral" ? "a referral" : "guidance"} by {d.ask.via}, {longDate(d.ask.at)}.
                  {d.ask.total > 1 ? ` You asked ${d.ask.total} times in all.` : ""} Found by simple rules, so it can be wrong.
                </div>
              </section>
            )}

            <section>
              <h4>Draft a note</h4>
              <div className="seg" role="group" aria-label="Purpose">
                {Object.keys(d.purposes).map((k) => (
                  <button key={k} aria-pressed={purpose === k} onClick={() => setPurpose(k)}>{PURPOSE_LABEL[k] || k}</button>
                ))}
              </div>
              <div className="field" style={{ marginTop: 10 }}>
                <input placeholder="Optional context, like the role or what you want to ask" value={extra}
                  onChange={(e) => setExtra(e.target.value)} aria-label="Extra context" />
              </div>
              <div className="row-actions" style={{ marginTop: 10 }}>
                <button className="btn small" onClick={makeDraft} disabled={drafting}>{drafting ? "Drafting" : "Write draft"}</button>
                <span className="draftmeta" style={{ margin: 0 }}>Draft only. Nothing is sent.</span>
              </div>
              {draft && (
                <div className="draftbox" style={{ marginTop: 12 }}>
                  <textarea value={draft.draft} onChange={(e) => setDraft({ ...draft, draft: e.target.value })} aria-label="Draft" />
                  <div className="row-actions">
                    <button className="btn ghost small" onClick={() => { navigator.clipboard.writeText(draft.draft); setCopied(true); }}>
                      {copied ? "Copied" : "Copy"}
                    </button>
                    <span className="draftmeta" style={{ margin: 0 }}>Written by {draft.engine}</span>
                  </div>
                  {draft.warning && <div className="warnbox">{draft.warning}</div>}
                </div>
              )}
            </section>

            {d.thread_summary && d.messages.length > 0 && (
              <section>
                <h4>Where you left off</h4>
                <div className="summary">{d.thread_summary.summary}</div>
                <div className="draftmeta">Summary by {d.thread_summary.engine}. Message content stays on this machine.</div>
              </section>
            )}

            <section>
              <h4>Facts</h4>
              <dl className="facts">
                <dt>Connected</dt><dd>{longDate(d.connected_on) || "Unknown"}</dd>
                <dt>Messages</dt><dd>{Number(it.msg_total) ? `${it.msg_total} total, ${it.msg_out} from you, ${it.msg_in} from them` : "None"}</dd>
                {Number(it.group_threads) > 0 && <><dt>Group chats</dt><dd>{it.group_threads}</dd></>}
                {it.last_msg_at && <><dt>Last message</dt><dd>{longDate(String(it.last_msg_at))}</dd></>}
                {it.invite_direction && <><dt>Invite</dt><dd>{it.invite_direction === "INCOMING" ? "They invited you" : "You invited them"} {longDate(String(it.invite_at || ""))}</dd></>}
                {d.endorsement_skills.length > 0 && <><dt>Endorsed you for</dt><dd>{d.endorsement_skills.join(", ")}</dd></>}
                <dt>Function</dt><dd>{d.function}{d.seniority ? `, ${d.seniority}` : ""} <span className="tag">from {d.title_source}</span></dd>
                {d.shared_background && <><dt>Shared</dt><dd>{d.shared_background}</dd></>}
                {d.company_info && <>
                  <dt>Company</dt>
                  <dd>
                    {d.company_info.canonical_name}{d.company_info.parent ? `, part of ${d.company_info.parent}` : ""}. {d.company_info.industry}
                    {d.company_info.sub_industry ? `, ${d.company_info.sub_industry}` : ""}. Size {d.company_info.size_bucket}.
                    {d.company_info.is_healthcare ? " Healthcare." : ""}{d.company_info.is_ai ? " AI company." : ""}
                  </dd>
                </>}
              </dl>
              {String(it.invite_note || "") && <div className="summary" style={{ marginTop: 10 }}>Invite note: {String(it.invite_note)}</div>}
            </section>

            {d.comment_hints.length > 0 && (
              <section>
                <h4>Possible comment on their post (a guess)</h4>
                {d.comment_hints.map((h, i) => (
                  <p key={i} style={{ fontSize: 14, margin: "4px 0" }}>
                    You wrote "{h.message}" on {longDate(h.date)}. Matched by first name only
                    {h.candidates > 1 ? `, and ${h.candidates - 1} other connection(s) share it` : ""}.{" "}
                    <a href={h.link} target="_blank" rel="noreferrer">Post</a>
                  </p>
                ))}
              </section>
            )}

            {d.history.length > 1 && (
              <section>
                <h4>Role history across exports</h4>
                <dl className="facts">
                  {d.history.map((h) => <Fragment key={h.export_date}><dt>{monthYear(h.export_date)}</dt><dd>{h.position_raw} at {h.company_raw}</dd></Fragment>)}
                </dl>
              </section>
            )}

            {d.messages.length > 0 && (
              <section>
                <h4>Recent messages</h4>
                <div className="thread">
                  {d.messages.filter((m) => m.content).map((m, i) => (
                    <div key={i} className={`msg ${m.direction}`}>
                      <time>{m.direction === "OUT" ? "You" : d.first}, {longDate(m.sent_at)}</time>
                      {m.content}
                    </div>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </aside>
    </>
  );
}
