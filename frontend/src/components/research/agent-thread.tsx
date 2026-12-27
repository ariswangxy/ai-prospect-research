"use client";

import { ArrowRight, Check, Loader2, Users } from "lucide-react";
import type { ReactNode } from "react";
import type { AgentState, Company, Contact, RunView, TurnUsage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button, CompanyLogo, Disclosure, FIT_DOT, FIT_TEXT } from "./parts";
import { hasEmail } from "./people";
import { RichText } from "./rich-text";

/* ------------------------------------------------------------- live progress */

// The stages a turn can go through, and the progress lines (from the server's tools) that start
// each. A turn shows only the stages it reached: a follow-up may start at finding companies.
const STAGES: { id: string; starts: RegExp }[] = [
  { id: "seller", starts: /^(Refreshing the seller profile|Using the saved profile|Profiled |Confirmed )/ },
  { id: "segments", starts: /^(Chose \d+ customer segments|Switching to )/ },
  { id: "find", starts: /^(Looking for |Searching the web for |Searched the web for |Checking \d+ candidate)/ },
  { id: "score", starts: /^(Researching \d+ compan|Researched |Following up on missing evidence)/ },
  { id: "contacts", starts: /^Finding .+ at \d+ compan/ },
];

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const host = (url: string | null | undefined) => (url ? url.replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/$/, "") : null);

/** Which stages these lines reached, in order. */
function reached(lines: string[]) {
  return STAGES.map((st, i) => ({ ...st, i, at: lines.findIndex((l) => st.starts.test(l)) })).filter((s) => s.at >= 0);
}

/**
 * How far scoring has got. Only final scores count as scored: a preliminary score (still reading
 * pages) and a site that couldn't be read are counted apart. Finished once every company is
 * settled, while the turn may still be writing its reply.
 */
export function scoreProgress(run: RunView | null) {
  const companies = run?.companies ?? [];
  const scored = companies.filter((c) => c.status === "done" && !c.refining).length;
  const preliminary = companies.filter((c) => c.status === "done" && c.refining).length;
  const failed = companies.filter((c) => c.status === "failed").length;
  const total = companies.length;
  return { total, scored, preliminary, failed, finished: total > 0 && scored + failed === total };
}

/** One stage, worded from what is known: done stages in the past tense, the current one in the present. */
function stageText(id: string, done: boolean, run: RunView | null, state: AgentState | null) {
  const total = run?.companies.length ?? 0;
  const score = scoreProgress(run);
  const seller = state?.seller;
  const segments = state?.segments?.length ?? 0;
  switch (id) {
    case "seller":
      return done
        ? { label: seller ? `Researched ${seller.company}` : "Researched your business", meta: host(seller?.website) }
        : { label: "Researching your business", meta: null };
    case "segments":
      return done
        ? { label: segments > 1 ? `Identified ${plural(segments, "customer segment")}` : "Identified your customers", meta: null }
        : { label: "Identifying your customers", meta: null };
    case "find":
      return done
        ? { label: `Discovered ${plural(total, "company", "companies")}`, meta: state?.target?.segment ?? null }
        : { label: "Finding companies", meta: total ? `${total} found so far` : null };
    case "score": {
      if (done) return { label: `Evaluated ${plural(score.scored, "company", "companies")}`, meta: null };
      // Every company settled: what's left is the final reply, so no count to watch.
      if (score.finished) return { label: "Finalizing results...", meta: null, final: true };
      const meta = total ? [
        `${score.scored} of ${total} scored`,
        score.preliminary ? `${score.preliminary} preliminary` : null,
        score.failed ? `${score.failed} couldn’t be read` : null,
      ].filter(Boolean).join(" · ") : null;
      return { label: "Evaluating prospects", meta, progress: total ? (score.scored + score.failed) / total : null };
    }
    default:
      return done ? { label: "Looked for contacts", meta: null } : { label: "Finding contacts", meta: null };
  }
}

/** The turn in flight: finished stages checked off, the current one with what it is doing now,
 * and every step it took behind a disclosure. */
