"use client";

import { useState } from "react";
import { Search } from "lucide-react";
import { cn } from "@/lib/utils";
import type { CriterionStatus, Fit, ReviewStatus } from "@/lib/api";

const FIT_STYLES: Record<string, string> = {
  High: "bg-[#e5f3ea] text-[#1f6b43]",
  Medium: "bg-[#fbf0da] text-[#8a5a00]",
  Low: "bg-[#f1f0ec] text-[#55534c]",
  Failed: "bg-[#fcebe7] text-[#a1321c]",
};

export function FitBadge({ fit, className }: { fit: Fit; className?: string }) {
  if (!fit) return <span className="text-muted-foreground">—</span>;
  return (
    <span className={cn("inline-flex h-5 items-center rounded-[5px] px-1.5 text-xs font-medium", FIT_STYLES[fit], className)}>
      {fit}
    </span>
  );
}

const REVIEW: Record<ReviewStatus, { label: string; dot: string }> = {
  complete: { label: "Complete", dot: "bg-[#2e9e5b]" },
  needs_review: { label: "Needs review", dot: "bg-[#d4900a]" },
  failed: { label: "Failed", dot: "bg-[#d4502f]" },
  pending: { label: "Researching", dot: "bg-[#c9c7bf]" },
};

export function ReviewMark({ status }: { status: ReviewStatus }) {
  const r = REVIEW[status];
  return (
    <span className="inline-flex items-center gap-1.5 text-[#55534c]">
      <span className={cn("size-1.5 rounded-full", r.dot)} />
      {r.label}
    </span>
  );
}

const CRITERION: Record<CriterionStatus, { label: string; text: string; dot: string }> = {
  confirmed: { label: "Yes", text: "text-[#1f6b43]", dot: "bg-[#2e9e5b]" },
  rejected: { label: "No", text: "text-[#a1321c]", dot: "bg-[#d4502f]" },
  unknown: { label: "Unknown", text: "text-[#7c7a73]", dot: "bg-[#cfcdc6]" },
};

export function CriterionMark({ status, long }: { status: CriterionStatus; long?: boolean }) {
  const c = CRITERION[status];
  const label = long ? { confirmed: "Confirmed", rejected: "Rejected", unknown: "Unknown" }[status] : c.label;
  return (
    <span className={cn("inline-flex items-center gap-1.5", c.text)}>
      <span className={cn("size-1.5 shrink-0 rounded-full", c.dot)} />
      {label}
    </span>
  );
}

/** The company's real favicon, falling back to a letter tile if it fails to load. */
export function CompanyIcon({ name, src, size = 20 }: { name: string; src: string | null; size?: number }) {
  const [failed, setFailed] = useState(false);
  const letter = (name.replace(/^(https?:\/\/)?(www\.)?/, "")[0] ?? "?").toUpperCase();
  if (!src || failed) {
    return (
      <span
        className="inline-flex shrink-0 items-center justify-center rounded-[5px] bg-[#eeede8] text-[10px] font-semibold text-[#55534c]"
        style={{ width: size, height: size }}
        aria-hidden
      >
        {letter}
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- favicons come from arbitrary company domains
    <img
      src={src}
      alt=""
      width={size}
      height={size}
      onError={() => setFailed(true)}
      className="shrink-0 rounded-[5px] border border-border bg-white object-contain"
      style={{ width: size, height: size }}
    />
  );
}

export function AgentMark({ size = 22 }: { size?: number }) {
  return (
    <span
      className="inline-flex shrink-0 items-center justify-center rounded-[6px] bg-foreground text-background"
      style={{ width: size, height: size }}
      aria-hidden
    >
      <Search style={{ width: size * 0.52, height: size * 0.52 }} strokeWidth={2.5} />
    </span>
  );
}

export function SourceBadge({ source, researchedOn }: { source: "live" | "cached_demo"; researchedOn: string | null }) {
  if (source === "cached_demo") {
    const date = researchedOn
      ? new Date(researchedOn + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
      : "";
    return (
      <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-[#fbf0da] px-2.5 text-xs font-medium text-[#8a5a00]">
        <span className="size-1.5 rounded-full bg-[#d4900a]" />
        Cached research · {date}
      </span>
    );
  }
  return (
    <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-[#e5f3ea] px-2.5 text-xs font-medium text-[#1f6b43]">
      <span className="size-1.5 rounded-full bg-[#2e9e5b]" />
      Live research
    </span>
  );
}
