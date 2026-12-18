"use client";

import { useEffect, useState } from "react";
import { ArrowUpRight, ChevronRight, Loader2, RotateCcw, X } from "lucide-react";
import type { BreakdownItem, Company } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button, CompanyLogo, CriterionIcon, FitText, failureReason, hostPath } from "./parts";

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

  return (
    <aside
      aria-label={c.name ?? c.domain}
      className="flex h-full w-full flex-col border-l border-app-line bg-app-surface motion-safe:animate-[app-in_120ms_ease-out]"
    >
      <div className="flex items-start gap-2.5 border-b border-app-line px-4 py-3">
        <span className="mt-0.5">
          <CompanyLogo company={c} size={18} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-[14px] font-medium leading-5">{c.name ?? c.domain}</h2>
          <a
            href={c.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-0.5 text-[12px] text-app-ink3 hover:text-app-accent hover:underline"
          >
            {c.domain}
            <ArrowUpRight className="size-3" />
          </a>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="-mr-1 rounded p-1 text-app-ink3 hover:bg-app-line2 hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30"
        >
          <X className="size-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        {c.status === "failed" ? (
          <p className="text-app-ink2">{failureReason(c.error)}</p>
        ) : c.status !== "done" ? (
          <p className="inline-flex items-center gap-1.5 text-app-ink3">
            <Loader2 className="size-3.5 motion-safe:animate-spin" /> Researching
          </p>
        ) : (
          <>
            {overview && <p className="text-app-ink2">{overview}</p>}

            <dl className={cn("grid grid-cols-3 gap-3", overview && "mt-4")}>
              <Metric label="Score" value={<>{c.score}<span className="text-app-ink3">/100</span></>} />
              <Metric label="Coverage" value={`${c.coverage}%`} />
              <Metric label="Fit" value={<FitText company={c} />} />
            </dl>
            {c.refining && (
              <p className="mt-2 text-[12px] leading-[18px] text-app-ink2">
                Preliminary score. Still reading more pages for{" "}
                {c.breakdown.filter((b) => b.status === "unknown").map((b) => b.label).join(", ") || "missing evidence"}.
              </p>
            )}
            {c.explanation && <p className="mt-2 text-[12px] leading-[18px] text-app-ink3">{c.explanation}</p>}

            <h3 className="mt-6 text-[12px] text-app-ink3">Qualification</h3>
            <ul className="mt-1">
              {c.breakdown.map((b) => (
                <Criterion key={b.criterion_id} item={b} open={open === b.criterion_id} onToggle={() => setOpen(open === b.criterion_id ? null : b.criterion_id)} />
              ))}
            </ul>

            {c.pages.length > 0 && (
              <>
                <h3 className="mt-6 text-[12px] text-app-ink3">Pages read</h3>
                <ul className="mt-1.5 flex flex-col gap-1">
                  {c.pages.map((p) => (
                    <li key={p.url} className="min-w-0">
                      <a href={p.url} target="_blank" rel="noopener noreferrer" className="block truncate text-[12px] text-app-ink2 hover:text-app-accent hover:underline">
                        {hostPath(p.url)}
                      </a>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        )}

        {c.discovery && (
          <>
            <h3 className="mt-6 text-[12px] text-app-ink3">Found via web search</h3>
            {c.discovery.why && <p className="mt-1 text-[12px] text-app-ink2">{c.discovery.why}</p>}
            {c.discovery.found_on && (
              <a href={c.discovery.found_on} target="_blank" rel="noopener noreferrer" className="mt-1 block truncate text-[12px] text-app-ink2 hover:text-app-accent hover:underline">
                {hostPath(c.discovery.found_on)}
              </a>
            )}
            <p className="mt-1 text-[12px] text-app-ink3">Website confirmed by loading it and finding the name on the page.</p>
          </>
        )}
      </div>

      <div className="flex items-center gap-3 border-t border-app-line px-4 py-2.5">
        <Button onClick={props.onRetry} disabled={busy}>
          {busy ? <Loader2 className="motion-safe:animate-spin" /> : <RotateCcw />}
          Retry research
        </Button>
        {props.retryError && <span className="min-w-0 text-[12px] text-app-ink3">{props.retryError}</span>}
      </div>
    </aside>
  );
}

function Metric({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-[12px] text-app-ink3">{label}</dt>
      <dd className="mt-0.5 text-[14px] leading-5">{value}</dd>
    </div>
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
