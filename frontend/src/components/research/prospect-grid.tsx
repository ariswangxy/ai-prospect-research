"use client";

import { useMemo, useRef } from "react";
import { createColumnHelper } from "@tanstack/react-table";
import { Check, Loader2 } from "lucide-react";
import type { Company, ContactsJob, Criterion, CriterionStatus } from "@/lib/api";
import { cn } from "@/lib/utils";
import { CompanyLogo, CriterionIcon, FitText, FitWord, Meter } from "./parts";
import { DataTable, features } from "./data-table";

const col = createColumnHelper<typeof features, Company>();
const STATUS_RANK: Record<CriterionStatus, number> = { confirmed: 2, unknown: 1, rejected: 0 };
const FIT_RANK: Record<string, number> = { High: 4, "Needs review": 3, Medium: 2, Low: 1 };
const BUSY = ["queued", "discovering", "ranking", "enriching"];

/** Still being read: no score to show yet. */
const busy = (c: Company) => c.status === "queued" || c.status === "scraping" || c.status === "extracting";

function Skeleton({ w }: { w: number }) {
  return <span aria-hidden className="block h-2 rounded-full bg-app-line2 motion-safe:animate-pulse" style={{ width: w }} />;
}

export function ProspectTable(props: {
  companies: Company[];
  criteria: Criterion[];
  selected: string | null;
  onSelect: (domain: string) => void;
  checked: Set<string>;
  onCheck: (domain: string, on: boolean) => void;
  job: ContactsJob | null;
  /** Columns shown only when they have something in them: scores and criteria once a company is
   * researched, contacts once they are looked for. All by default. */
  show?: { scores: boolean; contacts: boolean };
}) {
  const { criteria, checked, onCheck, job } = props;
  const show = props.show ?? { scores: true, contacts: true };
  const columns = useMemo(
    () =>
      col.columns([
        col.display({
          id: "check",
          header: () => <span className="sr-only">Select</span>,
          size: 36,
          enableResizing: false,
          cell: ({ row }) => (
            <input
              type="checkbox"
              aria-label={`Select ${row.original.name ?? row.original.domain}`}
              checked={checked.has(row.original.domain)}
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => onCheck(row.original.domain, e.target.checked)}
              className="size-3.5 accent-app-accent"
            />
          ),
          meta: { noSort: true, pin: true },
        }),
        col.accessor((c) => c.name ?? c.domain, {
          id: "company",
          header: "Company",
          size: 248,
          minSize: 150,
          cell: ({ row }) => {
            const c = row.original;
            return (
              <span className="flex min-w-0 items-center gap-2.5">
                <CompanyLogo company={c} size={24} />
                <span className="truncate text-app-ink" title={c.domain}>{c.name ?? c.domain}</span>
              </span>
            );
          },
          meta: { sticky: true },
        }),
        col.accessor((c) => c.score ?? -1, {
          id: "score",
          header: "Score",
          size: 72,
          minSize: 56,
          cell: ({ row }) =>
            busy(row.original) ? <Skeleton w={20} />
            : <span className={row.original.refining ? "text-app-ink3" : "font-semibold tabular-nums text-app-ink"}>{row.original.score ?? "–"}</span>,
          meta: { align: "right", title: "Score: fit points earned out of 100" },
        }),
        col.accessor((c) => c.coverage ?? -1, {
          id: "coverage",
          header: "Coverage",
          size: 112,
          minSize: 88,
          cell: ({ row }) => (busy(row.original) ? <Skeleton w={64} /> : <Meter value={row.original.coverage} faint={row.original.refining} />),
          meta: { title: "Coverage: share of the criteria with evidence either way, by weight" },
        }),
        col.accessor((c) => FIT_RANK[c.fit ?? ""] ?? 0, {
          id: "fit",
          header: "Fit",
          size: 120,
          minSize: 72,
          cell: ({ row }) => <FitText company={row.original} />,
        }),
        col.accessor((c) => c.contacts_found ?? -1, {
          id: "contacts",
          header: "Contacts",
          size: 88,
          minSize: 64,
          cell: ({ row }) => {
            const status = job?.companies[row.original.domain]?.status;
            if (job?.state === "running" && status && BUSY.includes(status))
              return <Loader2 aria-label="Finding contacts" className="size-3 text-app-ink3 motion-safe:animate-spin" />;
            if (row.original.contacts_found) return <span className="text-app-ink">{row.original.contacts_found}</span>;
            return <span className="text-app-ink3">{status && status !== "queued" ? "0" : "–"}</span>;
          },
          meta: { align: "right", title: "Relevant contacts found" },
        }),
        ...criteria.map((cr) =>
          col.accessor(
            (c) => {
              const s = c.breakdown.find((b) => b.criterion_id === cr.id)?.status;
              return s ? STATUS_RANK[s] : -1;
            },
            {
              id: `c_${cr.id}`,
              header: cr.required ? () => <><span className="mr-0.5 text-app-warn" aria-label="required">*</span>{cr.label}</> : cr.label,
              size: 124,
              minSize: 56,
              cell: ({ row }) => {
                if (busy(row.original)) return <Skeleton w={14} />;
                const b = row.original.breakdown.find((x) => x.criterion_id === cr.id);
                const word = !b?.status ? "Not researched" : b.status === "confirmed" ? (b.evidence === "indirect" ? "Implied (half points)" : "Stated on the site") : b.status === "rejected" ? "Not met" : "No evidence yet";
                return <span title={word} className="inline-flex"><CriterionIcon status={b?.status ?? null} evidence={b?.evidence} label={cr.label} /></span>;
              },
              meta: { align: "center", title: `${cr.label}${cr.required ? " (required)" : ""} · weight ${cr.weight}${cr.description ? `\n${cr.description}` : ""}` },
            },
          ),
        ),
      ]).filter((c) => {
        const id = c.id ?? "";
        if (["score", "coverage"].includes(id) || id.startsWith("c_")) return show.scores;
        if (id === "contacts") return show.contacts;
        return true;
      }),
    [criteria, checked, onCheck, job, show.scores, show.contacts],
  );

  return (
    <DataTable
      data={props.companies}
      columns={columns}
      rowId={(c) => c.domain}
      rowLabel={(c) => c.name ?? c.domain}
      selected={props.selected}
      onSelect={props.onSelect}
      initialSort={[{ id: "score", desc: true }]}
    />
  );
}