export function LiveProgress({ lines, run, state }: { lines: string[]; run: RunView | null; state: AgentState | null }) {
  const stages = reached(lines);
  const last = lines.at(-1);
  // Scoring done, the reply still being written: no step is running, so none shows a spinner.
  const finalizing = stages.at(-1)?.id === "score" && scoreProgress(run).finished;
  if (!lines.length) {
    return (
      <p className="mt-4 inline-flex items-center gap-2 text-app-ink3" role="status">
        <Loader2 className="size-3.5 motion-safe:animate-spin" /> Thinking
      </p>
    );
  }
  return (
    <div className="mt-4" role="status" aria-live="polite">
      <ol className="flex flex-col gap-2.5">
        {stages.length === 0 && <Current label={last!} />}
        {stages.map((s, k) => {
          const done = k < stages.length - 1;
          // A contact search says whom and where in its own first line: that is the stage.
          const t = s.id === "contacts" && !done ? { label: lines[s.at], meta: null } : stageText(s.id, done, run, state);
          if (done) {
            return (
              <li key={s.id} className="flex items-start gap-2.5">
                <Check aria-label="Done" className="mt-[3px] size-3.5 shrink-0 text-app-ok" strokeWidth={2.5} />
                <span className="min-w-0 text-app-ink2">
                  {t.label}
                  {t.meta && <span className="text-app-ink3"> · {t.meta}</span>}
                </span>
              </li>
            );
          }
          // What it is doing now: the latest step (none once only the reply is left: it would be stale).
          const detail = last && last !== t.label && !("final" in t) ? last : null;
          return <Current key={s.id} label={t.label} meta={t.meta} detail={detail} progress={"progress" in t ? t.progress : null} />;
        })}
      </ol>
      <StepList lines={lines} active={!finalizing} className="mt-3" />
    </div>
  );
}

function Current({ label, meta, detail, progress }: { label: string; meta?: string | null; detail?: string | null; progress?: number | null }) {
  return (
    <li className="flex items-start gap-2.5">
      <Loader2 aria-label="In progress" className="mt-[3px] size-3.5 shrink-0 text-app-accent motion-safe:animate-spin" />
      <span className="min-w-0 flex-1">
        <span className="font-medium text-app-ink">{label}</span>
        {meta && <span className="text-app-ink3"> · {meta}</span>}
        {progress != null && (
          <span aria-hidden className="mt-1.5 block h-[3px] w-full max-w-[220px] overflow-hidden rounded-full bg-app-line2">
            <span className="block h-full rounded-full bg-app-accent transition-[width] duration-300" style={{ width: `${Math.round(progress * 100)}%` }} />
          </span>
        )}
        {detail && <span className="mt-1 block break-words text-[12px] text-app-ink3">{detail}</span>}
      </span>
    </li>
  );
}

/** Every step a turn took, as the server reported it, and what it cost: behind one disclosure. */
export function StepList({ lines, active = false, usage, extra, className }: {
  lines: string[]; active?: boolean; usage?: TurnUsage; extra?: string; className?: string;
}) {
  return (
    <Disclosure className={className} title={lines.length ? "Research steps" : "Details"}
      meta={active ? `${lines.length} so far` : lines.length ? plural(lines.length, "step") : null}>
      {extra && <RichText text={extra} className="mb-2 text-app-ink" />}
      {usage && <p className="mb-1.5 text-[12px] tabular-nums text-app-ink3">{receipt(usage)}</p>}
      <ul className="flex flex-col gap-1 text-[12px] text-app-ink3">
        {lines.map((line, i) => (
          <li key={i} className="flex items-start gap-1.5">
            {active && i === lines.length - 1
              ? <Loader2 className="mt-[2px] size-3 shrink-0 motion-safe:animate-spin" />
              : <Check className="mt-[2px] size-3 shrink-0" />}
            <span className="min-w-0 break-words">{line}</span>
          </li>
        ))}
      </ul>
    </Disclosure>
  );
}

/** What one turn cost and how it was counted, in one line. */
export function receipt(usage: TurnUsage) {
  return [
    usage.calls ? `${usage.calls} AI ${usage.calls === 1 ? "call" : "calls"}` : null,
    usage.web_searches ? `${usage.web_searches} web ${usage.web_searches === 1 ? "search" : "searches"}` : null,
    `$${(usage.cost_usd ?? 0).toFixed(4)}`,
    `${Math.round(usage.seconds)}s`,
    usage.charged === "search" ? "counted as 1 search" : usage.charged === "message" ? "counted as 1 message" : null,
  ].filter(Boolean).join(" · ");
}

/** A turn that ran research: lines that find, research or score companies. */
export function isResearchTurn(lines: string[] | undefined) {
  return !!lines?.some((l) => STAGES[2].starts.test(l) || STAGES[3].starts.test(l));
}

/* ------------------------------------------------------------- summary */

const FIT_ORDER = ["High", "Medium", "Needs review", "Low"] as const;
const FIT_RANK: Record<string, number> = { High: 2, Medium: 1 };

/** The first sentence, cut to a readable length. */
function sentence(text: string | null | undefined, max = 160) {
  if (!text) return null;
  const first = text.trim().split(/(?<=[.!?])\s+/)[0];
  return first.length > max ? `${first.slice(0, max - 1).trimEnd()}…` : first;
}

