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

export interface AppConfig {
  openai_enabled: boolean;
  max_companies: number;
  max_discovered: number;
  demo: { prompt: string; researched_on: string; domains: string[] };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  return res.json();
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
  startRun: (prompt: string, icp: ICP, urls: string[], useDemo: boolean, planId?: string) =>
    request<{ run_id: string }>("/api/runs", {
      method: "POST",
      body: JSON.stringify({ prompt, icp, urls, use_demo: useDemo, plan_id: planId }),
    }),
  getRun: (id: string) => request<RunView>(`/api/runs/${id}`),
  chat: (id: string, message: string) =>
    request<{ reply: string; actions: ChatAction[]; mode: "agent" | "offline" | "local"; intent: Intent }>(`/api/runs/${id}/chat`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
  retry: (id: string, domain: string) =>
    request<{ ok: true }>(`/api/runs/${id}/companies/${domain}/retry`, { method: "POST" }),
  persona: (id: string) => request<{ persona: string; source: "ai" | "default" }>(`/api/runs/${id}/persona`),
  findContacts: (id: string, persona: string, scope: "all" | "high" | "selected", domains: string[]) =>
    request<RunView>(`/api/runs/${id}/contacts`, { method: "POST", body: JSON.stringify({ persona, scope, domains }) }),
  contactsExportUrl: (id: string, ids?: string[]) => `/api/runs/${id}/contacts.csv` + (ids ? `?ids=${ids.join(",")}` : ""),
  exportUrl: (id: string, domains?: string[]) =>
    `/api/runs/${id}/export.csv` + (domains ? `?domains=${domains.join(",")}` : ""),
};