export const SORTS = { score: "Score", fit: "Fit", name: "Name" } as const;
export type SortKey = keyof typeof SORTS;

/** Companies in the order the phone list shows them (the table sorts itself). */
export function sortCompanies(list: Company[], key: SortKey) {
  const name = (c: Company) => (c.name ?? c.domain).toLowerCase();
  return [...list].sort((a, b) =>
    key === "name" ? name(a).localeCompare(name(b))
    : key === "fit" ? (FIT_RANK[b.fit ?? ""] ?? 0) - (FIT_RANK[a.fit ?? ""] ?? 0) || (b.score ?? -1) - (a.score ?? -1)
    : (b.score ?? -1) - (a.score ?? -1));
}

/**
 * The prospects on a phone: one row each with the logo, name, fit and score. Tap opens the
 * company; a long press selects it (for Find contacts), and while any are selected a tap selects.
 */
export function ProspectList(props: {
  companies: Company[];
  criteria: number;
  selected: string | null;
  onSelect: (domain: string) => void;
  checked: Set<string>;
  onCheck: (domain: string, on: boolean) => void;
  job: ContactsJob | null;
}) {
  const { checked, onCheck } = props;
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pressed = useRef(false);
  const cancel = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  };
  return (
    <ul>
      {props.companies.map((c) => {
        const on = checked.has(c.domain);
        const met = c.breakdown.filter((b) => b.status === "confirmed").length;
        const finding = props.job?.state === "running" && BUSY.includes(props.job.companies[c.domain]?.status ?? "");
        return (
          <li key={c.domain}>
            <button
              type="button"
              aria-pressed={checked.size > 0 ? on : undefined}
              aria-label={`${c.name ?? c.domain}${c.score != null ? `, score ${c.score}` : ""}${c.fit ? `, ${c.fit} fit` : ""}`}
              onPointerDown={() => {
                pressed.current = false;
                timer.current = setTimeout(() => {
                  pressed.current = true;
                  onCheck(c.domain, !on);
                }, 450);
              }}
              onPointerUp={cancel}
              onPointerLeave={cancel}
              onPointerCancel={cancel}
              onContextMenu={(e) => e.preventDefault()}
              onClick={() => {
                if (pressed.current) return;
                if (checked.size > 0) onCheck(c.domain, !on);
                else props.onSelect(c.domain);
              }}
              className={cn(
                "flex w-full select-none items-center gap-3.5 pl-5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-app-accent/30 active:bg-app-raised [-webkit-touch-callout:none]",
                (props.selected === c.domain || on) && "bg-app-accent-soft",
              )}
            >
              <span className="relative shrink-0">
                <CompanyLogo company={c} size={32} />
                {on && (
                  <span className="absolute inset-0 flex items-center justify-center rounded-[3px] bg-app-accent text-white">
                    <Check className="size-4" strokeWidth={3} aria-hidden />
                  </span>
                )}
              </span>
              <span className="flex min-h-16 min-w-0 flex-1 items-center gap-3 border-b border-app-line2 pr-5">
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-[16px] leading-6 text-app-ink">{c.name ?? c.domain}</span>
                  <span className="flex min-w-0 items-center gap-1.5 text-[13px] leading-[18px] text-app-ink3">
                    {busy(c) || c.refining ? <FitText company={c} /> : c.fit ? <FitWord fit={c.fit} /> : null}
                    {c.status === "done" && <span className="truncate">· {met} of {props.criteria} criteria</span>}
                    {finding ? <Loader2 aria-label="Finding contacts" className="size-3 shrink-0 motion-safe:animate-spin" />
                      : !!c.contacts_found && <span className="shrink-0">· {c.contacts_found} {c.contacts_found === 1 ? "contact" : "contacts"}</span>}
                  </span>
                </span>
                <span className={cn("shrink-0 text-[17px] tabular-nums", c.refining ? "text-app-ink3" : "font-semibold text-app-ink")}>
                  {busy(c) ? <Skeleton w={20} /> : c.score ?? "–"}
                </span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