/** Why a company is recommended, in one sentence: how it was found, else what it does. */
function reasonFor(c: Company) {
  return sentence(c.discovery?.why, 90) ?? sentence(c.profile?.overview, 90) ?? null;
}

/**
 * A finished research turn, summarised from the results table: no model call. Only High and
 * Medium fits are recommended; companies still missing evidence are counted, never recommended.
 * Everything else (steps, criteria, the agent's own reply, usage) sits under Research details.
 */
export function ResearchSummary({ run, seconds, tag, lead, hasQuestion, onOpen, onFindContacts, onViewAll }: {
  run: RunView; seconds?: number | null; tag?: string | null;
  /** The agent's own short take on the results (who was targeted, what stands out), shown first. */
  lead?: string | null;
  hasQuestion?: boolean;
  onOpen: (domain: string) => void; onFindContacts: () => void; onViewAll: () => void;
}) {
  const done = run.companies.filter((c) => c.status === "done");
  const settled = done.filter((c) => !c.refining);
  const preliminary = done.length - settled.length;
  const count = (f: string) => settled.filter((c) => c.fit === f).length;
  const top = settled
    .filter((c) => FIT_RANK[c.fit ?? ""])
    .sort((a, b) => FIT_RANK[b.fit!] - FIT_RANK[a.fit!] || (b.score ?? 0) - (a.score ?? 0))
    .slice(0, 3);
  const n = done.length;

  return (
    <div className="mt-8">
      <p className="flex items-center gap-2 font-medium text-app-ink">
        {n > 0 && <Check className="size-4 shrink-0 text-app-ok" strokeWidth={2.5} aria-hidden />}
        {n === 0 ? "No companies could be researched this time."
          : top.length ? `Found ${plural(n, "prospect")}` : `Reviewed ${plural(n, "company", "companies")}`}
        {seconds != null && <span className="font-normal text-app-ink3">· {Math.round(seconds)}s</span>}
        {tag && <span className="font-normal text-app-ink3">· {tag}</span>}
      </p>
      {n > 0 && (
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3.5 gap-y-1 pl-6 text-[13px] text-app-ink2 max-md:text-[14px]">
          {FIT_ORDER.filter((f) => count(f)).map((f) => (
            <span key={f} className="inline-flex items-center gap-1.5">
              <span aria-hidden className={cn("size-1.5 rounded-full", FIT_DOT[f])} />
              {count(f)} {f === "Needs review" ? "to review" : f.toLowerCase()}
            </span>
          ))}
          {preliminary > 0 && <span className="text-app-ink3">{preliminary} still being checked</span>}
        </p>
      )}
      {lead && <RichText text={lead} className="mt-4 text-app-ink" />}

      {top.length > 0 && (
        <>
          <p className="mb-0.5 mt-7 text-[13px] text-app-ink3 max-md:text-[14px]">Top matches</p>
          <ol>
            {top.map((c) => (
              <li key={c.domain}>
                <button
                  type="button"
                  onClick={() => onOpen(c.domain)}
                  className="flex min-h-14 w-full items-center gap-3 border-b border-app-line2 py-2 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 max-md:min-h-16"
                >
                  <CompanyLogo company={c} size={28} />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-app-ink">{c.name ?? c.domain}</span>
                    <span className="flex min-w-0 items-center gap-1.5 text-[13px] leading-[18px] text-app-ink3">
                      <span className={cn("shrink-0", FIT_TEXT[c.fit!])}>{c.fit}</span>
                      {reasonFor(c) && <span className="truncate">· {reasonFor(c)}</span>}
                    </span>
                  </span>
                  <span className="shrink-0 font-semibold tabular-nums text-app-ink">{c.score}</span>
                </button>
              </li>
            ))}
          </ol>
        </>
      )}
      {n > 0 && top.length === 0 && !lead && !hasQuestion && (
        <p className="mt-4 text-app-ink2">No confirmed High or Medium fit yet.</p>
      )}

      {n > 0 && (
        <div className="mt-4 flex items-center gap-4 md:hidden">
          {top.length > 0 && <Button variant="primary" className="h-10 rounded-full px-4 text-[15px]" onClick={onFindContacts}><Users /> Find contacts</Button>}
          <button type="button" onClick={onViewAll} className="inline-flex h-11 items-center gap-1.5 text-[15px] font-medium text-app-accent">
            View all {n} <ArrowRight className="size-4" />
          </button>
        </div>
      )}
    </div>
  );
}

