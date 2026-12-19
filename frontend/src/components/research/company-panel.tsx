"use client";

import { Fragment, useEffect, useState } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight, Loader2, RotateCcw, X } from "lucide-react";
import type { BreakdownItem, Company } from "@/lib/api";
import { cn } from "@/lib/utils";
import { CompanyLogo, CriterionIcon, FitText, failureReason, hostPath, iconBtn } from "./parts";

/** The first sentence of the overview: enough to place the company. */
function firstSentence(text: string | null | undefined) {
  if (!text) return null;
  const abbreviation = /\b(St|Mt|Ft|Inc|Co|Corp|Ltd|Mr|Ms|Dr|Jr|Sr|U\.S|vs|e\.g|i\.e)$/i;
  for (const m of text.matchAll(/[.!?](?=\s+[A-Z“"]|$)/g)) {
    if (!abbreviation.test(text.slice(0, m.index))) return text.slice(0, m.index + 1).trim();
  }
  return text.trim();
}

export function CompanyPanel(props: {
  company: Company;
  onClose: () => void;
  onRetry: () => void;
  retrying: boolean;
  retryError: string | null;
}) {
  const { company: c, onClose } = props;
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const busy = props.retrying || c.status === "queued" || c.status === "scraping" || c.status === "extracting";
  const overview = firstSentence(c.profile?.overview);
  const stated = c.breakdown.filter((b) => b.status === "confirmed" && b.evidence !== "indirect").length;
  const facts = ([
    ["Industry", c.profile?.industry],
    ["Size", c.profile?.employee_count_text],
    ["Serves", c.profile?.target_customers],
    ["Offers", c.profile?.products_and_services?.slice(0, 3).join(", ")],
  ] as [string, string | null | undefined][]).filter((f): f is [string, string] => !!f[1]);

  return (
    <aside
      aria-label={c.name ?? c.domain}
      className="flex h-full w-full flex-col bg-app-surface md:border-l md:border-app-line md:shadow-[-8px_0_24px_rgb(0_0_0/0.04)] motion-safe:animate-[app-in_120ms_ease-out]"
    >
      <div className="flex h-[52px] shrink-0 items-center gap-1 pl-1.5 pr-2 md:pl-3">
        <button type="button" onClick={onClose} className="inline-flex h-11 items-center gap-0.5 pr-2 text-[16px] text-app-accent md:hidden">
          <ChevronLeft className="size-[22px]" /> Prospects
        </button>
        <span className="flex-1" />
        <button type="button" onClick={props.onRetry} disabled={busy} aria-label="Retry research" title="Retry research" className={iconBtn}>
          {busy ? <Loader2 className="motion-safe:animate-spin" /> : <RotateCcw />}
        </button>
        <button type="button" onClick={onClose} aria-label="Close" title="Close" className={cn(iconBtn, "max-md:hidden")}>
          <X />
        </button>
      </div>
      {props.retryError && <p className="px-5 pb-2 text-[13px] text-app-bad md:px-6" role="alert">{props.retryError}</p>}

      <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-2 md:px-6 max-md:text-[15px] max-md:leading-6">
        <div className="flex items-center gap-3.5">
          <CompanyLogo company={c} size={40} />
          <div className="min-w-0">
            <h2 className="truncate text-[20px] font-semibold leading-7">{c.name ?? c.domain}</h2>
            <a href={c.url} target="_blank" rel="noopener noreferrer"
              className="inline-flex items-center gap-0.5 text-[13px] text-app-ink3 hover:text-app-accent hover:underline">
              {c.domain}
              <ArrowUpRight className="size-3" />
            </a>
          </div>
        </div>

        {c.status === "failed" ? (
          <p className="mt-6 text-app-ink2">{failureReason(c.error)}</p>
        ) : c.status !== "done" ? (
          <p className="mt-6 inline-flex items-center gap-1.5 text-app-ink3">
            <Loader2 className="size-3.5 motion-safe:animate-spin" /> Researching
          </p>
        ) : (
          <>
            <p className="mt-6 flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
              <span className={cn("text-[36px] font-semibold leading-10 tabular-nums", c.refining && "text-app-ink3")}>{c.score}</span>
              <span className="text-[15px] font-medium"><FitText company={c} /></span>
              {c.coverage != null && <span className="text-[14px] text-app-ink3">· {c.coverage}% coverage</span>}
            </p>
            {c.refining && (
              <p className="mt-2 text-[13px] leading-5 text-app-ink2">
                Preliminary. Still reading pages for{" "}
                {c.breakdown.filter((b) => b.status === "unknown").map((b) => b.label).join(", ") || "missing evidence"}.
              </p>
            )}
            {overview && <p className="mt-4 text-app-ink2">{overview}</p>}
            {facts.length > 0 && (
              <dl className="mt-5 grid grid-cols-[80px_minmax(0,1fr)] gap-x-3 gap-y-2 text-[14px] leading-[21px] max-md:text-[15px]">
                {facts.map(([k, v]) => (
                  <Fragment key={k}>
                    <dt className="text-app-ink3">{k}</dt>
                    <dd className="min-w-0 text-app-ink">{v}</dd>
                  </Fragment>
                ))}
              </dl>
            )}

            <h3 className="mt-7 text-[13px] font-normal text-app-ink3 max-md:text-[14px]">
              Why it fits · {stated} of {c.breakdown.length} stated on the site
            </h3>
            <ul className="mt-1">
              {c.breakdown.map((b) => (
                <Criterion key={b.criterion_id} item={b} open={open === b.criterion_id} onToggle={() => setOpen(open === b.criterion_id ? null : b.criterion_id)} />
              ))}
            </ul>
          </>
        )}

        {(c.pages.length > 0 || c.discovery || c.explanation) && (
          <details className="group/s mt-6">
            <summary className="inline-flex h-9 cursor-pointer list-none items-center gap-1.5 text-[13px] text-app-ink3 hover:text-app-ink max-md:text-[14px] [&::-webkit-details-marker]:hidden">
              <ChevronRight aria-hidden className="size-3.5 transition-transform duration-150 group-open/s:rotate-90" />
              Sources
              <span className="truncate">· {[c.pages.length ? `${c.pages.length} ${c.pages.length === 1 ? "page" : "pages"} read` : null, c.discovery ? "found via web search" : null].filter(Boolean).join(" · ")}</span>
            </summary>
            <div className="pl-5 text-[13px] leading-5">
              {c.explanation && <p className="mb-3 text-app-ink2">{c.explanation}</p>}
              {c.pages.length > 0 && (
                <ul className="mt-1 flex flex-col gap-1">
                  {c.pages.map((p) => (
                    <li key={p.url} className="min-w-0">
                      <a href={p.url} target="_blank" rel="noopener noreferrer" className="block truncate text-app-ink2 hover:text-app-accent hover:underline">
                        {hostPath(p.url)}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
              {c.discovery && (
                <div className="mt-3">
                  {c.discovery.why && <p className="text-app-ink2">{c.discovery.why}</p>}
                  {c.discovery.found_on && (
                    <a href={c.discovery.found_on} target="_blank" rel="noopener noreferrer" className="mt-1 block truncate text-app-ink2 hover:text-app-accent hover:underline">
                      {hostPath(c.discovery.found_on)}
                    </a>
                  )}
                  <p className="mt-1 text-app-ink3">Website confirmed by loading it and finding the name on the page.</p>
                </div>
              )}
            </div>
          </details>
        )}
      </div>
    </aside>
  );
}

function Criterion({ item: b, open, onToggle }: { item: BreakdownItem; open: boolean; onToggle: () => void }) {
  return (
    <li className="border-b border-app-line2 last:border-b-0">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-2.5 py-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30"
      >
        <span className="flex w-3.5 justify-center">
          <CriterionIcon status={b.status} label={b.label} />
        </span>
        <span className="min-w-0 flex-1 truncate">
          {b.label}
          {b.required && <span className="ml-1.5 text-[11px] text-app-ink3">required</span>}
        </span>
        <span className="text-[12px] text-app-ink3">
          {b.points}/{b.weight}
        </span>
        <ChevronRight className={cn("size-3.5 text-app-ink3 transition-transform duration-150", open && "rotate-90")} />
      </button>
      {open && (
        <div className="pb-3 pl-6">
          {b.strength === "indirect" && (
            <p className="mb-1.5 text-[12px] text-app-ink3">
              {b.unclassified ? "Not classified as stated or implied, so counted as implied" : "Implied, not stated"}:{" "}
              {b.required ? "a required criterion needs a direct statement" : "half points"}.
            </p>
          )}
          {b.status === "rejected" && (
            <p className="mb-1.5 text-[12px] text-app-ink3">The website shows it isn’t met.</p>
          )}
          {b.quote ? (
            <>
              <blockquote className="border-l-2 border-app-line pl-2.5 text-app-ink2">“{b.quote}”</blockquote>
              {b.reading && <p className="mt-1.5 text-[12px] text-app-ink3">Read as: {b.reading}</p>}
              {b.source_url && (
                <a
                  href={b.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-flex max-w-full items-center gap-0.5 text-[12px] text-app-ink3 hover:text-app-accent hover:underline"
                >
                  <span className="truncate">{hostPath(b.source_url)}</span>
                  <ArrowUpRight className="size-3 shrink-0" />
                </a>
              )}
            </>
          ) : b.set_aside ? (
            <>
              <p className="mb-1.5 text-[12px] text-app-ink3">
                No evidence. Set aside{b.set_aside.by === "agent" ? " on review" : ""}, as it doesn’t show this
                criterion{b.set_aside.reason && b.set_aside.by === "agent" ? `: ${b.set_aside.reason}` : ""}.
              </p>
              <blockquote className="border-l-2 border-app-line pl-2.5 text-app-ink3 line-through decoration-app-ink3/40">“{b.set_aside.quote}”</blockquote>
              {b.set_aside.reading && <p className="mt-1.5 text-[12px] text-app-ink3">Read as: {b.set_aside.reading}</p>}
            </>
          ) : (
            <p className="text-[12px] text-app-ink3">{b.note ?? "Not found on the pages read."}</p>
          )}
        </div>
      )}
    </li>
  );
}
