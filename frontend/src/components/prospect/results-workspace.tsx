"use client";

import { useMemo, useState } from "react";
import { Download, HelpCircle, Search, SlidersHorizontal, TextSearch, Users, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, type ChatMessage, type Company, type RunView } from "@/lib/api";
import { cn } from "@/lib/utils";
import { ChatDock, type Prompt } from "./chat-dock";
import { CompanyPanel } from "./company-panel";
import { AgentMark, SourceBadge } from "./marks";
import { ResultsTable } from "./results-table";

type FitFilter = "All" | "High" | "Medium" | "Low" | "Review";

interface Props {
  run: RunView;
  messages: ChatMessage[];
  chatBusy: boolean;
  onSend: (text: string) => void;
  onRetry: (index: number) => void;
  onDiscard: (index: number) => void;
  agentFilter: { label: string; domains: string[] } | null;
  onClearAgentFilter: () => void;
  selected: string | null;
  onSelect: (domain: string | null) => void;
}

function suggestionsFor(run: RunView): Prompt[] {
  const top = [...run.companies].filter((c) => c.score != null).sort((a, b) => (b.score ?? 0) - (a.score ?? 0))[0];
  const service = run.icp.criteria[Math.min(3, run.icp.criteria.length - 1)]?.label
    .replace(/\s+services?$/i, "").toLowerCase();
  const threshold = run.icp.high_threshold;
  const prompts: (Prompt | null)[] = [
    { label: "Under 200 employees", text: "Show me companies with fewer than 200 employees.", icon: Users },
    service ? { label: `Mentions ${service}`, text: `Which companies mention ${service}?`, icon: TextSearch } : null,
    top && (top.fit === "High" || top.fit === "Medium")
      ? { label: `Why ${top.name}?`, text: `Why did you rank ${top.name} highly?`, icon: HelpCircle }
      : null,
    { label: `Minimum score ${threshold}`, text: `Change the minimum fit score to ${threshold}.`, icon: SlidersHorizontal },
    { label: "Export top 10", text: "Export the top 10 prospects.", icon: Download },
  ];
  return prompts.filter((p): p is Prompt => p !== null);
}

export function ResultsWorkspace(props: Props) {
  const { run, messages, chatBusy, onSend, onRetry, onDiscard, agentFilter, onClearAgentFilter, selected, onSelect } = props;
  const [query, setQuery] = useState("");
  const [fit, setFit] = useState<FitFilter>("All");

  const counts = useMemo(() => ({
    All: run.companies.length,
    High: run.companies.filter((c) => c.fit === "High").length,
    Medium: run.companies.filter((c) => c.fit === "Medium").length,
    Low: run.companies.filter((c) => c.fit === "Low").length,
    Review: run.companies.filter((c) => c.review_status !== "complete").length,
  }), [run.companies]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return run.companies.filter((c: Company) =>
      (fit === "All" || (fit === "Review" ? c.review_status !== "complete" : c.fit === fit)) &&
      (!q || [c.name, c.domain, c.profile?.industry].some((v) => v?.toLowerCase().includes(q))) &&
      (!agentFilter || agentFilter.domains.includes(c.domain)));
  }, [run.companies, query, fit, agentFilter]);

  const selectedCompany = run.companies.find((c) => c.domain === selected) ?? null;
  const exportDomains = visible.length === run.companies.length ? undefined : visible.map((c) => c.domain);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-col gap-3 px-5 pb-3 pt-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="text-[17px] font-semibold tracking-[-0.01em]">{run.icp.summary}</h1>
          <SourceBadge source={run.source} researchedOn={run.researched_on} />
          <span className="flex-1" />
          <Button variant="outline" size="sm" asChild>
            <a href={api.exportUrl(run.id, exportDomains)} download>
              <Download /> Export CSV
            </a>
          </Button>
        </div>

        {run.summary && (
          <div className="flex max-w-[880px] items-start gap-2.5">
            <AgentMark size={20} />
            <p className="leading-relaxed text-[#33322e]">{run.summary}</p>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex h-8 w-56 items-center gap-1.5 rounded-md border border-input bg-card px-2.5 focus-within:border-ring">
            <Search className="size-3.5 text-muted-foreground" />
            <span className="sr-only">Search companies</span>
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search"
              className="min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
            />
          </label>
          <div className="flex gap-0.5 rounded-lg border border-input bg-card p-0.5" role="group" aria-label="Filter by fit">
            {(["All", "High", "Medium", "Low", "Review"] as FitFilter[]).map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => setFit(f)}
                aria-pressed={fit === f}
                className={cn(
                  "h-6 rounded-md px-2 text-xs transition-colors",
                  fit === f ? "bg-foreground text-background" : "text-[#55534c] hover:bg-secondary",
                )}
              >
                {f === "Review" ? "Needs review" : f}
                <span className={cn("ml-1 font-mono text-[10px]", fit === f ? "opacity-70" : "text-muted-foreground")}>{counts[f]}</span>
              </button>
            ))}
          </div>
          {agentFilter && (
            <span className="inline-flex h-7 items-center gap-1 rounded-md bg-[#eef2fd] pl-2.5 pr-1 text-xs text-[#2f4bb8]">
              {agentFilter.label}
              <button type="button" onClick={onClearAgentFilter} aria-label="Clear filter" className="rounded p-0.5 hover:bg-[#dfe6fb]">
                <X className="size-3" />
              </button>
            </span>
          )}
          <span className="flex-1" />
          <span className="text-xs text-muted-foreground">{visible.length} of {run.companies.length} companies</span>
        </div>
      </div>

      <div className="flex min-h-0 flex-1 border-t border-border">
        <div className={cn("min-w-0 flex-1 overflow-auto", selectedCompany && "hidden md:block")}>
          <ResultsTable companies={visible} icp={run.icp} selected={selected} onSelect={onSelect} />
          {visible.length === 0 && <p className="px-5 py-4 text-muted-foreground">No companies match these filters.</p>}
        </div>
        {selectedCompany && <CompanyPanel company={selectedCompany} onClose={() => onSelect(null)} />}
      </div>

      <ChatDock
        messages={messages}
        busy={chatBusy}
        onSend={onSend}
        onRetry={onRetry}
        onDiscard={onDiscard}
        suggestions={suggestionsFor(run)}
        names={Object.fromEntries(run.companies.map((c) => [c.domain, c.name ?? c.domain]))}
      />
    </div>
  );
}
