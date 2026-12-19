"use client";

import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { Check, ChevronRight, Circle, Loader2, Search, X } from "lucide-react";
import type { BreakdownItem, Company, CriterionStatus, PersonaFit, RunView } from "@/lib/api";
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

/** Whether the viewport is phone-sized (below Tailwind's md breakpoint). */
export function useIsMobile() {
  return useSyncExternalStore(
    (onChange) => {
      const mq = window.matchMedia("(max-width: 767px)");
      mq.addEventListener("change", onChange);
      return () => mq.removeEventListener("change", onChange);
    },
    () => window.matchMedia("(max-width: 767px)").matches,
    () => false,
  );
}

/** An icon-only button: 36px on desktop, 44px touch target on phones. */
export const iconBtn =
  "inline-flex size-9 shrink-0 items-center justify-center rounded-[8px] text-app-ink2 transition-colors hover:bg-app-line2 hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 disabled:pointer-events-none disabled:opacity-50 max-md:size-11 [&_svg]:size-[18px]";

/** A small menu that opens under its trigger and closes on a pick, a click outside or Escape. */
export function Popover({ trigger, label, children, align = "left", className, panelClassName }: {
  trigger: (props: { open: boolean; toggle: () => void }) => ReactNode;
  label: string;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
  className?: string;
  panelClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const onDown = (e: PointerEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    window.addEventListener("keydown", onKey);
    window.addEventListener("pointerdown", onDown);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("pointerdown", onDown);
    };
  }, [open]);
  return (
    <div ref={ref} className={cn("relative", className)}>
      {trigger({ open, toggle: () => setOpen((o) => !o) })}
      {open && (
        <div
          role="menu"
          aria-label={label}
          className={cn(
            "absolute top-[calc(100%+6px)] z-40 min-w-[220px] rounded-[12px] bg-app-surface p-1.5 shadow-[0_12px_32px_rgb(0_0_0/0.14),0_0_0_1px_rgb(0_0_0/0.04)] motion-safe:animate-[app-in_100ms_ease-out]",
            align === "right" ? "right-0" : "left-0",
            panelClassName,
          )}
        >
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

export const menuItem =
  "flex min-h-9 w-full items-center gap-2.5 rounded-[8px] px-2.5 text-left text-[14px] text-app-ink hover:bg-app-line2 focus-visible:bg-app-line2 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50 max-md:min-h-11 max-md:text-[15px] [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-app-ink3";

/* ------------------------------------------------------------------- marks */

export const STATUS_WORD: Record<CriterionStatus, string> = { confirmed: "Confirmed", rejected: "Rejected", unknown: "Unknown" };

/** Half a ring filled: evidence that only implies the criterion (half points). */
export function ImpliedIcon({ label }: { label: string }) {
  return (
    <svg role="img" aria-label={label} viewBox="0 0 24 24" className="size-3.5 shrink-0 text-app-ok">
      <circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="currentColor" />
    </svg>
  );
}

/** Check for stated, half ring for implied, cross for contradicted, an empty ring for no evidence yet. */
export function CriterionIcon({ status, label, evidence }: { status: CriterionStatus | null; label: string; evidence?: BreakdownItem["evidence"] }) {
  if (!status) return <span className="text-app-ink3" aria-label={`${label}: not researched`}>–</span>;
  const word = `${label}: ${STATUS_WORD[status]}`;
  if (status === "confirmed" && evidence === "indirect") return <ImpliedIcon label={`${label}: Implied`} />;
  if (status === "confirmed") return <Check role="img" aria-label={word} className="size-3.5 shrink-0 text-app-ok" strokeWidth={2.5} />;
  if (status === "rejected") return <X role="img" aria-label={word} className="size-3.5 shrink-0 text-app-bad" strokeWidth={2.5} />;
  return <Circle role="img" aria-label={word} className="size-3 shrink-0 text-[#c4c4c4]" strokeWidth={2} />;
}

/** A small, quiet label: the fit, a contact's role fit. */
const BADGE: Record<string, string> = {
  High: "bg-[#edf7f1] text-[#14653e]",
  Medium: "bg-app-accent-soft text-app-accent",
  "Needs review": "bg-[#fdf5e6] text-[#7a4f0a]",
  Low: "bg-app-line2 text-app-ink2",
  "Decision-maker": "bg-app-accent-soft text-app-accent",
  Influencer: "bg-app-line2 text-[#404040]",
  Other: "bg-app-line2 text-app-ink3",
};
export function Badge({ children, tone, className }: { children: ReactNode; tone: string; className?: string }) {
  return (
    <span className={cn("inline-flex h-5 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[4px] px-1.5 text-[12px] font-medium", BADGE[tone] ?? BADGE.Low, className)}>
      {children}
    </span>
  );
}

export const FIT_DOT: Record<string, string> = { High: "bg-app-ok", Medium: "bg-app-accent", "Needs review": "bg-[#b7791f]", Low: "bg-[#a3a3a3]" };

/** Fit as a badge. A preliminary score shows no fit yet: it may change once more pages are read. */
export function FitText({ company }: { company: Company }) {
  const s = company.status;
  if (s === "queued") return <span className="text-[12px] text-app-ink3">Queued</span>;
  if (s === "scraping" || s === "extracting")
    return (
      <span className="inline-flex items-center gap-1.5 text-[12px] text-app-ink3">
        <Loader2 className="size-3 motion-safe:animate-spin" /> Researching
      </span>
    );
  if (company.refining)
    return (
      <Badge tone="Low" className="text-app-ink3">
        <Loader2 role="img" aria-label="Preliminary: still collecting evidence" className="size-3 motion-safe:animate-spin" />
        <span title="Preliminary: still collecting evidence">Preliminary</span>
      </Badge>
    );
  return company.fit ? <FitWord fit={company.fit} /> : <span className="text-app-ink3">–</span>;
}

export const FIT_TEXT: Record<string, string> = { High: "text-app-ok", Medium: "text-app-accent", "Needs review": "text-app-warn", Low: "text-app-ink3" };

/** Fit as a coloured dot and one word: no pill. */
export function FitWord({ fit, short = false }: { fit: string; short?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", FIT_TEXT[fit] ?? "text-app-ink3")}>
      <span aria-hidden className={cn("size-1.5 shrink-0 rounded-full", FIT_DOT[fit] ?? "bg-[#a3a3a3]")} />
      {short && fit === "Needs review" ? "Review" : fit}
    </span>
  );
}

export function PersonaBadge({ fit }: { fit: PersonaFit }) {
  return <Badge tone={fit}>{fit}</Badge>;
}

/** Coverage: how much of the criteria the evidence covers. A gray bar, so it never reads as the score. */
export function Meter({ value, faint = false }: { value: number | null; faint?: boolean }) {
  if (value == null) return <span className="text-app-ink3">–</span>;
  return (
    <span className="inline-flex items-center gap-2" aria-label={`${value}% coverage`}>
      <span aria-hidden className="h-1 w-12 overflow-hidden rounded-full bg-app-line2">
        <span className={cn("block h-full rounded-full", faint ? "bg-[#c4c4c4]" : "bg-[#8a8f98]")} style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
      </span>
      <span className="text-[12px] text-app-ink3">{value}%</span>
    </span>
  );
}

/** A collapsed section: a quiet row that opens to its content. */
export function Disclosure({ title, meta, children, open, onToggle, className }: {
  title: ReactNode; meta?: ReactNode; children: ReactNode; open?: boolean; onToggle?: (open: boolean) => void; className?: string;
}) {
  return (
    <details
      open={open}
      onToggle={(e) => onToggle?.((e.currentTarget as HTMLDetailsElement).open)}
      className={cn("group/d border-t border-app-line2", className)}
    >
      <summary className="flex h-9 cursor-pointer list-none items-center gap-2 text-[13px] [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-3.5 shrink-0 text-app-ink3 transition-transform duration-150 group-open/d:rotate-90" />
        <span className="shrink-0 font-medium text-app-ink">{title}</span>
        {meta && <span className="min-w-0 truncate text-app-ink3">{meta}</span>}
      </summary>
      <div className="pb-3 pl-[22px]">{children}</div>
    </details>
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

/** Search behind an icon: opens to a field, and stays open while it holds a query. */
export function SearchToggle({ value, onChange, label }: { value: string; onChange: (q: string) => void; label: string }) {
  const [open, setOpen] = useState(!!value);
  if (!open && !value) {
    return (
      <button type="button" onClick={() => setOpen(true)} className={iconBtn} aria-label={label} title="Search">
        <Search />
      </button>
    );
  }
  return (
    <label className="relative flex items-center">
      <Search className="pointer-events-none absolute left-2.5 size-4 text-app-ink3" />
      <span className="sr-only">{label}</span>
      <input
        type="search"
        autoFocus
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onBlur={() => !value && setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            onChange("");
            setOpen(false);
          }
        }}
        placeholder="Search"
        className="h-9 w-44 rounded-full bg-[#f2f2f3] pl-8 pr-3 text-[14px] outline-none placeholder:text-app-ink3 focus:shadow-[0_0_0_2px_rgb(31_59_112/0.18)] max-md:h-10 max-md:w-36 max-md:text-[16px]"
      />
    </label>
  );
}
