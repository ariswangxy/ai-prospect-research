"use client";

import { Check, Circle, Loader2 } from "lucide-react";
import type { RunView } from "@/lib/api";
import { AgentMark, CompanyIcon } from "./marks";

const COMPANY_STATUS = {
  queued: { label: "Queued", className: "text-muted-foreground" },
  scraping: { label: "Reading pages", className: "text-link" },
  extracting: { label: "Extracting", className: "text-link" },
  done: { label: "Researched", className: "text-[#1f6b43]" },
  failed: { label: "Couldn’t access", className: "text-destructive" },
} as const;

export function ResearchProgress({ run }: { run: RunView }) {
  return (
    <main className="flex flex-1 justify-center px-6 pb-16 pt-10">
      <div className="flex w-full max-w-[760px] flex-col gap-6">
        <div className="max-w-[600px] self-end rounded-[14px] bg-secondary px-3.5 py-2.5 leading-relaxed">{run.prompt}</div>
        <div className="flex gap-3">
          <AgentMark size={24} />
          <div className="flex min-w-0 flex-1 flex-col gap-4">
            <p className="mt-0.5">
              Researching {run.companies.length} companies against {run.icp.criteria.length} criteria.
            </p>
            <ol className="flex flex-col gap-2" aria-label="Progress">
              {run.steps.map((step) => (
                <li key={step.label} className="flex items-center gap-2.5">
                  {step.state === "done" && <Check className="size-4 text-[#2e9e5b]" strokeWidth={2.5} />}
                  {step.state === "active" && <Loader2 className="size-4 text-link motion-safe:animate-spin" strokeWidth={2.5} />}
                  {step.state === "pending" && <Circle className="size-4 text-[#cfcdc6]" />}
                  <span className={step.state === "pending" ? "text-muted-foreground" : ""}>{step.label}</span>
                </li>
              ))}
            </ol>
            <ul className="grid grid-cols-1 overflow-hidden rounded-xl border border-input bg-card sm:grid-cols-2" aria-label="Companies">
              {run.companies.map((c) => {
                const s = COMPANY_STATUS[c.status];
                const busy = c.status === "scraping" || c.status === "extracting";
                return (
                  <li key={c.domain} className="flex items-center gap-2.5 border-b border-border px-3 py-2.5 sm:odd:border-r">
                    <CompanyIcon name={c.name ?? c.domain} src={c.favicon} />
                    <span className="min-w-0 flex-1 truncate text-[13px]">{c.name ?? c.domain}</span>
                    <span className={`inline-flex items-center gap-1 text-xs ${s.className}`} title={c.error ?? undefined}>
                      {busy && <Loader2 className="size-3 motion-safe:animate-spin" strokeWidth={2.5} />}
                      {c.status === "done" && c.cached ? "From cache" : s.label}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      </div>
    </main>
  );
}
