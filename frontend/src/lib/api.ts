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
  /** A gate: kept as is when the user edits the criteria. Absent in older research. */
  required?: boolean;
  basis?: "need" | "fit" | null;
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
  /** Required criteria gate the fit: rejected means Low, not confirmed directly means Needs review. Absent in older research. */
  required?: boolean;
  /** Customer need (has the problem) or product fit (can buy and use it). */
  basis?: "need" | "fit" | null;
  /** For confirmed: direct (stated) or indirect (implied: half points, none if required). */
  strength?: "direct" | "indirect" | null;
  unclassified?: boolean;
  /** Why it earned its points, in words. */
  reason?: string;
  /** The kind of evidence: direct, indirect, contradicts (the site shows it isn't met) or missing. */
  evidence?: "direct" | "indirect" | "contradicts" | "missing";
  /** What the quoted passage says, in the extractor's words. */
  reading?: string | null;
  /** The line around the quote on its page. */
  context?: string | null;
  /** A passage found but judged not to show the criterion (by the extractor, or the agent on review): never scored. */
  set_aside?: { quote: string; source_url: string | null; reading?: string | null; reason?: string; by?: string } | null;
  /** What kind of statement the quote is (D-027): its own operations, what it sells, its customers… */
  attribution?: string | null;
  /** Why attribution counted the quote as implied only, if it did. */
  attribution_note?: string | null;
  /** Company facts the answer came from (Company.intelligence ids). */
  observation_ids?: string[] | null;
  from_facts?: boolean;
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
  /** A preliminary score: shown while a follow-up still reads more pages for missing evidence. */
  refining?: boolean;
  score: number | null;
  /** Share of the ICP (by weight) the website answered either way, 0–100. Not the score. */
  coverage: number | null;
  /** The score if every criterion still missing evidence were confirmed. */
  ceiling?: number | null;
  fit: Fit;
  review_status: ReviewStatus;
  breakdown: BreakdownItem[];
  missing: string[];
  explanation: string;
  /** Relevant contacts found at this company, if contacts were looked for. */
  contacts_found: number | null;
  /** How the company was found, when it came from web search. */
  discovery?: { name: string; why: string | null; found_on: string | null; city: string | null; via: string };
  /** "Why this company": assembled from verified quotes, and what is still open. */
  why?: WhyThisCompany | null;
  /** Company facts the assessment cites, by category, each with its source and dates. */
  intelligence?: IntelligenceBlock[];
  /** Criteria still open, what was checked for each and what could still answer it. */
  missing_info?: MissingInfo;
  deeper_at?: number | null;
  /** When the website was last read for this assessment (its quotes' last check). */
  read_at?: number | null;
  deeper_error?: string | null;
}

export interface WhyThisCompany {
  points: { text: string; quote: string | null; source_url: string | null }[];
  open: string | null;
  assembled: boolean;
}

export interface IntelligenceItem {
  id: string;
  text: string;
  quote: string | null;
  source_url: string | null;
  source: string;
  source_kind: "first_party" | "provider" | "third_party";
  verification: string;
  supporting_only: boolean;
  observed_at: number | null;
  last_checked_at: number | null;
  stale: boolean;
  refresh_days: number;
}

export interface IntelligenceBlock {
  category: string;
  label: string;
  items: IntelligenceItem[];
  more: number;
}

