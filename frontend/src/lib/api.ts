// Types and calls for the FastAPI backend (proxied through /api by next.config.ts).

export type CriterionStatus = "confirmed" | "rejected" | "unknown";
export type Fit = "High" | "Medium" | "Low" | "Needs review" | "Failed" | null;
export type ReviewStatus = "complete" | "needs_review" | "failed" | "pending";
export type CompanyStatus = "queued" | "scraping" | "extracting" | "done" | "failed";

export interface Criterion {
  id: string;
  label: string;
  description: string;
  weight: number;
}

export interface ICP {
  summary: string;
  criteria: Criterion[];
  high_threshold: number;
  medium_threshold: number;
}

export interface BreakdownItem {
  criterion_id: string;
  label: string;
  weight: number;
  status: CriterionStatus;
  points: number;
  quote: string | null;
  source_url: string | null;
  note: string | null;
}

export interface Profile {
  company_name: string | null;
  industry: string | null;
  overview: string | null;
  products_and_services: string[];
  target_customers: string | null;
  employee_count: number | null;
  employee_count_text: string | null;
  employee_evidence: { quote: string; source_url: string } | null;
}

export interface Company {
  domain: string;
  url: string;
  name: string | null;
  favicon: string | null;
  status: CompanyStatus;
  error: string | null;
  profile: Profile | null;
  pages: { kind: string; url: string }[];
  cached: boolean;
  score: number | null;
  /** Share of the ICP (by weight) the website answered either way, 0–100. */
  coverage: number | null;
  fit: Fit;
  review_status: ReviewStatus;
  breakdown: BreakdownItem[];
  missing: string[];
  explanation: string;
  /** Relevant contacts found at this company, if contacts were looked for. */
  contacts_found: number | null;
  /** How the company was found, when it came from web search. */
  discovery?: { name: string; why: string | null; found_on: string | null; city: string | null; via: string };
}

export interface SearchPlan {
  product: string;
  segment: string;
  location: string | null;
  search_query: string;
  target_roles: string[];
  count: number;
}

export interface UsagePart {
  calls?: number;
  web_searches?: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
}

export interface Costs {
  parts: Record<string, UsagePart & { pages?: number }>;
  total: UsagePart;
  seconds: number | null;
}

export interface Discovery {
  plan: SearchPlan;
  steps: { label: string; state: "pending" | "active" | "done" | "failed" | "skipped"; seconds: number | null }[];
  candidates: { name: string; website: string | null; found_on: string | null; result: string }[];
  sources: string[];
  error: string | null;
}

export type PersonaFit = "Decision-maker" | "Influencer" | "Other";
export type EmailStatus = "Verified" | "Published" | "Unverified" | "Catch-all" | "Unavailable";

export interface Contact {
  id: string;
  domain: string;
  company: string;
  name: string;
  credentials: string | null;
  title: string;
  /** Inferred from the title. */
  seniority: string;
  department: string | null;
  persona_fit: PersonaFit;
  relevance: number;
  reason: string;
  basis: "AI" | "title rules";
  bio: string | null;
  bio_source_url: string | null;
  linkedin: string | null;
  linkedin_source_url: string | null;
  source_url: string;
  evidence: { name_line: string; title_line: string; source_url: string; third_party?: boolean };
  method: string;
  email: string | null;
  email_status: EmailStatus;
  email_source_url: string | null;
  email_provider: string | null;
  email_attempts: { provider: string; outcome: string; cost_usd: number }[];
  email_cost_usd: number;
  researched_on: string;
}

export type ContactCompanyStatus = "queued" | "discovering" | "ranking" | "enriching" | "done" | "no_people" | "failed";

export interface ContactsJob {
  persona: string;
  targets: string[];
  state: "running" | "done";
  per_company: number;
  companies: Record<string, { name: string; status: ContactCompanyStatus; error: string | null; people_found: number; team_pages: string[] }>;
  usage: { pages_fetched: number; ai_calls: number; cost_usd: number; email_lookups: number; email_cost_usd: number };
  steps: Step[];
  summary: string | null;
}

export type ChatAction =
  | { type: "filter"; domains: string[]; label: string }
  | { type: "people_filter"; ids: string[]; label: string }
  | { type: "contacts_started" }
  | { type: "find_contacts"; persona: string; domains: string[]; per_company: number | null; search_web: boolean }
  | { type: "select"; domain: string }
  | { type: "export"; url: string; count: number }
  | { type: "new_research"; prompt: string };

export type Intent =
  | "greeting" | "invalid" | "product_exploration" | "research_clarification" | "company_discovery"
  | "company_qualification" | "contact_discovery" | "follow_up" | "filter" | "export";

export interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  actions?: ChatAction[];
  mode?: "agent" | "offline" | "local";
  /** Client only: why this message got no answer. */
  failed?: string;
  /** Client only: a casual exchange answered in the browser, never sent to the server. */
  local?: boolean;
}

export interface Step {
  label: string;
  state: "done" | "active" | "pending";
}

export interface RunView {
  id: string;
  prompt: string;
  icp: ICP;
  source: "live" | "cached_demo" | "discovered";
  researched_on: string | null;
  state: "running" | "done";
  steps: Step[];
  companies: Company[];
  summary: string | null;
  messages: ChatMessage[];
  contacts: Contact[];
  contacts_job: ContactsJob | null;
  discovery: Discovery | null;
  costs: Costs;
}

