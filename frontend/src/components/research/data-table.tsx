"use client";

import { useState } from "react";
import {
  columnResizingFeature, columnSizingFeature, createSortedRowModel, metaHelper, rowSortingFeature, tableFeatures,
  useTable, type ColumnDef, type RowData, type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp } from "lucide-react";
import { cn } from "@/lib/utils";

export type ColumnMeta = { align?: "right" | "center"; sticky?: boolean; title?: string; noSort?: boolean };

export const features = tableFeatures({
  rowSortingFeature,
  columnSizingFeature,
  columnResizingFeature,
  sortedRowModel: createSortedRowModel(),
  columnMeta: metaHelper<ColumnMeta>(),
});

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- columns mix value types
type Columns<T extends RowData> = ColumnDef<typeof features, T, any>[];

/** A compact sortable table with resizable columns and a sticky header. Rows open on click. */
export function DataTable<T extends RowData>(props: {
  data: T[];
  columns: Columns<T>;
  rowId: (row: T) => string;
  rowLabel: (row: T) => string;
  selected: string | null;
  onSelect: (id: string) => void;
  initialSort: SortingState;
}) {
  const { data, columns, rowId, selected, onSelect } = props;
  const [sorting, setSorting] = useState<SortingState>(props.initialSort);
  const table = useTable({
    features,
    columns,
    data,
    getRowId: (row) => rowId(row),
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
              const label = typeof header.column.columnDef.header === "string" ? header.column.columnDef.header : header.id;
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
                  {meta?.noSort ? (
                    <table.FlexRender header={header} />
                  ) : (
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
                  )}
                  {!meta?.noSort && (
                    <span
                      role="separator"
                      aria-orientation="vertical"
                      aria-label={`Resize ${label}`}
                      onMouseDown={header.getResizeHandler()}
                      onTouchStart={header.getResizeHandler()}
                      onDoubleClick={() => header.column.resetSize()}
                      className="absolute inset-y-0 -right-[3px] z-10 flex w-[7px] cursor-col-resize touch-none select-none justify-center"
                    >
                      <span className={cn("h-full w-px transition-colors", header.column.getIsResizing() ? "bg-app-accent" : "bg-transparent group-hover/th:bg-app-line")} />
                    </span>
                  )}
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.map((row) => {
          const id = rowId(row.original);
          const isSelected = selected === id;
          return (
            <tr key={row.id} id={`row-${id}`} onClick={() => onSelect(id)} aria-selected={isSelected} className="group cursor-pointer">
              {row.getAllCells().map((cell) => {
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
                    {meta?.sticky ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(id);
                        }}
                        aria-label={`Open ${props.rowLabel(row.original)}`}
                        className="flex w-full min-w-0 rounded text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30"
                      >
                        <table.FlexRender cell={cell} />
                      </button>
                    ) : (
                      <span className={cn("flex min-w-0 items-center", meta?.align === "right" && "justify-end", meta?.align === "center" && "justify-center")}>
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
