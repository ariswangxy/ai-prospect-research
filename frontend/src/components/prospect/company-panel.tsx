"use client";

import { ExternalLink, X } from "lucide-react";
import type { Company } from "@/lib/api";
import { CompanyIcon, CriterionMark, FitBadge } from "./marks";
import { employeesText } from "./results-table";

function shortUrl(url: string) {
  return url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="leading-relaxed">{children}</dd>
    </div>
  );
}

export function CompanyPanel({ company, onClose }: { company: Company; onClose: () => void }) {
  const p = company.profile;
  return (
    <aside
      aria-label={`${company.name ?? company.domain} details`}
      className="flex w-full shrink-0 flex-col overflow-y-auto border-l border-border bg-card md:w-[400px]"
    >
      <div className="sticky top-0 z-10 flex items-center gap-2.5 border-b border-border bg-card px-5 py-3.5">
        <CompanyIcon name={company.name ?? company.domain} src={company.favicon} size={28} />
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-[15px] font-semibold">{company.name ?? company.domain}</h2>
          <a href={company.url} target="_blank" rel="noreferrer" className="text-xs text-link hover:underline">
            {company.domain}
          </a>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close details"
          className="flex size-7 items-center justify-center rounded-md border border-border text-[#55534c] hover:bg-secondary"
        >
          <X className="size-3.5" />
        </button>
      </div>

      <div className="flex flex-col gap-5 px-5 py-4 text-[13px]">
        <div className="flex items-center gap-2.5">
          <span className="font-mono text-[26px] font-medium tracking-tight">{company.score ?? "—"}</span>
          {company.score != null && <span className="text-muted-foreground">/ 100</span>}
          <FitBadge fit={company.fit} />
        </div>
        <p className="leading-relaxed text-[#33322e]">{company.explanation.replace(/^Scored \d+\/100 \(\w+ fit\)\.\s*/, "")}</p>

        {p && (
          <dl className="flex flex-col gap-3">
            <Field label="Company overview">{p.overview ?? "Not stated"}</Field>
            <Field label="Products and services">
              {p.products_and_services.length ? p.products_and_services.join(" · ") : "Not stated"}
            </Field>
            <Field label="Target customers">{p.target_customers ?? "Not stated on the website"}</Field>
            <Field label="Employees">
              {employeesText(company)}
              {p.employee_evidence && (
                <span className="block text-muted-foreground">
                  “{p.employee_evidence.quote}”{" "}
                  <a href={p.employee_evidence.source_url} target="_blank" rel="noreferrer" className="text-link hover:underline">
                    {shortUrl(p.employee_evidence.source_url)}
                  </a>
                </span>
              )}
            </Field>
          </dl>
        )}

        {company.breakdown.length > 0 && (
          <section className="flex flex-col gap-3 border-t border-border pt-4">
            <h3 className="text-xs font-semibold text-[#55534c]">Qualification breakdown</h3>
            {company.breakdown.map((b) => (
              <div key={b.criterion_id} className="flex flex-col gap-1">
                <div className="flex items-center gap-2">
                  <span className="flex-1 font-medium">{b.label}</span>
                  <CriterionMark status={b.status} long />
                  <span className="w-12 text-right font-mono text-xs">
                    {b.points > 0 ? `+${b.points}` : "0"}<span className="text-muted-foreground">/{b.weight}</span>
                  </span>
                </div>
                {b.quote && b.source_url ? (
                  <blockquote className="border-l-2 border-border pl-2.5 leading-relaxed text-[#33322e]">
                    “{b.quote}”
                    <a
                      href={b.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="mt-0.5 flex items-center gap-1 text-xs text-link hover:underline"
                    >
                      {shortUrl(b.source_url)} <ExternalLink className="size-3" />
                    </a>
                  </blockquote>
                ) : (
                  <p className="pl-2.5 text-xs text-muted-foreground">{b.note ?? "No evidence found on the pages analyzed."}</p>
                )}
              </div>
            ))}
          </section>
        )}

        {company.missing.length > 0 && (
          <div className="rounded-lg border border-[#f0e3c2] bg-[#fbf6ea] px-3 py-2.5 leading-relaxed text-[#6b4a07]">
            <span className="font-medium">Missing information:</span> {company.missing.join(", ")}.
            {company.review_status === "needs_review" ? " Confirming these could change the fit." : " Worth checking before outreach."}
          </div>
        )}

        {company.error && (
          <div className="rounded-lg border border-[#f3d3cb] bg-[#fcebe7] px-3 py-2.5 text-[#a1321c]">{company.error}</div>
        )}

        {company.pages.length > 0 && (
          <section className="flex flex-col gap-1.5 border-t border-border pt-4">
            <h3 className="text-xs font-semibold text-[#55534c]">Sources analyzed</h3>
            {company.pages.map((page) => (
              <a key={page.url} href={page.url} target="_blank" rel="noreferrer" className="flex items-center gap-2 text-xs hover:underline">
                <span className="w-16 capitalize text-muted-foreground">{page.kind}</span>
                <span className="truncate text-link">{shortUrl(page.url)}</span>
              </a>
            ))}
          </section>
        )}
      </div>
    </aside>
  );
}