export type Allowance = { limit: number; used: number };

export interface AppConfig {
  /** This visitor can run live research. The sample always works. */
  live: boolean;
  /** Why live research is unavailable, when it is. */
  live_blocked: string | null;
  /** Live research exists here but needs an access code. */
  access_required: boolean;
  /** This visitor's free daily allowance; null when unlimited (access code holders). */
  limits: { search: Allowance; message: Allowance } | null;
  openai_enabled: boolean;
  max_companies: number;
  max_discovered: number;
  demo: { prompt: string; researched_on: string; domains: string[] };
}

const ACCESS_KEY = "prospect-research-access";

/** The live research access code, kept in this browser only. */
export const accessCode = {
  get: () => (typeof window === "undefined" ? null : window.localStorage.getItem(ACCESS_KEY)),
  set: (code: string) => window.localStorage.setItem(ACCESS_KEY, code.trim()),
  clear: () => window.localStorage.removeItem(ACCESS_KEY),
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const code = accessCode.get();
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(code ? { "X-Access-Code": code } : {}), ...init?.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  return res.json();
}

/**
 * Research runs inside the request that starts it: the server streams one run view per
 * line (NDJSON) until the work is done. `first` resolves with the first view (it carries
 * the run id); `done` with the last. Each view also goes to onView as it arrives.
 */
export interface RunStream {
  first: Promise<RunView>;
  done: Promise<RunView>;
}

function streamRun(path: string, body: unknown, onView: (view: RunView) => void): RunStream {
  let gotFirst: (v: RunView) => void = () => {};
  let failFirst: (e: Error) => void = () => {};
  const first = new Promise<RunView>((resolve, reject) => {
    gotFirst = resolve;
    failFirst = reject;
  });
  const done = (async () => {
    const code = accessCode.get();
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(code ? { "X-Access-Code": code } : {}) },
      body: JSON.stringify(body),
    });
    if (!res.ok || !res.body) {
      const data = await res.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let last: RunView | null = null;
    const take = (line: string) => {
      if (!line.trim()) return;
      last = JSON.parse(line) as RunView;
      onView(last);
      gotFirst(last);
    };
    for (;;) {
      const { value, done: finished } = await reader.read();
      if (finished) break;
      buffer += decoder.decode(value, { stream: true });
      let newline;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        take(buffer.slice(0, newline));
        buffer = buffer.slice(newline + 1);
      }
    }
    take(buffer);
    if (!last) throw new Error("The research service sent no response. Try again.");
    return last;
  })();
  done.catch((e: Error) => failFirst(e));
  return { first, done };
}

export const api = {
  config: () => request<AppConfig>("/api/config"),
  generateIcp: (prompt: string, useDemo: boolean, discover = false, history: ChatMessage[] = [], sessionId?: string | null) =>
    request<{
      intent: Intent;
      action?: "none";
      clarify?: string;
      icp?: ICP;
      source?: "cached_demo" | "generated";
      plan?: SearchPlan;
      plan_id?: string;
      prompt?: string;
      session_id?: string;
    }>("/api/icp", {
      method: "POST",
      body: JSON.stringify({
        prompt, use_demo: useDemo, discover, session_id: sessionId,
        history: history.map(({ role, text }) => ({ role, text })),
      }),
    }),
  startRun: (prompt: string, icp: ICP, urls: string[], useDemo: boolean, planId: string | undefined,
    onView: (view: RunView) => void) =>
    streamRun("/api/runs", { prompt, icp, urls, use_demo: useDemo, plan_id: planId }, onView),
  getRun: (id: string) => request<RunView>(`/api/runs/${id}`),
  /** A greeting or unclear message. reply is null without live access: show the built-in reply. */
  smalltalk: (message: string, afterResearch: boolean) =>
    request<{ reply: string | null; mode: "agent" | "local" }>("/api/smalltalk", {
      method: "POST",
      body: JSON.stringify({ message, after_research: afterResearch }),
    }),
  chat: (id: string, message: string) =>
    request<{ reply: string; actions: ChatAction[]; mode: "agent" | "offline" | "local"; intent: Intent }>(`/api/runs/${id}/chat`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
  retry: (id: string, domain: string, onView: (view: RunView) => void) =>
    streamRun(`/api/runs/${id}/companies/${domain}/retry`, {}, onView),
  persona: (id: string) => request<{ persona: string; source: "ai" | "default" }>(`/api/runs/${id}/persona`),
  findContacts: (id: string, persona: string, scope: "all" | "high" | "selected", domains: string[],
    onView: (view: RunView) => void, options: { perCompany?: number | null; searchWeb?: boolean } = {}) =>
    streamRun(`/api/runs/${id}/contacts`,
      { persona, scope, domains, per_company: options.perCompany ?? null, search_web: options.searchWeb ?? false }, onView),
  contactsExportUrl: (id: string, ids?: string[]) => `/api/runs/${id}/contacts.csv` + (ids ? `?ids=${ids.join(",")}` : ""),
  exportUrl: (id: string, domains?: string[]) =>
    `/api/runs/${id}/export.csv` + (domains ? `?domains=${domains.join(",")}` : ""),
};