/** Why a short list of companies needs review: shown under Research details. */
export function reviewNote(run: RunView) {
  const review = run.companies.filter((c) => c.status === "done" && !c.refining && c.fit === "Needs review").length;
  if (!review) return null;
  return `The ${review === 1 ? "one that needs" : `${review} that need`} review ${review === 1 ? "is" : "are"} missing evidence for a required criterion or most of the others. Open any company for its quotes and sources.`;
}

export function StepListInline({ lines }: { lines: string[] }) {
  return (
    <ul className="flex flex-col gap-1 text-[12px] text-app-ink3">
      {lines.map((line, i) => (
        <li key={i} className="flex items-start gap-1.5">
          <Check className="mt-[2px] size-3 shrink-0" />
          <span className="min-w-0 break-words">{line}</span>
        </li>
      ))}
    </ul>
  );
}


/** The agent's own words for the turn: kept, behind a disclosure, under the summary. */
export function FullReply({ text, open }: { text: string; open?: boolean }) {
  return (
    <Disclosure title="Full reply" open={open || undefined}>
      <RichText text={text} className="text-app-ink" />
    </Disclosure>
  );
}

export function UsageRow({ usage }: { usage: TurnUsage }) {
  return (
    <Disclosure title="Usage" meta={receipt(usage)}>
      <p className="text-[12px] leading-5 text-app-ink3">Cost is estimated from token counts and list prices.</p>
    </Disclosure>
  );
}


/* ------------------------------------------------------------- contacts */

const companyName = (run: RunView, domain: string) =>
  run.companies.find((c) => c.domain === domain)?.name ?? run.contacts_job?.companies[domain]?.name ?? domain;

const names = (list: string[]) =>
  list.length <= 2 ? list.join(" and ") : `${list.slice(0, 2).join(", ")} and ${plural(list.length - 2, "other")}`;

/**
 * A finished contact search in one place, built from the People table: who was found where, how
 * many have a work email, and (for the owner, as the automatic Hunter pass runs) how many Hunter
 * found. It updates in place while the pass runs, so there is one summary, not a note per step.
 * contacts: the table's rows (the owner's include Hunter's answers, never sent to the server).
 */
export function ContactsSummary({ run, contacts, lookingUp, note, children }: {
  run: RunView; contacts: Contact[]; lookingUp?: { checked: number; total: number } | null;
  /** Why the owner's automatic lookups left someone out (a failure, the monthly limit). */
  note?: string | null; children?: ReactNode;
}) {
  const job = run.contacts_job;
  const withEmail = contacts.filter(hasEmail);
  const byHunter = withEmail.filter((c) => c.email_provider === "Hunter").length;
  const missing = contacts.length - withEmail.length;
  const companies = new Set(contacts.map((c) => c.domain)).size;
  const none = Object.entries(job?.companies ?? {})
    .filter(([d, c]) => c.status !== "failed" && !contacts.some((x) => x.domain === d))
    .map(([d]) => companyName(run, d));
  const failed = Object.entries(job?.companies ?? {}).filter(([, c]) => c.status === "failed").map(([d]) => companyName(run, d));
  const facts = [
    contacts.length ? `${withEmail.length} with a work email` : null,
    byHunter ? `${byHunter} found by Hunter` : null,
    contacts.length && missing && !lookingUp ? `${missing} without` : null,
  ].filter(Boolean);
  return (
    <div className="mt-6">
      <p className="flex items-center gap-2 font-medium text-app-ink">
        {contacts.length > 0 && <Check className="size-4 shrink-0 text-app-ok" strokeWidth={2.5} aria-hidden />}
        {contacts.length
          ? <>Found {plural(contacts.length, "contact")} at {plural(companies, "company", "companies")}</>
          : "No one matching was found"}
      </p>
      {facts.length > 0 && <p className="mt-1.5 pl-6 text-[13px] text-app-ink2 max-md:text-[14px]">{facts.join(" · ")}</p>}
      {lookingUp && (
        <p className="mt-1.5 inline-flex items-center gap-2 pl-6 text-[13px] text-app-ink3" role="status">
          <Loader2 className="size-3 motion-safe:animate-spin" />
          Looking up missing work emails{lookingUp.total ? ` · ${Math.min(lookingUp.checked + 1, lookingUp.total)} of ${lookingUp.total}` : ""}
        </p>
      )}
      {note && <p className="mt-1.5 pl-6 text-[13px] text-app-ink3">{note}</p>}
      {(none.length > 0 || failed.length > 0) && (
        <p className="mt-3 text-app-ink2">
          {none.length > 0 && <>{names(none)} {none.length === 1 ? "doesn’t" : "don’t"} list anyone matching publicly. </>}
          {failed.length > 0 && <>{names(failed)} couldn’t be read.</>}
        </p>
      )}
      {children}
    </div>
  );
}
