"use client";

import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Criterion, ICP } from "@/lib/api";
import { cn } from "@/lib/utils";
import { AgentMark } from "./marks";

interface Props {
  prompt: string;
  companiesLabel: string;
  icp: ICP;
  source: "cached_demo" | "generated";
  onChange: (icp: ICP) => void;
  onRun: () => void;
  onBack: () => void;
  busy: boolean;
  error: string | null;
}

function slug(label: string) {
  return label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 48) || "criterion";
}

export function CriteriaReview({ prompt, companiesLabel, icp, source, onChange, onRun, onBack, busy, error }: Props) {
  const total = icp.criteria.reduce((sum, c) => sum + (Number.isFinite(c.weight) ? c.weight : 0), 0);
  const valid = total === 100 && icp.criteria.length > 0 && icp.criteria.every((c) => c.label.trim());

  const update = (i: number, patch: Partial<Criterion>) =>
    onChange({ ...icp, criteria: icp.criteria.map((c, j) => (j === i ? { ...c, ...patch } : c)) });
  const remove = (i: number) => onChange({ ...icp, criteria: icp.criteria.filter((_, j) => j !== i) });
  const add = () => {
    const ids = new Set(icp.criteria.map((c) => c.id));
    let id = "new_criterion";
    while (ids.has(id)) id += "_2";
    onChange({ ...icp, criteria: [...icp.criteria, { id, label: "", description: "", weight: 0 }] });
  };

  return (
    <main className="flex flex-1 justify-center px-6 pb-16 pt-10">
      <div className="flex w-full max-w-[760px] flex-col gap-6">
        <div className="flex max-w-[600px] flex-col items-end gap-1.5 self-end">
          <div className="rounded-[14px] bg-secondary px-3.5 py-2.5 leading-relaxed">{prompt}</div>
          <span className="text-xs text-muted-foreground">{companiesLabel}</span>
        </div>

        <div className="flex gap-3">
          <AgentMark size={24} />
          <div className="flex min-w-0 flex-1 flex-col gap-3">
            <p className="mt-0.5 leading-relaxed">
              I’ll qualify companies with these criteria. Edit the wording or weights, then start the research.
              {source === "cached_demo" && (
                <span className="text-muted-foreground"> These match the pre-researched sample, so changing weights is free; changing criteria needs live research.</span>
              )}
            </p>

            <div className="overflow-hidden rounded-xl border border-input bg-card">
              <div className="grid grid-cols-[1fr_88px_32px] gap-3 border-b border-border bg-background px-3.5 py-2 text-xs font-medium text-muted-foreground">
                <span>Criterion</span>
                <span className="text-right">Points</span>
                <span />
              </div>
              {icp.criteria.map((c, i) => (
                <div key={i} className="grid grid-cols-[1fr_88px_32px] items-start gap-3 border-b border-border px-3.5 py-2.5 last:border-b-0">
                  <div className="flex min-w-0 flex-col">
                    <input
                      value={c.label}
                      onChange={(e) => update(i, { label: e.target.value, ...(c.id.startsWith("new_criterion") ? { id: slug(e.target.value) } : {}) })}
                      placeholder="Criterion name"
                      aria-label="Criterion name"
                      className="bg-transparent py-0.5 font-medium outline-none placeholder:text-muted-foreground"
                    />
                    <textarea
                      value={c.description}
                      onChange={(e) => update(i, { description: e.target.value })}
                      placeholder="What counts as evidence on the website"
                      aria-label="What counts as evidence"
                      rows={1}
                      className="field-sizing-content resize-none bg-transparent py-0.5 text-[13px] leading-snug text-muted-foreground outline-none"
                    />
                  </div>
                  <div className="flex items-center justify-end gap-1.5 pt-0.5">
                    <input
                      type="number"
                      min={0}
                      max={100}
                      value={Number.isFinite(c.weight) ? c.weight : ""}
                      onChange={(e) => update(i, { weight: e.target.value === "" ? NaN : Math.max(0, Math.round(Number(e.target.value))) })}
                      aria-label={`Points for ${c.label || "criterion"}`}
                      className="h-7 w-14 rounded-md border border-input bg-background px-2 text-right font-mono text-[13px] outline-none focus:border-ring"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => remove(i)}
                    aria-label={`Remove ${c.label || "criterion"}`}
                    className="mt-0.5 flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary hover:text-foreground"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              ))}
              <div className="flex flex-wrap items-center gap-3 border-t border-border bg-background px-3.5 py-2.5">
                <button type="button" onClick={add} className="inline-flex items-center gap-1 text-[13px] text-[#55534c] hover:text-foreground">
                  <Plus className="size-3.5" /> Add criterion
                </button>
                <span className="text-xs text-muted-foreground">
                  High ≥ {icp.high_threshold} · Medium {icp.medium_threshold}–{icp.high_threshold - 1} · Low below {icp.medium_threshold}
                </span>
                <span className="flex-1" />
                <span className={cn("font-mono text-[13px] font-medium", total === 100 ? "text-[#1f6b43]" : "text-destructive")}>
                  Total {total} / 100
                </span>
              </div>
            </div>

            {error && <p className="text-[13px] text-destructive">{error}</p>}
            <div className="flex gap-2">
              <Button onClick={onRun} disabled={!valid || busy} className="h-9 px-4">
                {busy ? "Starting…" : "Run research"}
              </Button>
              <Button variant="outline" onClick={onBack} className="h-9 px-3.5">Edit description</Button>
              {total !== 100 && <span className="self-center text-[13px] text-muted-foreground">Weights must total 100.</span>}
            </div>
          </div>
        </div>
      </div>
    </main>
  );
}
