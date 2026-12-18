"use client";

import { useState } from "react";
import { Check, Circle, Loader2, X } from "lucide-react";
import type { Company, CriterionStatus, RunView } from "@/lib/api";
import { cn } from "@/lib/utils";

/* ------------------------------------------------------------------ controls */

export const btn = {
  base: "inline-flex h-7 shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[5px] px-2.5 text-[13px] font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-3.5 [&_svg]:shrink-0",
  primary: "bg-app-accent text-white hover:bg-app-accent-hover",
  secondary: "border border-app-line bg-app-surface text-app-ink hover:bg-app-raised",
  ghost: "text-app-ink2 hover:bg-app-line2 hover:text-app-ink",
};

export function Button({
  variant = "secondary",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof Omit<typeof btn, "base"> }) {
  return <button type="button" className={cn(btn.base, btn[variant], className)} {...props} />;
}

/** An input that reads as text until hovered or focused. */
export const field =
  "h-7 w-full rounded-[5px] border border-transparent bg-transparent px-1.5 text-[13px] text-app-ink outline-none transition-colors duration-150 placeholder:text-app-ink3 hover:border-app-line focus:border-app-accent/50";

/* ------------------------------------------------------------------- marks */

export const STATUS_WORD: Record<CriterionStatus, string> = { confirmed: "Confirmed", rejected: "Rejected", unknown: "Unknown" };

/** Check for confirmed, cross for rejected, an empty ring for unknown. */
export function CriterionIcon({ status, label }: { status: CriterionStatus | null; label: string }) {
  if (!status) return <span className="text-app-ink3" aria-label={`${label}: not researched`}>–</span>;
  const word = `${label}: ${STATUS_WORD[status]}`;
  if (status === "confirmed") return <Check role="img" aria-label={word} className="size-3.5 shrink-0 text-app-ok" strokeWidth={2.5} />;
  if (status === "rejected") return <X role="img" aria-label={word} className="size-3.5 shrink-0 text-app-bad" strokeWidth={2.5} />;
  return <Circle role="img" aria-label={word} className="size-3 shrink-0 text-[#c4c4c4]" strokeWidth={2} />;
}

/** Fit as a word. Needs review is the only state with colour, because it asks for action. */
export function FitText({ company }: { company: Company }) {
  const s = company.status;
  if (s === "queued") return <span className="text-app-ink3">Queued</span>;
  if (s === "scraping" || s === "extracting")
    return (
      <span className="inline-flex items-center gap-1.5 text-app-ink3">
        <Loader2 className="size-3 motion-safe:animate-spin" /> Researching
      </span>
    );
  const word =
    company.fit === "Needs review" ? <span className="text-app-warn">Needs review</span>
    : company.fit === "Low" ? <span className="text-app-ink3">Low</span>
    : <span className="text-app-ink">{company.fit ?? "–"}</span>;
  if (!company.refining) return word;
  // A preliminary score: the fit may still change once the follow-up's pages are read.
  return (
    <span className="inline-flex items-center gap-1.5" title="Preliminary: still collecting evidence">
      {word}
      <Loader2 role="img" aria-label="Preliminary: still collecting evidence" className="size-3 text-app-ink3 motion-safe:animate-spin" />
    </span>
  );
}

export function CompanyLogo({ company, size = 16 }: { company: Pick<Company, "name" | "domain" | "favicon">; size?: number }) {
  const [failed, setFailed] = useState(false);
  const name = company.name ?? company.domain;
  if (!company.favicon || failed) {
    return (
      <span
        aria-hidden
        className="inline-flex shrink-0 items-center justify-center rounded-[3px] bg-app-line2 font-medium text-app-ink2"
        style={{ width: size, height: size, fontSize: Math.round(size * 0.6) }}
      >
        {name.replace(/^(https?:\/\/)?(www\.)?/, "")[0]?.toUpperCase()}
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- favicons come from arbitrary company domains
    <img
      src={company.favicon}
      alt=""
      width={size}
      height={size}
      onError={() => setFailed(true)}
      className="shrink-0 rounded-[3px] object-contain"
      style={{ width: size, height: size }}
    />
  );
}

export function sampleLabel(source: RunView["source"], researchedOn: string | null) {
  if (source !== "cached_demo") return null;
  const date = researchedOn
    ? new Date(researchedOn + "T12:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
    : null;
  return `Sample data${date ? ` · ${date}` : ""}`;
}

/** A failed site's reason in the rep's words, not the HTTP layer's. */
export function failureReason(error: string | null) {
  if (!error) return "The site didn’t respond.";
  if (/HTTP 40[13]/.test(error)) return "The site blocks automated visitors.";
  if (/HTTP 404/.test(error)) return "The page wasn’t found.";
  if (/HTTP 5\d\d/.test(error)) return "The site had a server error.";
  if (/robots/i.test(error)) return "The site asks not to be crawled.";
  if (/public|private|unsafe/i.test(error)) return "This isn’t a public website.";
  if (/set up/i.test(error)) return "Live research isn’t set up yet.";
  if (/reach/i.test(error)) return "The site didn’t respond.";
  return error.replace(/^Research failed: /, "");
}

export function hostPath(url: string) {
  try {
    const u = new URL(url);
    return (u.hostname.replace(/^www\./, "") + (u.pathname === "/" ? "" : u.pathname)).replace(/\/$/, "");
  } catch {
    return url;
  }
}

export function ErrorNote({ text, onDismiss }: { text: string; onDismiss?: () => void }) {
  return (
    <p role="alert" className="flex items-start gap-2 text-[13px] text-app-bad">
      <span className="min-w-0 flex-1">{text}</span>
      {onDismiss && (
        <button type="button" onClick={onDismiss} aria-label="Dismiss" className="rounded p-0.5 text-app-bad/70 hover:text-app-bad">
          <X className="size-3.5" />
        </button>
      )}
    </p>
  );
}
