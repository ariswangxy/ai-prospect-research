"use client";

import { ArrowUpRight, Check, Loader2, Search, Users } from "lucide-react";
import type { AgentState, Company, RunView, TurnUsage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Badge, Button, Disclosure, FIT_DOT } from "./parts";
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

/** One stage, worded from what is known: done stages in the past tense, the current one in the present. */
function stageText(id: string, done: boolean, run: RunView | null, state: AgentState | null) {
  const total = run?.companies.length ?? 0;
  const scored = run?.companies.filter((c) => c.status === "done" || c.status === "failed").length ?? 0;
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
    case "score":
      return done
        ? { label: `Evaluated ${plural(scored, "company", "companies")}`, meta: null }
        : { label: "Evaluating prospects", meta: total ? `${scored} of ${total} scored` : null, progress: total ? scored / total : null };
    default:
      return done ? { label: "Looked for contacts", meta: null } : { label: "Finding contacts", meta: null };
  }
}

/** The turn in flight: finished stages checked off, the current one with what it is doing now,
 * and every step it took behind a disclosure. */
export function LiveProgress({ lines, run, state }: { lines: string[]; run: RunView | null; state: AgentState | null }) {
  const stages = reached(lines);
  const last = lines.at(-1);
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
          // What it is doing now: the latest step.
          const detail = last && last !== t.label ? last : null;
          return <Current key={s.id} label={t.label} meta={t.meta} detail={detail} progress={"progress" in t ? t.progress : null} />;
        })}
      </ol>
      <StepList lines={lines} active className="mt-3" />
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

/** Every step a turn took, as the server reported it: behind a disclosure. */
export function StepList({ lines, active = false, className }: { lines: string[]; active?: boolean; className?: string }) {
  return (
    <Disclosure className={className} title="Research steps" meta={active ? `${lines.length} so far` : plural(lines.length, "step")}>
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

/** The collapsed line for a finished research turn: what it did, in a few words. */
function doneLine(lines: string[], run: RunView, state: AgentState | null, usage?: TurnUsage) {
  const ids = new Set(reached(lines).map((s) => s.id));
  const segments = state?.segments?.length ?? 0;
  const parts = [
    ids.has("seller") && state?.seller ? `Researched ${state.seller.company}` : null,
    ids.has("segments") && segments > 1 ? plural(segments, "segment") : null,
    plural(run.companies.length, "company", "companies"),
  ].filter(Boolean);
  return `${parts.join(", ")}${usage ? ` · ${Math.round(usage.seconds)}s` : ""}`;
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
  return sentence(c.discovery?.why) ?? sentence(c.profile?.overview) ?? null;
}

/**
 * A finished research turn, summarised from the results table: no model call. Only High and
 * Medium fits are recommended; companies still missing evidence are counted, never recommended.
 */
export function ResearchSummary({ run, state, lines, usage, reply, note, onFindContacts, onFindMore }: {
  run: RunView; state: AgentState | null; lines: string[]; usage?: TurnUsage; reply: string; note?: string | null;
  onFindContacts: () => void; onFindMore: () => void;
}) {
  const done = run.companies.filter((c) => c.status === "done");
  const settled = done.filter((c) => !c.refining);
  const preliminary = done.length - settled.length;
  const count = (f: string) => settled.filter((c) => c.fit === f).length;
  const top = settled
    .filter((c) => FIT_RANK[c.fit ?? ""])
    .sort((a, b) => FIT_RANK[b.fit!] - FIT_RANK[a.fit!] || (b.score ?? 0) - (a.score ?? 0))
    .slice(0, 3);
  const review = count("Needs review");
  const segment = state?.target?.segment;
  const seller = state?.seller?.company;
  const roles = state?.buyer_roles ?? [];
  const n = done.length;

  return (
    <div className="mt-4">
      <Disclosure
        className="border-t-0"
        title={<span className="inline-flex items-center gap-1.5 font-normal text-app-ink2"><Check className="size-3.5 text-app-ok" strokeWidth={2.5} />{doneLine(lines, run, state, usage)}</span>}
      >
        <StepListInline lines={lines} />
      </Disclosure>

      <h2 className="mt-2 text-[15px] font-semibold text-app-ink">Research complete</h2>
      <p className="mt-1 text-app-ink2">
        {n === 0
          ? "No companies could be researched this time."
          : <>I found {plural(n, "potential customer")}{seller ? ` for ${seller}` : ""}{segment ? <> among <span className="text-app-ink">{segment}</span></> : ""}.</>}
      </p>
      {n > 0 && (
        <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-app-ink2">
          {FIT_ORDER.filter((f) => count(f)).map((f) => (
            <span key={f} className="inline-flex items-center gap-1.5">
              <span aria-hidden className={cn("size-1.5 rounded-full", FIT_DOT[f])} />
              {count(f)} {f === "Needs review" ? "need review" : `${f} fit`}
            </span>
          ))}
          {preliminary > 0 && <span className="text-app-ink3">{preliminary} still being checked</span>}
        </p>
      )}

      {top.length > 0 && (
        <section className="mt-4">
          <h3 className="text-[12px] font-medium text-app-ink3">Top recommendations</h3>
          <ol className="mt-1.5 flex flex-col">
            {top.map((c) => (
              <li key={c.domain} className="border-b border-app-line2 py-2 last:border-b-0">
                <div className="flex min-w-0 items-center gap-2">
                  <span className="truncate font-medium text-app-ink">{c.name ?? c.domain}</span>
                  <Badge tone={c.fit!}>{c.fit}</Badge>
                  <span className="flex-1" />
                  <span className="shrink-0 text-[12px] tabular-nums text-app-ink3">Score {c.score}</span>
                </div>
                {reasonFor(c) && <p className="mt-0.5 text-[13px] leading-5 text-app-ink2">{reasonFor(c)}</p>}
                <a href={c.url} target="_blank" rel="noopener noreferrer" className="mt-0.5 inline-flex items-center gap-0.5 text-[12px] text-app-ink3 hover:text-app-accent hover:underline">
                  {c.domain}<ArrowUpRight className="size-3" />
                </a>
              </li>
            ))}
          </ol>
        </section>
      )}
      {n > 0 && top.length === 0 && (
        <p className="mt-3 text-[13px] text-app-ink2">None is a confirmed High or Medium fit yet, so there is nothing to recommend.</p>
      )}

      {roles.length > 0 && (
        <section className="mt-3">
          <h3 className="text-[12px] font-medium text-app-ink3">Who to contact</h3>
          <p className="mt-0.5 text-[13px] text-app-ink">{roles.join(" · ")}</p>
        </section>
      )}

      {n > 0 && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="primary" onClick={onFindContacts}><Users /> Find contacts</Button>
          <Button onClick={onFindMore} title="Fills in the request: sending it uses 1 search"><Search /> Find more companies</Button>
        </div>
      )}
      {review > 0 && (
        <p className="mt-3 text-[12px] leading-[18px] text-app-ink3">
          The {review === 1 ? "one that needs" : `${review} that need`} review {review === 1 ? "is" : "are"} missing evidence for a required criterion or most of the others. Open any company for its quotes and sources.
        </p>
      )}
      {note && <p className="mt-2 text-[12px] leading-[18px] text-app-ink3">{note}</p>}

      <div className="mt-3">
        {/* A reply built from the stored results says why the written one is missing: shown open. */}
        {reply && <FullReply text={reply} open={!!usage?.recovered} />}
        {usage && <UsageRow usage={usage} />}
      </div>
    </div>
  );
}

function StepListInline({ lines }: { lines: string[] }) {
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
