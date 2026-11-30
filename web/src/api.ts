export type WarmthComponent = { key: string; label: string; points: number; detail: string };

export type Person = {
  id: number;
  url: string;
  name: string;
  title: string;
  company: string;
  company_canonical: string | null;
  industry: string | null;
  sub_industry: string | null;
  function: string;
  seniority: string | null;
  is_recruiter: boolean;
  is_hiring_manager_likely: boolean;
  is_colleague: boolean;
  is_healthcare: boolean;
  is_ai: boolean;
  connected_on: string | null;
  warmth: number;
  warmth_components: WarmthComponent[];
  relevance: number;
  relevance_reasons: string[];
  score: number;
  line: string;
  as_of: string;
  msg_total: number;
  last_msg_at: string | null;
};

export type Chip = { key: string; label: string; value: string };
export type Plan = Record<string, unknown>;

export type SearchResponse = {
  query: string;
  plan: Plan;
  planner: string;
  notes: string[];
  chips: Chip[];
  total: number;
  results: Person[];
  warnings: string[];
  as_of: string;
};

export type Message = { direction: "IN" | "OUT"; sent_at: string | null; content: string };

export type PersonDetail = {
  id: number;
  url: string;
  name: string;
  first: string;
  email: string | null;
  title: string;
  company: string;
  connected_on: string | null;
  function: string;
  seniority: string | null;
  title_source: string;
  is_recruiter: boolean;
  is_hiring_manager_likely: boolean;
  is_colleague: boolean;
  shared_background: string | null;
  company_info: {
    canonical_name: string; parent: string | null; industry: string; sub_industry: string;
    is_healthcare: boolean; is_ai: boolean; is_big_tech: boolean; size_bucket: string; source: string;
  } | null;
  warmth: number;
  warmth_components: WarmthComponent[];
  line: string;
  interactions: Record<string, string | number | null>;
  endorsement_skills: string[];
  history: { export_date: string; company_raw: string; position_raw: string }[];
  comment_hints: { date: string; link: string; message: string; candidates: number }[];
  as_of: string;
  messages: Message[];
  ask: { kind: string; at: string | null; answered: boolean; text: string; via: string; total: number } | null;
  thread_summary?: { summary: string; engine: string };
  suggested_purpose: string;
  purposes: Record<string, string>;
};

export type Draft = { draft: string; engine: string; purpose: string; warning: string | null };

export type JobInfo = {
  company: string | null; title: string | null; team: string | null;
  function: string | null; seniority: string | null; location: string | null;
};

export type JobResponse = {
  job: JobInfo;
  notes: string[];
  company_labels: string[];
  tiers: { warm: Person[]; cold: Person[]; bridges: Person[] };
  counts?: { warm: number; cold: number; bridges: number; at_company: number };
};

export type Status = {
  ready: boolean; message?: string; export_date: string; ingested_at: string; people: number; companies: number;
  two_way: number; exports: { export_date: string; connections: number }[]; claude_key: boolean; ollama: boolean;
  planner: string; allow_claude_for_drafts: boolean; missing_company_fields?: boolean;
};

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail || detail;
    } catch {
      /* not json */
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json() as Promise<T>;
}

export const api = {
  status: () => req<Status>("/api/status"),
  search: (body: { query: string; plan?: Plan; remove?: string }) =>
    req<SearchResponse>("/api/search", { method: "POST", body: JSON.stringify(body) }),
  person: (id: number, summarize = false) => req<PersonDetail>(`/api/person/${id}?summarize=${summarize}`),
  draft: (body: { person_id: number; purpose?: string; job?: JobInfo | null; extra?: string }) =>
    req<Draft>("/api/draft", { method: "POST", body: JSON.stringify(body) }),
  job: (body: { text?: string; company?: string; title?: string; include_colleagues?: boolean }) =>
    req<JobResponse>("/api/job", { method: "POST", body: JSON.stringify(body) }),
  savedJobs: () => req<SavedJob[]>("/api/saved-jobs"),
  companies: () => req<CompanyRow[]>("/api/companies/browse"),
  companyPeople: (name: string) => req<CompanyPeople>(`/api/companies/people?name=${encodeURIComponent(name)}`),
  changes: () => req<Changes>("/api/changes"),
  stats: () => req<Stats>("/api/stats"),
  insights: () => req<Insights>("/api/insights"),
  settings: () => req<Settings>("/api/settings"),
  saveSettings: (s: Partial<Settings>) => req<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(s) }),
};