export interface MissingInfo {
  criteria: { criterion_id: string; label: string; required: boolean; state: "missing" | "needs_direct";
    tried: string[]; available: string[]; researched_deeper: boolean }[];
  coverage: { category: string; state: string }[];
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
export type EmailStatus = "Invalid" | "Verified" | "Published" | "Unverified" | "Catch-all" | "Unavailable";

export interface Contact {
  hunter_checked?: boolean;
  hunter_result?: string;
  /** Owners only: findable, but Hunter has no answer yet: the monthly limit, or not looked up. */
  hunter_skipped?: "limit" | "unchecked";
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
  /** When this search started (server clock); identifies it. */
  started_at?: number;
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
  /** Research agent: the next-step question the app asked after this reply. */
  ask?: string | null;
  /** Research agent: what the turn did (its summary is shown from the table, also after a reload). */
  kind?: "research" | "contacts" | null;
  /** Research agent: "app" when the app wrote the reply from the results (no AI). */
  by?: "app";
  actions?: ChatAction[];
  mode?: "agent" | "offline" | "local";
  /** Research agent: what it did during this turn, in order (real tool events). */
  steps?: string[];
  /** Research agent: what this turn cost and how it was counted. */
  usage?: TurnUsage;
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
  source: "live" | "cached_demo" | "discovered" | "agent";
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

/* ------------------------------------------------------------------ research agent */

export interface TurnUsage extends UsagePart {
  seconds: number;
  /** "search" when the turn ran research (one search covers it), "message" otherwise. */
  charged: "search" | "message" | null;
  /** Latency milestones, in seconds from when the server received the message. */
  milestones?: Record<string, number>;
  /** Set when the written reply failed and the one shown was built from the stored results. */
  recovered?: Record<string, unknown>;
}

export interface Seller {
  company: string;
  website: string | null;
  summary: string;
  facts: { text: string; source_url: string; verified: boolean }[];
}

/** Whom the agent looks for: one customer segment, and the seller's offering it would buy. */
export interface Target {
  segment: string;
  offering?: string | null;
  need?: string | null;
  location: string | null;
  exclude: string | null;
  why: string;
}

/** A quick reply under the latest response: clicking it sends `message` with the chip's `id`. */
export interface Chip {
  id: string;
  label: string;
  message: string;
  /** Uses one search (finding companies or contacts, researching again). */
  paid: boolean;
  /** Browser only: an owner action run here (Hunter), never sent to the server. */
  local?: "hunter";
}

/** The next step the app offers: one question (its action is what "yes" means) and up to 3 chips. */
export interface NextStep {
  question: string | null;
  pending: string | null;
  chips: Chip[];
}

/** What a chat action asks the browser to show, from the same handlers as the toolbar. */
export type UiAction =
  | { type: "filter"; fit: string[] | null }
  | { type: "view"; view: "companies" | "people" }
  | { type: "export"; target: "companies"; domains: string[] | null }
  | { type: "export"; target: "contacts"; kind: "email" | "verified" | "all" }
  | { type: "segment" }
  | { type: "edit_criteria" }
  | { type: "hunter" };

/** The conversation as the server keeps it (POST /api/chat, GET /api/sessions/{id}). */
export interface AgentState {
  id: string;
  messages: { role: "user" | "assistant"; text: string; ask?: string | null; kind?: ChatMessage["kind"]; by?: "app" }[];
  next?: NextStep;
  seller: Seller | null;
  /** The segment in use; its criteria are icp and its results table run_id. */
  target: Target | null;
  icp: ICP | null;
  run_id: string | null;
  runs: string[];
  assumptions: string[];
  /** Job titles the agent recommends contacting at the target (chosen with the target). */
  buyer_roles?: string[];
  /** Every customer segment the agent proposed, each with its own results table (null until searched). */
  segments?: (Target & { run_id: string | null })[];
  /** Index of the segment in use. */
  segment?: number;
  usage: UsagePart;
}

export interface AgentHandlers {
  session: (id: string) => void;
  progress: (text: string) => void;
  run: (view: RunView | null) => void;
  state: (state: AgentState) => void;
  ui?: (action: UiAction) => void;
}

export interface AgentReply {
  text: string;
  casual: boolean;
  usage: TurnUsage;
  kind: ChatMessage["kind"];
}

/**
 * Why a turn didn't finish. notSent: the server refused it before doing anything (no
 * allowance left, live research unavailable): nothing was charged. Otherwise the turn
 * started, and whatever it saved (the table so far) is kept on the server.
 */
export class AgentError extends Error {
  constructor(message: string, readonly notSent = false, readonly cutOff = false, readonly status = 0) {
    super(message);
  }
}

/** No event for this long (the server pings every 10 s during slow steps): give up. */
export const AGENT_SILENCE_MS = 45_000;

/** selected: companies ticked in the table, so "find their CTOs" means those. action: a chip's id. */
async function agentChat(message: string, sessionId: string | null, on: AgentHandlers,
  { selected = [], silenceMs = AGENT_SILENCE_MS, action }: { selected?: string[]; silenceMs?: number; action?: string } = {}): Promise<AgentReply> {
  const code = accessCode.get();
  const abort = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let silent = false;
  const wait = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      silent = true;
      abort.abort();
    }, silenceMs);
  };
  wait();
  let res: Response;
  try {
    res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(code ? { "X-Access-Code": code } : {}) },
      body: JSON.stringify({ message, session_id: sessionId, selected, ...(action ? { action } : {}) }),
      signal: abort.signal,
    });
  } catch {
    clearTimeout(timer);
    // Silent: the server may be working on it, so recover what it saved. Otherwise it never arrived.
    if (silent) throw new AgentError("The research service stopped responding.", false, true);
    throw new AgentError("Couldn’t reach the research service. Check your connection and try again.", true);
  }
  if (!res.ok || !res.body) {
    clearTimeout(timer);
    const data = await res.json().catch(() => ({}));
    throw new AgentError(typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`, true, false, res.status);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let reply: { text: string; casual: boolean; kind: ChatMessage["kind"] } | null = null;
  let usage: TurnUsage | null = null;
  let failure: AgentError | null = null;
  const take = (line: string) => {
    if (!line.trim()) return;
    const e = JSON.parse(line);
    if (e.type === "session") on.session(e.session_id);
    else if (e.type === "progress") on.progress(e.text);
    else if (e.type === "run") on.run(e.view as RunView | null);
    else if (e.type === "ui") on.ui?.(e.action as UiAction);
    else if (e.type === "state") on.state(e as AgentState);
    else if (e.type === "message") reply = { text: e.text, casual: !!e.casual, kind: e.kind ?? null };
    else if (e.type === "error") failure = new AgentError(e.detail, false, false, e.status ?? 0);
    else if (e.type === "done") usage = { ...e.usage, seconds: e.seconds, charged: e.charged, milestones: e.milestones, recovered: e.recovered };
  };
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      wait();
      buffer += decoder.decode(value, { stream: true });
      let newline;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        take(buffer.slice(0, newline));
        buffer = buffer.slice(newline + 1);
      }
    }
    take(buffer);
  } catch {
    throw new AgentError(silent ? "The research service stopped responding." : "The connection dropped.", false, true);
  } finally {
    clearTimeout(timer);
  }
  if (failure) throw failure;
  if (!reply || !usage) throw new AgentError("The reply was cut off.", false, true);
  return { ...(reply as { text: string; casual: boolean; kind: ChatMessage["kind"] }), usage };
}

export interface AppConfig {
  hunter_enabled?: boolean;
  /** Owners only: look up missing work emails with Hunter after each contact search. */
  hunter_auto?: boolean;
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

/** Events of the automatic Hunter pass after a contact search (POST /api/runs/{id}/hunter/auto). */
export type HunterAutoDone = {
  type: "done"; already?: boolean; disabled?: boolean; found?: number; verified?: number; catch_all?: number;
  not_found?: number; failed?: number; stopped?: "limit" | "provider" | "time" | null; unchecked?: number;
  left_this_month?: number;
};
export type HunterAutoEvent =
  | { type: "start"; total: number; ids: string[] }
  | { type: "result"; contact: Contact }
  | { type: "skipped"; id: string; detail: string; reason?: "limit" }
  | { type: "error"; id: string; status: number; detail: string }
  | HunterAutoDone;

export const api = {
  /** A Hunter pass, streamed: "auto" after a contact search, or "retry" for skipped contacts. */
  async autoEmails(run: string, onEvent: (event: HunterAutoEvent) => void, kind: "auto" | "retry" = "auto") {
    const code = accessCode.get();
    const res = await fetch(`/api/runs/${encodeURIComponent(run)}/hunter/${kind}`, {
      method: "POST", headers: code ? { "X-Access-Code": code } : {}, cache: "no-store",
    });
    if (!res.ok || !res.body) {
      const body = await res.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let end;
      while ((end = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, end).trim();
        buffer = buffer.slice(end + 1);
        if (line) onEvent(JSON.parse(line) as HunterAutoEvent);
      }
      if (done) break;
    }
    if (buffer.trim()) onEvent(JSON.parse(buffer) as HunterAutoEvent);
  },
  savedEmails: (run: string) => request<Contact[]>(`/api/runs/${encodeURIComponent(run)}/hunter`, { cache: "no-store" }),
  enrichEmail: (run: string, id: string) =>
    request<Contact>(`/api/runs/${encodeURIComponent(run)}/hunter/${encodeURIComponent(id)}`, { method: "POST" }),
  async downloadPrivateContacts(run: string, ids: string[]) {
    const url = `/api/runs/${encodeURIComponent(run)}/hunter.csv?ids=${encodeURIComponent(ids.join(","))}`;
    const code = accessCode.get();
    if (!code) throw new Error("Owner access required.");
    const response = await fetch(url, {
      headers: { "X-Access-Code": code }, cache: "no-store", redirect: "error",
    });
    if (!response.ok) throw new Error("Could not export contacts.");
    const file = URL.createObjectURL(await response.blob());
    const a = document.createElement("a");
    a.href = file;
    a.download = "contacts.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(file), 10000);
  },
  config: () => request<AppConfig>("/api/config"),
  /** One message to the research agent; events arrive through `on` as they happen. */
  agentChat,
  getSession: (id: string) => request<AgentState & { run: RunView | null }>(`/api/sessions/${id}`),
  /** Show another customer segment: its criteria and results table. Free. */
  switchSegment: (id: string, index: number) =>
    request<AgentState & { run: RunView | null }>(`/api/sessions/${id}/segment`, { method: "POST", body: JSON.stringify({ index }) }),
  /** Edited criteria: new weights rescore for free; changed criteria research again (one search). */
  applyCriteria: (sessionId: string, icp: ICP, onView: (view: RunView) => void) =>
    streamRun(`/api/sessions/${sessionId}/criteria`, { icp }, onView),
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
  /** Research deeper on a company's open criteria (all of them, or those given). */
  deeper: (id: string, domain: string, criteria: string[] | null, onView: (view: RunView) => void) =>
    streamRun(`/api/runs/${id}/companies/${domain}/deeper`, { criteria }, onView),
  persona: (id: string) => request<{ persona: string; source: "ai" | "default" }>(`/api/runs/${id}/persona`),
  findContacts: (id: string, persona: string, scope: "all" | "high" | "selected", domains: string[],
    onView: (view: RunView) => void, options: { perCompany?: number | null; searchWeb?: boolean; sessionId?: string | null } = {}) =>
    streamRun(`/api/runs/${id}/contacts`,
      { persona, scope, domains, per_company: options.perCompany ?? null, search_web: options.searchWeb ?? false,
        session_id: options.sessionId ?? null }, onView),
  contactsExportUrl: (id: string, ids?: string[]) => `/api/runs/${id}/contacts.csv` + (ids ? `?ids=${ids.join(",")}` : ""),
  exportUrl: (id: string, domains?: string[]) =>
    `/api/runs/${id}/export.csv` + (domains ? `?domains=${domains.join(",")}` : ""),
};
