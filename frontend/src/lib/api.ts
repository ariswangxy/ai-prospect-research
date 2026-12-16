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
}

export type ChatAction =
  | { type: "filter"; domains: string[]; label: string }
  | { type: "select"; domain: string }
  | { type: "export"; url: string; count: number };

export interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  actions?: ChatAction[];
  mode?: "agent" | "offline";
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
  source: "live" | "cached_demo";
  researched_on: string | null;
  state: "running" | "done";
  steps: Step[];
  companies: Company[];
  summary: string | null;
  messages: ChatMessage[];
}

export interface AppConfig {
  openai_enabled: boolean;
  max_companies: number;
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
  generateIcp: (prompt: string, useDemo: boolean) =>
    request<{ icp: ICP; source: "cached_demo" | "generated" }>("/api/icp", {
      method: "POST",
      body: JSON.stringify({ prompt, use_demo: useDemo }),
    }),
  startRun: (prompt: string, icp: ICP, urls: string[], useDemo: boolean) =>
    request<{ run_id: string }>("/api/runs", {
      method: "POST",
      body: JSON.stringify({ prompt, icp, urls, use_demo: useDemo }),
    }),
  getRun: (id: string) => request<RunView>(`/api/runs/${id}`),
  chat: (id: string, message: string) =>
    request<{ reply: string; actions: ChatAction[]; mode: "agent" | "offline" }>(`/api/runs/${id}/chat`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),
  retry: (id: string, domain: string) =>
    request<{ ok: true }>(`/api/runs/${id}/companies/${domain}/retry`, { method: "POST" }),
  exportUrl: (id: string, domains?: string[]) =>
    `/api/runs/${id}/export.csv` + (domains ? `?domains=${domains.join(",")}` : ""),
};