export type SavedJob = {
  company: string;
  company_labels: string[];
  counts: { warm?: number; cold?: number; bridges?: number; at_company?: number };
  top: Person[];
  jobs: { title: string; source: string; date: string | null; url: string }[];
};

export type Changes = {
  current: string | null;
  previous: string | null;
  changes: {
    id: number; full_name: string; url: string; new_company: string; new_position: string;
    old_company: string; old_position: string; kind: string; warmth: number;
  }[];
};

export type KV = { k: string; n: number; label?: string; talked?: number };
export type Stats = {
  as_of: string; by_function: KV[]; by_seniority: KV[]; by_industry: KV[]; by_year: KV[]; top_companies: KV[];
  warmth_buckets: KV[]; awaiting_reply: number;
  asks: { total: number; answered: number; referral: number; referral_unanswered: number };
  flags: { healthcare: number; ai: number; big_tech: number; recruiters: number; colleagues: number };
};

export type Settings = {
  me: Record<string, unknown>;
  warmth: Record<string, number>;
  ranking: { relevance_weight: number; warmth_weight: number; result_limit: number };
  models: { claude: string; ollama: string };
  privacy: { allow_claude_for_drafts: boolean };
  planner: { use_llm_when_available: boolean };
};

export function monthYear(s: string | null | undefined): string {
  if (!s) return "";
  const d = new Date(s.length === 10 ? s + "T00:00:00" : s);
  return isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-US", { month: "short", year: "numeric" });
}

export function longDate(s: string | null | undefined): string {
  if (!s) return "";
  const d = new Date(s.length === 10 ? s + "T00:00:00" : s);
  return isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

/** Thermal scale for warmth 0..100: steel blue to amber to ember red. */
export function warmthColor(w: number): string {
  const stops: [number, [number, number, number]][] = [
    [0, [122, 146, 184]],
    [20, [92, 124, 178]],
    [45, [196, 154, 70]],
    [70, [227, 140, 45]],
    [100, [214, 74, 52]],
  ];
  const v = Math.max(0, Math.min(100, w));
  for (let i = 1; i < stops.length; i++) {
    const [a, ca] = stops[i - 1];
    const [b, cb] = stops[i];
    if (v <= b) {
      const t = (v - a) / (b - a);
      const c = ca.map((x, j) => Math.round(x + (cb[j] - x) * t));
      return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
    }
  }
  return "rgb(214, 74, 52)";
}

export function warmthWord(w: number): string {
  if (w >= 60) return "warm";
  if (w >= 35) return "familiar";
  if (w >= 15) return "light contact";
  return "cold";
}

export type CompanyRow = {
  name: string; parent: string | null; industry: string | null; industry_label: string; sub_industry: string | null;
  is_healthcare: boolean; is_ai: boolean; is_big_tech: boolean; size_bucket: string | null;
  people: number; talked: number; recruiters: number; leaders: number;
};
export type CompanyPeople = { company: string; people: Person[]; related: { name: string }[]; as_of: string };

export type InsightGroup = { label: string; n: number; replied: number; rate: number };
export type Insight = { id: string; title: string; takeaway: string; strong: boolean; note: string; groups: InsightGroup[] };
export type Insights = {
  summary: { asked: number; replied: number; rate: number; median_days: number | null; within3_share: number | null; text: string } | null;
  insights: Insight[]; playbook: string[]; caveat: string;
};
