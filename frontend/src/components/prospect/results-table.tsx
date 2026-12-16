"use client";

import { useMemo, useState } from "react";
import {
  createColumnHelper, createSortedRowModel, metaHelper, rowSortingFeature, tableFeatures, useTable,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { Company, CriterionStatus, ICP } from "@/lib/api";
import { cn } from "@/lib/utils";
import { CompanyIcon, CriterionMark, FitBadge, ReviewMark } from "./marks";

type ColumnMeta = { width: number; align?: "right"; weight?: number };

// Stable, module-level table setup: only the features this table uses.
const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  columnMeta: metaHelper<ColumnMeta>(),
});
const col = createColumnHelper<typeof features, Company>();

const STATUS_RANK: Record<CriterionStatus, number> = { confirmed: 2, unknown: 1, rejected: 0 };
const FIT_RANK: Record<string, number> = { High: 3, Medium: 2, Low: 1, Failed: 0 };

export function employeesText(c: Company) {
  const p = c.profile;
  if (!p) return "—";
  if (p.employee_count != null) return p.employee_count.toLocaleString();
  if (p.employee_count_text) return p.employee_count_text.replace(/ employees?$/i, "").replace(/^over /i, "Over ");
  return "Not stated";
}

interface Props {
  companies: Company[];
  icp: ICP;
  selected: string | null;
  onSelect: (domain: string) => void;
}

export function ResultsTable({ companies, icp, selected, onSelect }: Props) {
  const [sorting, setSorting] = useState<SortingState>([{ id: "score", desc: true }]);

  const columns = useMemo(() => col.columns([
    col.accessor((c) => c.name ?? c.domain, {
      id: "company",
      header: "Company",
      cell: ({ row }) => (
        <span className="flex min-w-0 items-center gap-2 font-medium">
          <CompanyIcon name={row.original.name ?? row.original.domain} src={row.original.favicon} />
          <span className="truncate">{row.original.name ?? row.original.domain}</span>
        </span>
      ),
      meta: { width: 220 },
    }),
    col.accessor((c) => c.score ?? -1, {
      id: "score",
      header: "ICP score",
      cell: ({ row }) => <span className="font-mono text-[13px] font-medium">{row.original.score ?? "—"}</span>,
      meta: { width: 90, align: "right" },
    }),
    col.accessor((c) => FIT_RANK[c.fit ?? "Failed"], {
      id: "fit",
      header: "Fit",
      cell: ({ row }) => <FitBadge fit={row.original.fit} />,
      meta: { width: 80 },
    }),
    col.accessor((c) => c.review_status, {
      id: "status",
      header: "Research status",
      cell: ({ row }) => <ReviewMark status={row.original.review_status} />,
      meta: { width: 140 },
    }),
    col.accessor((c) => c.domain, {
      id: "website",
      header: "Website",
      cell: ({ row }) => (
        <a
          href={row.original.url}
          target="_blank"
          rel="noreferrer"
          onClick={(e) => e.stopPropagation()}
          className="text-link hover:underline"
        >
          {row.original.domain}
        </a>
      ),
      meta: { width: 170 },
    }),
    col.accessor((c) => c.profile?.industry ?? "", {
      id: "industry",
      header: "Industry",
      cell: ({ getValue }) => <span className="text-[#55534c]">{getValue() || "—"}</span>,
      meta: { width: 180 },
    }),
    col.accessor((c) => c.profile?.employee_count ?? -1, {
      id: "employees",
      header: "Employees",
      cell: ({ row }) => <span className="text-[#55534c]">{employeesText(row.original)}</span>,
      meta: { width: 100 },
    }),
    ...icp.criteria.map((criterion) =>
      col.accessor(
        (c) => {
          const b = c.breakdown.find((x) => x.criterion_id === criterion.id);
          return b ? STATUS_RANK[b.status] : -1;
        },
        {
          id: `c_${criterion.id}`,
          header: criterion.label,
          cell: ({ row }) => {
            const b = row.original.breakdown.find((x) => x.criterion_id === criterion.id);
            return b ? <CriterionMark status={b.status} /> : <span className="text-muted-foreground">—</span>;
          },
          meta: { width: 130, weight: criterion.weight },
        },
      ),
    ),
  ]), [icp]);

  const table = useTable({
    features,
    columns,
    data: companies,
    state: { sorting },
    onSortingChange: setSorting,
    enableSortingRemoval: false,
  });

  return (
    <table className="w-full min-w-[1240px] border-separate border-spacing-0 text-[13px]">
      <thead className="sticky top-0 z-10 bg-background">
        {table.getHeaderGroups().map((group) => (
          <tr key={group.id}>
            {group.headers.map((header) => {
              const meta = header.column.columnDef.meta;
              const sorted = header.column.getIsSorted();
              return (
                <th
                  key={header.id}
                  scope="col"
                  style={{ width: meta?.width }}
                  aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : "none"}
                  className={cn(
                    "border-b border-border bg-background px-3 py-0 text-left font-medium text-muted-foreground",
                    header.index === 0 && "sticky left-0 z-20",
                  )}
                >
                  <button
                    type="button"
                    onClick={header.column.getToggleSortingHandler()}
                    className={cn("group flex h-9 w-full items-center gap-1 whitespace-nowrap", meta?.align === "right" && "justify-end")}
                  >
                    <table.FlexRender header={header} />
                    {meta?.weight != null && <span className="font-mono text-[11px] text-[#a3a19a]">{meta.weight}</span>}
                    {sorted === "asc" ? <ArrowUp className="size-3" /> : sorted === "desc" ? <ArrowDown className="size-3" /> : (
                      <ArrowUpDown className="size-3 opacity-0 group-hover:opacity-60" />
                    )}
                  </button>
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.map((row) => {
          const isSelected = row.original.domain === selected;
          return (
            <tr
              key={row.id}
              onClick={() => onSelect(row.original.domain)}
              className={cn("cursor-pointer transition-colors", isSelected ? "bg-[#eff2fb]" : "hover:bg-[#f5f4f0] [&:hover>td]:bg-[#f5f4f0]")}
            >
              {row.getAllCells().map((cell, i) => {
                const meta = cell.column.columnDef.meta;
                return (
                  <td
                    key={cell.id}
                    className={cn(
                      "h-11 whitespace-nowrap border-b border-[#efede8] px-3",
                      meta?.align === "right" && "text-right",
                      i === 0 && "sticky left-0 z-[5] bg-background",
                      i === 0 && isSelected && "bg-[#eff2fb] shadow-[inset_2px_0_0_var(--link)]",
                    )}
                  >
                    {i === 0 ? (
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); onSelect(row.original.domain); }}
                        className="flex w-full min-w-0 text-left"
                        aria-label={`Open ${row.original.name ?? row.original.domain}`}
                      >
                        <table.FlexRender cell={cell} />
                      </button>
                    ) : (
                      <table.FlexRender cell={cell} />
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
