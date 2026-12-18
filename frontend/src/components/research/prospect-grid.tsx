"use client";

import { useMemo } from "react";
import { createColumnHelper } from "@tanstack/react-table";
import { Loader2 } from "lucide-react";
import type { Company, ContactsJob, Criterion, CriterionStatus } from "@/lib/api";
import { CompanyLogo, CriterionIcon, FitText, Meter } from "./parts";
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

/** What the marks in the table mean: shown under it. */
export function TableLegend({ required }: { required: boolean }) {
  return (
    <p className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-[12px] text-app-ink3">
      <span className="inline-flex items-center gap-1.5"><CriterionIcon status="confirmed" evidence="direct" label="Stated" /> Stated on the site</span>
      <span className="inline-flex items-center gap-1.5"><CriterionIcon status="confirmed" evidence="indirect" label="Implied" /> Implied (half points)</span>
      <span className="inline-flex items-center gap-1.5"><CriterionIcon status="unknown" label="No evidence" /> No evidence yet</span>
      {required && <span><span className="text-app-warn">*</span> Required</span>}
      <span>Score: points earned · Coverage: share of criteria with evidence</span>
    </p>
  );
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
   * researched, contacts once they are looked for, industry once one is known. All by default. */
  show?: { scores: boolean; contacts: boolean; industry: boolean };
}) {
  const { criteria, checked, onCheck, job } = props;
  const show = props.show ?? { scores: true, contacts: true, industry: true };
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
          size: 232,
          minSize: 150,
          cell: ({ row }) => {
            const c = row.original;
            return (
              <span className="flex min-w-0 items-center gap-2.5">
                <CompanyLogo company={c} />
                <span className="flex min-w-0 flex-col leading-[18px]">
                  <span className="truncate font-medium text-app-ink">{c.name ?? c.domain}</span>
                  {c.name && <span className="truncate text-[12px] leading-4 text-app-ink3">{c.domain}</span>}
                </span>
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
                return <CriterionIcon status={b?.status ?? null} evidence={b?.evidence} label={cr.label} />;
              },
              meta: { align: "center", title: `${cr.label}${cr.required ? " (required)" : ""} · weight ${cr.weight}${cr.description ? `\n${cr.description}` : ""}` },
            },
          ),
        ),
        col.accessor((c) => c.profile?.industry ?? "", {
          id: "industry",
          header: "Industry",
          size: 160,
          minSize: 80,
          cell: ({ row }) => <span className="truncate text-app-ink2">{row.original.profile?.industry ?? "–"}</span>,
        }),
      ]).filter((c) => {
        const id = c.id ?? "";
        if (["score", "coverage"].includes(id) || id.startsWith("c_")) return show.scores;
        if (id === "contacts") return show.contacts;
        if (id === "industry") return show.industry;
        return true;
      }),
    [criteria, checked, onCheck, job, show.scores, show.contacts, show.industry],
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
