"use client";

import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import {
  columnResizingFeature, columnSizingFeature, createSortedRowModel, metaHelper, rowSortingFeature, tableFeatures,
  useTable, type ColumnDef, type RowData, type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp } from "lucide-react";
import { cn } from "@/lib/utils";

/** sticky: the row's name column, kept in view while scrolling sideways (and the row's open button).
 *  pin: kept in view too, before it (e.g. the checkboxes). */
export type ColumnMeta = { align?: "right" | "center"; sticky?: boolean; pin?: boolean; title?: string; noSort?: boolean };

/** Whether the table's scroller is scrolled sideways: the pinned columns then show an edge. */
const ScrolledX = createContext(false);

/**
 * The scroll area around a DataTable: scrolls both ways (the header stays on top, pinned columns
 * on the left), and fades the edge where more columns are hidden, so a table wider than the pane
 * shows that it scrolls even where scrollbars are hidden.
 */
export function TableScroller({ label, children }: { label: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ left: false, right: false });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => {
      const left = el.scrollLeft > 1;
      const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
      setEdges((e) => (e.left === left && e.right === right ? e : { left, right }));
    };
    update();
    el.addEventListener("scroll", update, { passive: true });
    const observer = new ResizeObserver(update);
    observer.observe(el);
    for (const child of Array.from(el.children)) observer.observe(child);
    return () => {
      el.removeEventListener("scroll", update);
      observer.disconnect();
    };
  }, []);
  return (
    <div className="relative min-h-0 flex-1" data-more-left={edges.left || undefined} data-more-right={edges.right || undefined}>
      <div ref={ref} role="region" aria-label={label} tabIndex={0} className="absolute inset-0 overflow-auto focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-app-accent/30">
        <ScrolledX.Provider value={edges.left}>{children}</ScrolledX.Provider>
      </div>
      <div aria-hidden className={cn("pointer-events-none absolute inset-y-0 right-0 z-30 w-10 bg-linear-to-l from-app-surface to-transparent transition-opacity duration-150", edges.right ? "opacity-100" : "opacity-0")} />
    </div>
  );
}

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
  const scrolled = useContext(ScrolledX);
  const table = useTable({
    features,
    columns,
    data,
    getRowId: (row) => rowId(row),
    // A sort on a column not shown yet (scores before research ends) waits until it is.
    state: { sorting: sorting.filter((s) => columnIds(columns).has(s.id)) },
    onSortingChange: setSorting,
    enableSortingRemoval: false,
    columnResizeMode: "onChange",
  });

  // Pinned columns stick at the left, each after the ones before it; the last one shows an edge once scrolled.
  const left = new Map<string, number>();
  let offset = 0;
  for (const h of table.getFlatHeaders()) {
    const meta = h.column.columnDef.meta;
    if (!(meta?.sticky || meta?.pin)) break;
    left.set(h.column.id, offset);
    offset += h.getSize();
  }
  const lastPinned = Array.from(left.keys()).at(-1);
  const edge = (id: string) => scrolled && id === lastPinned && "shadow-[6px_0_6px_-6px_rgb(0_0_0/0.18)]";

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
                  style={left.has(header.column.id) ? { left: left.get(header.column.id) } : undefined}
                  className={cn(
                    "group/th sticky top-0 z-10 h-9 whitespace-nowrap border-b border-app-line bg-app-surface px-3 text-left align-middle text-[12px] font-normal text-app-ink3",
                    left.has(header.column.id) && "z-20",
                    edge(header.column.id),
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
                    style={left.has(cell.column.id) ? { left: left.get(cell.column.id) } : undefined}
                    className={cn(
                      "h-12 border-b border-app-line2 px-3 align-middle",
                      isSelected ? "bg-app-accent-soft" : "bg-app-surface group-hover:bg-app-raised",
                      left.has(cell.column.id) && "sticky z-[5]",
                      edge(cell.column.id),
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


/** Every column id in a (possibly grouped) column list. */
function columnIds(defs: readonly unknown[]): Set<string> {
  const ids = new Set<string>();
  const walk = (list: readonly unknown[]) => {
    for (const d of list as { id?: string; accessorKey?: string; columns?: unknown[] }[]) {
      const id = d.id ?? d.accessorKey;
      if (id) ids.add(String(id));
      if (d.columns) walk(d.columns);
    }
  };
  walk(defs);
  return ids;
}
