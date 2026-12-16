"use client";

import { useMemo, useState } from "react";
import {
  columnResizingFeature, columnSizingFeature, createColumnHelper, createSortedRowModel, metaHelper, rowSortingFeature,
  tableFeatures, useTable, type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp } from "lucide-react";
import type { Company, Criterion, CriterionStatus } from "@/lib/api";
import { cn } from "@/lib/utils";
import { CompanyLogo, CriterionIcon, FitText } from "./parts";

type ColumnMeta = { align?: "right" | "center"; sticky?: boolean; title?: string };

const features = tableFeatures({
  rowSortingFeature,
  columnSizingFeature,
  columnResizingFeature,
  sortedRowModel: createSortedRowModel(),
  columnMeta: metaHelper<ColumnMeta>(),
});
const col = createColumnHelper<typeof features, Company>();

const STATUS_RANK: Record<CriterionStatus, number> = { confirmed: 2, unknown: 1, rejected: 0 };
const FIT_RANK: Record<string, number> = { High: 4, "Needs review": 3, Medium: 2, Low: 1 };

interface Props {
  companies: Company[];
  criteria: Criterion[];
  selected: string | null;
  onSelect: (domain: string) => void;
}

export function ProspectTable({ companies, criteria, selected, onSelect }: Props) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "score", desc: true }]);

  const columns = useMemo(
    () =>
      col.columns([
        col.accessor((c) => c.name ?? c.domain, {
          id: "company",
          header: "Company",
          size: 280,
          minSize: 140,
          cell: ({ row }) => {
            const c = row.original;
            return (
              <span className="flex min-w-0 items-center gap-2">
                <CompanyLogo company={c} />
                <span className="max-w-full shrink-0 truncate text-app-ink">{c.name ?? c.domain}</span>
                {c.name && <span className="min-w-0 truncate text-app-ink3">{c.domain}</span>}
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
          cell: ({ row }) => <span className="text-app-ink">{row.original.score ?? "–"}</span>,
          meta: { align: "right", title: "Verified fit points out of 100" },
        }),
        col.accessor((c) => c.coverage ?? -1, {
          id: "coverage",
          header: "Coverage",
          size: 88,
          minSize: 64,
          cell: ({ row }) => <span className="text-app-ink2">{row.original.coverage == null ? "–" : `${row.original.coverage}%`}</span>,
          meta: { align: "right", title: "Share of the criteria the website answered, by weight" },
        }),
        col.accessor((c) => FIT_RANK[c.fit ?? ""] ?? 0, {
          id: "fit",
          header: "Fit",
          size: 112,
          minSize: 72,
          cell: ({ row }) => <FitText company={row.original} />,
        }),
        ...criteria.map((cr) =>
          col.accessor(
            (c) => {
              const s = c.breakdown.find((b) => b.criterion_id === cr.id)?.status;
              return s ? STATUS_RANK[s] : -1;
            },
            {
              id: `c_${cr.id}`,
              header: cr.label,
              size: 132,
              minSize: 56,
              cell: ({ row }) => (
                <CriterionIcon status={row.original.breakdown.find((b) => b.criterion_id === cr.id)?.status ?? null} label={cr.label} />
              ),
              meta: { title: `${cr.label} · weight ${cr.weight}${cr.description ? `\n${cr.description}` : ""}` },
            },
          ),
        ),
        col.accessor((c) => c.profile?.industry ?? "", {
          id: "industry",
          header: "Industry",
          size: 180,
          minSize: 80,
          cell: ({ row }) => <span className="truncate text-app-ink2">{row.original.profile?.industry ?? "–"}</span>,
        }),
      ]),
    [criteria],
  );

  const table = useTable({
    features,
    columns,
    data: companies,
    state: { sorting },
    onSortingChange: setSorting,
    enableSortingRemoval: false,
    columnResizeMode: "onChange",
  });

  return (
    <table className="table-fixed border-separate border-spacing-0 text-[13px]" style={{ width: table.getTotalSize() }}>
      <colgroup>
        {table.getFlatHeaders().map((h) => (
          <col key={h.id} style={{ width: h.getSize() }} />
        ))}
      </colgroup>
      <thead>
        {table.getHeaderGroups().map((group) => (
          <tr key={group.id}>
            {group.headers.map((header) => {
              const meta = header.column.columnDef.meta;
              const sorted = header.column.getIsSorted();
              const resizing = header.column.getIsResizing();
              return (
                <th
                  key={header.id}
                  scope="col"
                  aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : "none"}
                  className={cn(
                    "group/th sticky top-0 z-10 h-8 whitespace-nowrap border-b border-app-line bg-app-surface px-3 text-left align-middle text-[12px] font-normal text-app-ink3",
                    meta?.sticky && "left-0 z-20",
                  )}
                >
                  <button
                    type="button"
                    onClick={header.column.getToggleSortingHandler()}
                    title={meta?.title}
                    className={cn(
                      "flex w-full min-w-0 items-center gap-1 rounded hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30",
                      sorted && "text-app-ink",
                      meta?.align === "right" && "flex-row-reverse",
                    )}
                  >
                    <span className="truncate">
                      <table.FlexRender header={header} />
                    </span>
                    {sorted === "desc" ? <ArrowDown className="size-3 shrink-0" /> : sorted === "asc" ? <ArrowUp className="size-3 shrink-0" /> : null}
                  </button>
                  <span
                    role="separator"
                    aria-orientation="vertical"
                    aria-label={`Resize ${typeof header.column.columnDef.header === "string" ? header.column.columnDef.header : "column"}`}
                    onMouseDown={header.getResizeHandler()}
                    onTouchStart={header.getResizeHandler()}
                    onDoubleClick={() => header.column.resetSize()}
                    className="absolute inset-y-0 -right-[3px] z-10 flex w-[7px] cursor-col-resize touch-none select-none justify-center"
                  >
                    <span className={cn("h-full w-px transition-colors", resizing ? "bg-app-accent" : "bg-transparent group-hover/th:bg-app-line")} />
                  </span>
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.map((row) => {
          const c = row.original;
          const isSelected = selected === c.domain;
          return (
            <tr
              key={row.id}
              id={`row-${c.domain}`}
              onClick={() => onSelect(c.domain)}
              aria-selected={isSelected}
              className="group cursor-pointer"
            >
              {row.getAllCells().map((cell, i) => {
                const meta = cell.column.columnDef.meta;
                return (
                  <td
                    key={cell.id}
                    className={cn(
                      "h-9 border-b border-app-line2 px-3 align-middle",
                      isSelected ? "bg-app-accent-soft" : "bg-app-surface group-hover:bg-app-raised",
                      meta?.sticky && "sticky left-0 z-[5]",
                    )}
                  >
                    {i === 0 ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(c.domain);
                        }}
                        aria-label={`Open ${c.name ?? c.domain}`}
                        className="flex w-full min-w-0 rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30"
                      >
                        <table.FlexRender cell={cell} />
                      </button>
                    ) : (
                      <span className={cn("flex min-w-0 items-center", meta?.align === "right" && "justify-end")}>
                        <table.FlexRender cell={cell} />
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
