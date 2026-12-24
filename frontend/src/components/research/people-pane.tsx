"use client";

import { useEffect, useRef, useState } from "react";
import { Download, ListFilter, Loader2, Users, X } from "lucide-react";
import { api, type Contact, type RunView } from "@/lib/api";
import { cn } from "@/lib/utils";
import { TableScroller } from "./data-table";
import { Button, SearchToggle, iconBtn, useIsMobile } from "./parts";
import { EMAIL_FILTERS, EmailStatusText, FitWord, PeopleTable, emailMatches, missingReason, type EmailFilter } from "./people";

type Scope = "all" | "high" | "selected";
const control = "h-8 rounded-[8px] border border-app-line bg-transparent px-2 text-[14px] text-app-ink outline-none focus:border-app-accent/50";

/** "Find contacts": who to reach (suggested from what you sell) and at which companies. */
export function FindContacts({ run, checked, onFind, suggested, openSignal = 0, busy: researching = false, block = false }: {
  run: RunView; checked: Set<string>; onFind: (persona: string, scope: Scope) => Promise<void>;
  /** Roles already recommended (by the research agent): used instead of asking for a suggestion. */
  suggested?: string;
  /** Bumped to open the dialog from elsewhere (the research summary). It never sends on its own. */
  openSignal?: number;
  /** Research is still running: contacts wait until the companies are scored. */
  busy?: boolean;
  /** A full-width button (the phone's bottom bar). */
  block?: boolean;
}) {
  const ok = run.companies.filter((c) => c.status === "done");
  const counts: Record<Scope, number> = {
    high: ok.filter((c) => c.fit === "High").length,
    all: ok.length,
    selected: ok.filter((c) => checked.has(c.domain)).length,
  };
  const [open, setOpen] = useState(false);
  const [persona, setPersona] = useState("");
  const [scope, setScope] = useState<Scope>("high");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const asked = useRef(false);
  const running = run.contacts_job?.state === "running";

  const show = () => {
    setScope(counts.selected ? "selected" : counts.high ? "high" : "all");
    setError(null);
    setOpen(true);
    if (suggested) setPersona((p) => p || suggested);
    else if (!asked.current) {
      asked.current = true;
      api.persona(run.id).then((r) => setPersona((p) => p || r.persona)).catch(() => {});
    }
  };
  const lastSignal = useRef(openSignal);
  useEffect(() => {
    if (openSignal === lastSignal.current) return;
    lastSignal.current = openSignal;
    show();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openSignal]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await onFind(persona.trim(), scope);
      setOpen(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative">
      <Button variant="primary" onClick={() => (open ? setOpen(false) : show())} disabled={running || researching || !counts.all} aria-expanded={open}
        title={researching ? "Available once research finishes" : undefined}
        className={block ? "h-12 w-full rounded-[12px] text-[16px] [&_svg]:size-[18px]" : "h-9 rounded-[8px] px-3.5 text-[14px]"}>
        {running ? <Loader2 className="motion-safe:animate-spin" /> : <Users />} Find contacts
      </Button>
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} aria-hidden />
          <div role="dialog" aria-label="Find contacts" className="z-40 rounded-[12px] bg-app-surface p-4 shadow-[0_12px_32px_rgb(0_0_0/0.14),0_0_0_1px_rgb(0_0_0/0.04)] max-md:fixed max-md:inset-x-4 max-md:bottom-[max(80px,calc(env(safe-area-inset-bottom)+80px))] md:absolute md:right-0 md:top-[calc(100%+6px)] md:w-[320px]">
            <label htmlFor="persona" className="text-[12px] text-app-ink3">Who to reach</label>
            <textarea
              id="persona"
              autoFocus
              rows={3}
              value={persona}
              onChange={(e) => setPersona(e.target.value)}
              placeholder="CEOs, Managing Partners, Heads of Financial Planning"
              className="mt-1 block w-full resize-none rounded-[5px] border border-app-line px-2 py-1.5 text-[13px] leading-5 outline-none focus:border-app-accent/50"
            />
            <fieldset className="mt-3">
              <legend className="text-[12px] text-app-ink3">At</legend>
              <div className="mt-1 flex flex-col gap-1">
                {(["high", "all", "selected"] as const).map((s) => (
                  <label key={s} className={cn("flex items-center gap-2 text-[13px]", !counts[s] && "text-app-ink3")}>
                    <input type="radio" name="scope" checked={scope === s} disabled={!counts[s]} onChange={() => setScope(s)} className="accent-app-accent" />
                    {{ high: "High-fit companies", all: "All companies", selected: "Selected companies" }[s]}
                    <span className="text-app-ink3">{counts[s]}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            {error && <p className="mt-2 text-[12px] text-app-bad" role="alert">{error}</p>}
            <div className="mt-3 flex items-center gap-2">
              <span className="flex-1 text-[12px] text-app-ink3">Top 3 at up to 6 companies</span>
              <Button variant="primary" onClick={submit} disabled={busy || !persona.trim() || !counts[scope]}>
                {busy && <Loader2 className="motion-safe:animate-spin" />}
                Find contacts
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export type ExportKind = "email" | "verified" | "all";
const EXPORTS: Record<ExportKind, string> = { email: "Contacts with emails", verified: "Verified emails only", all: "All contacts" };

/** Which contacts each export holds. */
export function exportPicks(contacts: Contact[]): Record<ExportKind, Contact[]> {
  return {
    email: contacts.filter((c) => emailMatches(c, "email")),
    verified: contacts.filter((c) => emailMatches(c, "verified")),
    all: contacts,
  };
}

/** Download contacts as CSV: the Export button's download, also asked for in the conversation.
 * The owner's file includes their Hunter results (fetched with the access code). Returns how many. */
export async function downloadContacts(run: RunView, contacts: Contact[], kind: ExportKind, owner: boolean) {
  const picks = exportPicks(contacts);
  const rows = picks[kind].length ? picks[kind] : picks.all;  // none with an email: everyone
  const ids = rows.map((c) => c.id);
  if (!owner) {
    const a = document.createElement("a");
    a.href = api.contactsExportUrl(run.id, ids);
    a.click();
  } else {
    await api.downloadPrivateContacts(run.id, ids);
  }
  return rows.length;
}

/** Export CSV, the People tab's main action: contacts with emails (the default), verified
 * emails only, or everyone, from the people shown. Stored results only; nothing is looked up. */
export function ExportContacts({ run, contacts, filtered, owner, block = false }: {
  run: RunView; contacts: Contact[];
  /** Fewer people are shown than the segment has. */
  filtered: boolean;
  /** Includes the owner's Hunter results (fetched with the access code). */
  owner: boolean;
  block?: boolean;
}) {
  const picks = exportPicks(contacts);
  const first = (["email", "verified", "all"] as const).find((k) => picks[k].length) ?? "email";
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<ExportKind>("email");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  const show = () => {
    setKind(first);
    setError(null);
    setOpen(true);
  };
  const download = async () => {
    setError(null);
    setBusy(true);
    try {
      await downloadContacts(run, contacts, kind, owner);
      setOpen(false);
    } catch {
      setError("Could not export contacts.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative">
      <Button variant="primary" onClick={() => (open ? setOpen(false) : show())} disabled={!contacts.length} aria-expanded={open}
        className={block ? "h-12 w-full rounded-[12px] text-[16px] [&_svg]:size-[18px]" : "h-9 rounded-[8px] px-3.5 text-[14px]"}>
        <Download /> Export CSV
      </Button>
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} aria-hidden />
          <div role="dialog" aria-label="Export CSV" className="z-40 rounded-[12px] bg-app-surface p-4 shadow-[0_12px_32px_rgb(0_0_0/0.14),0_0_0_1px_rgb(0_0_0/0.04)] max-md:fixed max-md:inset-x-4 max-md:bottom-[max(80px,calc(env(safe-area-inset-bottom)+80px))] md:absolute md:right-0 md:top-[calc(100%+6px)] md:w-[300px]">
            <fieldset>
              <legend className="text-[12px] text-app-ink3">Export</legend>
              <div className="mt-1 flex flex-col gap-1">
                {(["email", "verified", "all"] as const).map((k) => (
                  <label key={k} className={cn("flex min-h-7 items-center gap-2 text-[13px] max-md:min-h-10 max-md:text-[15px]", !picks[k].length && "text-app-ink3")}>
                    <input type="radio" name="export" checked={kind === k} disabled={!picks[k].length} onChange={() => setKind(k)} className="accent-app-accent" />
                    {EXPORTS[k]}
                    <span className="text-app-ink3">{picks[k].length}</span>
                  </label>
                ))}
              </div>
            </fieldset>
            {error && <p className="mt-2 text-[12px] text-app-bad" role="alert">{error}</p>}
            <div className="mt-3 flex items-center gap-2">
              <span className="flex-1 text-[12px] text-app-ink3">{filtered ? `Of the ${contacts.length} shown` : ""}</span>
              <Button variant="primary" onClick={download} disabled={busy || !picks[kind].length}>
                {busy && <Loader2 className="motion-safe:animate-spin" />}
                Download
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export function PeoplePane(props: {
  privateExport?: boolean;
  run: RunView;
  agentFilter: { label: string; ids: string[] } | null;
  clearAgentFilter: () => void;
  /** Company and email filters, kept by the page so a count on Companies can open them. */
  filter: { company: string; email: EmailFilter };
  setFilter: (f: { company: string; email: EmailFilter }) => void;
  selected: string | null;
  onSelect: (id: string) => void;
  onFind: () => void;
  /** The Companies / People switch, at the start of the toolbar. */
  lead?: React.ReactNode;
  /** Owners only: the Hunter pass, while it runs and what it found. */
  hunterStatus?: string | null;
  /** Owners only: contacts Hunter has no answer for yet, and the retry for them. */
  retryable?: number;
  onRetry?: () => void;
}) {
  const { run, agentFilter, filter } = props;
  const [query, setQuery] = useState("");
  const [title, setTitle] = useState("");
  const [showFilters, setShowFilters] = useState(false);
  const mobile = useIsMobile();
  const all = run.contacts;
  const q = query.trim().toLowerCase();
  const t = title.trim().toLowerCase();
  // The people shown before the email filter: what the chips count and the export offers.
  const shown = all.filter((c) => {
    if (agentFilter && !agentFilter.ids.includes(c.id)) return false;
    if (filter.company && c.domain !== filter.company) return false;
    if (t && !c.title.toLowerCase().includes(t)) return false;
    if (q && ![c.name, c.company, c.title, c.email].some((v) => v?.toLowerCase().includes(q))) return false;
    return true;
  });
  const visible = shown.filter((c) => emailMatches(c, filter.email));
  const companies = [...new Map(all.map((c) => [c.domain, c.company])).entries()];
  const limited = all.some((c) => c.hunter_skipped === "limit");
  const export_ = (block: boolean) => (
    <ExportContacts run={run} contacts={shown} filtered={shown.length !== all.length} owner={!!props.privateExport} block={block} />
  );

  if (!all.length) {
    return (
      <>
      {props.lead && <div className="flex min-h-[60px] shrink-0 flex-wrap items-center gap-x-1 py-2 pl-5 pr-2 md:pl-6">{props.lead}</div>}
      <div className="flex flex-1 items-center justify-center px-6 text-app-ink3">
        {run.contacts_job?.state === "running" ? (
          <span className="inline-flex items-center gap-1.5"><Loader2 className="size-3.5 motion-safe:animate-spin" /> Finding contacts</span>
        ) : (
          <p>
            No contacts yet.{" "}
            <button type="button" onClick={props.onFind} className="font-medium text-app-accent hover:underline">Find contacts</button>
          </p>
        )}
      </div>
      </>
    );
  }

  const filters = !!(title || filter.company);
  const status = props.hunterStatus ?? (limited ? "The monthly Hunter limit is reached." : null);
  return (
    <>
      <div className="flex min-h-[60px] shrink-0 flex-wrap items-center gap-x-1 gap-y-1 py-2 pl-5 pr-2 md:pl-6 md:pr-5">
        {props.lead}
        <span className="flex-1" />
        <SearchToggle value={query} onChange={setQuery} label="Search people" />
        <button type="button" onClick={() => setShowFilters((v) => !v)} aria-expanded={showFilters || filters} aria-label="Filter people" title="Filter"
          className={cn(iconBtn, (showFilters || filters) && "bg-app-line2 text-app-ink")}>
          <ListFilter />
        </button>
        {!mobile && <span className="ml-2">{export_(false)}</span>}
      </div>
      {(showFilters || filters) && (
        <div className="flex shrink-0 flex-wrap items-center gap-2 px-5 pb-3 md:px-6">
          <label>
            <span className="sr-only">Filter by title</span>
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title" className={cn(control, "w-32")} />
          </label>
          <label>
            <span className="sr-only">Filter by company</span>
            <select value={filter.company} onChange={(e) => props.setFilter({ ...filter, company: e.target.value })}
              className={cn(control, filter.company ? "text-app-ink" : "text-app-ink3")}>
              <option value="">All companies</option>
              {companies.map(([d, n]) => <option key={d} value={d}>{n}</option>)}
            </select>
          </label>
        </div>
      )}
      <div role="group" aria-label="Filter by email" className="flex shrink-0 items-center gap-1.5 overflow-x-auto px-5 pb-3 text-[13px] [scrollbar-width:none] md:px-6 max-md:text-[14px]">
        {(["all", "email", "verified"] as const).map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={filter.email === f}
            onClick={() => props.setFilter({ ...filter, email: f })}
            className={cn(
              "inline-flex h-7 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 max-md:h-[34px]",
              filter.email === f ? "bg-app-ink text-white" : "bg-[#f2f2f3] text-app-ink hover:bg-app-line",
            )}
          >
            {EMAIL_FILTERS[f]}
            <span className={filter.email === f ? "text-white/60" : "text-app-ink3"}>{shown.filter((c) => emailMatches(c, f)).length}</span>
          </button>
        ))}
        {agentFilter && (
          <span className="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-app-accent-soft pl-3 pr-1 text-app-accent max-md:h-[34px]">
            {agentFilter.label}
            <button type="button" onClick={props.clearAgentFilter} aria-label="Clear filter" className="inline-flex size-6 items-center justify-center rounded-full hover:bg-white">
              <X className="size-3.5" />
            </button>
          </span>
        )}
      </div>
      {(status || !!props.retryable) && (
        <p role="status" className="shrink-0 px-5 pb-2 text-[12px] text-app-ink3 md:px-6">
          {status}
          {!!props.retryable && props.onRetry && (
            <>
              {status && " "}
              <button type="button" onClick={props.onRetry} className="font-medium text-app-accent hover:underline"
                title="Sends their names and company domains to Hunter. Each lookup uses 1 request of the monthly limit; answers already saved are not requested again.">
                Retry {props.retryable} skipped
              </button>
            </>
          )}
        </p>
      )}
      {mobile ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <ul>
            {visible.map((c) => (
              <li key={c.id}>
                <button type="button" onClick={() => props.onSelect(c.id)}
                  className={cn("flex w-full items-center gap-3 pl-5 text-left active:bg-app-raised", props.selected === c.id && "bg-app-accent-soft")}>
                  <span className="flex min-h-16 min-w-0 flex-1 items-center gap-3 border-b border-app-line2 py-2 pr-5">
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-[16px] leading-6 text-app-ink">{c.name}</span>
                      <span className="truncate text-[13px] leading-[18px] text-app-ink3">{c.title} · {c.company}</span>
                      <PhoneEmail contact={c} />
                    </span>
                    <span className="shrink-0 text-[13px]"><FitWord fit={c.persona_fit} /></span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {visible.length === 0 && <p className="px-5 py-5 text-app-ink3">No people match.</p>}
        </div>
      ) : (
        <TableScroller label="People table">
          <PeopleTable contacts={visible} selected={props.selected} onSelect={props.onSelect} />
          {visible.length === 0 && <p className="px-6 py-5 text-app-ink3">No people match.</p>}
        </TableScroller>
      )}
      {mobile ? (
        <div className="shrink-0 px-4 pb-[max(12px,env(safe-area-inset-bottom))] pt-3">{export_(true)}</div>
      ) : visible.length > 0 && (
        <p className="shrink-0 px-5 py-2.5 text-[12px] text-app-ink3 md:px-6" title="Role fit is inferred from the job title and bio. Emails come from public sources. None are guessed.">
          Role fit inferred from titles · emails never guessed
        </p>
      )}
    </>
  );
}

/** A phone row's third line: the address and its status, or Unavailable and why. */
function PhoneEmail({ contact: c }: { contact: Contact }) {
  const why = missingReason(c);
  return (
    <span className="flex min-w-0 items-center gap-1.5 text-[13px] leading-[18px]">
      {c.email ? <span className="truncate text-app-ink2">{c.email}</span> : null}
      <span className="shrink-0"><EmailStatusText status={c.email ? c.email_status : "Unavailable"} /></span>
      {why && <span className={cn("truncate", c.hunter_skipped === "limit" ? "text-app-warn" : "text-app-ink3")}>· {why}</span>}
    </span>
  );
}
