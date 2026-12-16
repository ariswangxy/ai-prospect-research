"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, Check, Download, FileUp, List, ListFilter, Loader2, Plus, RotateCcw, Search, X } from "lucide-react";
import { api, type AppConfig, type ChatMessage, type Company, type ContactsJob, type ICP, type RunView } from "@/lib/api";
import { parseCsv, parseUrls } from "@/lib/input";
import { cn } from "@/lib/utils";
import { CompanyPanel } from "./company-panel";
import { Button, CompanyLogo, ErrorNote, btn, failureReason, field, sampleLabel } from "./parts";
import { ContactPanel } from "./people";
import { FindContacts, PeoplePane } from "./people-pane";
import { ProspectTable } from "./prospect-grid";

type Companies = { kind: "sample" | "urls"; urls: string[]; label: string };
type FitFilter = "All" | "High" | "Medium" | "Low" | "Needs review";
const FITS: FitFilter[] = ["All", "High", "Medium", "Low", "Needs review"];

const inProgress = (c: Company) => c.status === "queued" || c.status === "scraping" || c.status === "extracting";

function humanize(message: string) {
  if (/failed \(5\d\d\)|fetch/i.test(message)) return "Couldn’t reach the research service. Try again in a moment.";
  return message;
}

function setRunInUrl(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("run", id);
  else url.searchParams.delete("run");
  window.history.replaceState(null, "", url);
}

const slug = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 40) || "criterion";
const total = (icp: ICP) => icp.criteria.reduce((s, c) => s + (Number.isFinite(c.weight) ? c.weight : 0), 0);
const valid = (icp: ICP) => icp.criteria.length > 0 && total(icp) === 100 && icp.criteria.every((c) => c.label.trim());

export function ResearchApp() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [draft, setDraft] = useState("");
  const [asked, setAsked] = useState("");
  const [companies, setCompanies] = useState<Companies | null>(null);
  const [icp, setIcp] = useState<ICP | null>(null);
  const [run, setRun] = useState<RunView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatBusy, setChatBusy] = useState(false);
  const [agentFilter, setAgentFilter] = useState<{ label: string; domains: string[] } | null>(null);
  const [fit, setFit] = useState<FitFilter>("All");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState<"research" | "prospects">("research");
  const [retrying, setRetrying] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<{ domain: string; text: string } | null>(null);
  const [view, setView] = useState<"companies" | "people">("companies");
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [contact, setContact] = useState<string | null>(null);
  const [peopleFilter, setPeopleFilter] = useState<{ label: string; ids: string[] } | null>(null);
  const [contactsAt, setContactsAt] = useState<number | null>(null);

  const phase = !icp ? "start" : !run ? "criteria" : run.state !== "done" ? "running" : "results";

  const showRun = useCallback((view: RunView) => {
    setRun(view);
    setIcp(view.icp);
    setAsked(view.prompt);
    setMessages((m) => (m.length ? m : view.messages));
  }, []);

  useEffect(() => {
    api.config().then(setConfig).catch(() => setError("Couldn’t reach the research service. Refresh to try again."));
    const id = new URL(window.location.href).searchParams.get("run");
    if (id)
      api.getRun(id).then((view) => {
        setCompanies({ kind: "urls", urls: [], label: `${view.companies.length} companies` });
        showRun(view);
      }).catch(() => setRunInUrl(null));
  }, [showRun]);

  // Follow real progress while research (or a retry) is under way.
  const runId = run?.id;
  const polling = !!run && (run.state !== "done" || run.companies.some(inProgress) || run.contacts_job?.state === "running");
  useEffect(() => {
    if (!polling || !runId) return;
    const timer = setInterval(async () => {
      const view = await api.getRun(runId).catch(() => null);
      if (view) setRun(view);
    }, 1000);
    return () => clearInterval(timer);
  }, [polling, runId]);

  const thread = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    thread.current?.scrollTo({ top: thread.current.scrollHeight });
  }, [phase, messages.length, chatBusy, icp?.criteria.length]);

  const draftCriteria = async (text: string, list = companies) => {
    if (!list) return setError("Add companies to research first.");
    setBusy(true);
    setError(null);
    try {
      const result = await api.generateIcp(text, list.kind === "sample");
      setIcp(result.icp);
      setAsked(text);
      setDraft("");
    } catch (e) {
      setError(humanize((e as Error).message));
    } finally {
      setBusy(false);
    }
  };

  const sampleList = (): Companies | null =>
    config ? { kind: "sample", urls: [], label: `${config.demo.domains.length} sample companies` } : null;

  const trySample = () => {
    const sample = sampleList();
    if (!config || !sample) return;
    setCompanies(sample);
    draftCriteria(config.demo.prompt, sample);
  };

  const runResearch = async () => {
    if (!icp || !companies) return;
    setBusy(true);
    setError(null);
    try {
      const { run_id } = await api.startRun(asked, icp, companies.urls, companies.kind === "sample");
      setRunInUrl(run_id);
      setMessages([]);
      setAgentFilter(null);
      showRun(await api.getRun(run_id));
    } catch (e) {
      setError(humanize((e as Error).message));
    } finally {
      setBusy(false);
    }
  };

  const send = async (text: string) => {
    if (!run || chatBusy) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setChatBusy(true);
    try {
      const result = await api.chat(run.id, text);
      setMessages((m) => [...m, { role: "assistant", text: result.reply, actions: result.actions, mode: result.mode }]);
      for (const a of result.actions) {
        if (a.type === "filter") {
          setAgentFilter({ label: a.label, domains: a.domains });
          setFit("All");
          setQuery("");
        }
        if (a.type === "select") openCompany(a.domain);
        if (a.type === "export") window.location.assign(a.url);
        if (a.type === "contacts_started") {
          setContactsAt(messages.length + 2);
          setRun(await api.getRun(run.id));
        }
        if (a.type === "people_filter") {
          setPeopleFilter({ label: a.label, ids: a.ids });
          setView("people");
        }
      }
    } catch (e) {
      const reason = humanize((e as Error).message || "Something went wrong.");
      setMessages((m) => m.map((msg, i) => (i === m.length - 1 && msg.role === "user" ? { ...msg, failed: reason } : msg)));
    } finally {
      setChatBusy(false);
    }
  };

  const submit = (text: string) => {
    if (phase === "results") {
      setDraft("");
      return send(text);
    }
    if (phase === "running") return;
    // Before research, a new message refines the description and redrafts the criteria.
    draftCriteria(phase === "criteria" ? `${asked.replace(/[.\s]*$/, ".")} ${text}` : text);
  };

  const resend = (index: number) => {
    const text = messages[index]?.text;
    if (!text) return;
    setMessages((m) => m.filter((_, i) => i !== index));
    send(text);
  };

  const retryCompany = async (domain: string) => {
    if (!run) return;
    setRetrying(domain);
    setRetryError(null);
    try {
      await api.retry(run.id, domain);
      setRun(await api.getRun(run.id));
    } catch (e) {
      setRetryError({ domain, text: humanize((e as Error).message) });
    } finally {
      setRetrying(null);
    }
  };

  const openCompany = (domain: string | null) => {
    setContact(null);
    setSelected(domain);
  };
  const openContact = (id: string | null) => {
    setSelected(null);
    setContact(id);
  };

  const findContacts = async (persona: string, scope: "all" | "high" | "selected") => {
    if (!run) return;
    setRun(await api.findContacts(run.id, persona, scope, [...checked]));
    setContactsAt(messages.length);
  };

  const restart = () => {
    setRun(null);
    setIcp(null);
    setAsked("");
    setCompanies(null);
    setMessages([]);
    setAgentFilter(null);
    setFit("All");
    setQuery("");
    setSelected(null);
    setError(null);
    setRetryError(null);
    setTab("research");
    setView("companies");
    setChecked(new Set());
    setContact(null);
    setPeopleFilter(null);
    setContactsAt(null);
    setRunInUrl(null);
  };

  const selectedCompany = run?.companies.find((c) => c.domain === selected) ?? null;
  const selectedContact = run?.contacts.find((c) => c.id === contact) ?? null;
  const job = run?.contacts_job ?? null;
  const jobAt = contactsAt ?? messages.length;
  const contactsBlock = job && (
    <ContactsProgress key="contacts" job={job} onView={() => { setView("people"); setTab("prospects"); }} />
  );
  const researched = run?.companies.filter((c) => c.status !== "failed") ?? [];

  return (
    <div className="flex h-dvh flex-col bg-app-ground">
      <header className="flex h-11 shrink-0 items-center gap-3 border-b border-app-line px-4">
        <button type="button" onClick={restart} className="whitespace-nowrap rounded text-[13px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30">
          Prospect Research
        </button>
        <nav className="flex items-center gap-3 md:hidden" aria-label="View">
          {(["research", "prospects"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              aria-current={tab === t ? "page" : undefined}
              className={cn("h-11 border-b-2 text-[13px] capitalize", tab === t ? "border-app-ink text-app-ink" : "border-transparent text-app-ink3")}
            >
              {t}
              {t === "prospects" && researched.length > 0 && <span className="ml-1 text-app-ink3">{researched.length}</span>}
            </button>
          ))}
        </nav>
        <span className="flex-1" />
        {phase !== "start" && (
          <Button variant="ghost" onClick={restart} aria-label="New research">
            <Plus /> <span className="max-sm:hidden">New research</span>
          </Button>
        )}
      </header>

      <div className="flex min-h-0 flex-1">
        {/* ------------------------------------------------ conversation */}
        <section
          aria-label="Research"
          className={cn("flex min-h-0 w-full flex-col border-app-line md:w-[380px] md:shrink-0 md:border-r xl:w-[420px]", tab !== "research" && "max-md:hidden")}
        >
          <div ref={thread} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            {phase === "start" && !busy && (
              <div className="text-app-ink2">
                <p>Describe the companies you want to find and add their websites. I’ll draft qualification criteria from your description.</p>
                <button type="button" onClick={trySample} disabled={!config} className="mt-2 font-medium text-app-accent hover:underline disabled:opacity-50">
                  Try the sample
                </button>
              </div>
            )}

            {asked && <UserLine text={asked} note={companies?.label} />}

            {busy && phase === "start" && <Working text="Drafting criteria" />}

            {icp && (
              <div className="mt-4">
                <p className="text-app-ink">{phase === "criteria" ? "Criteria from your description. Adjust them, then run research." : "Criteria"}</p>
                {phase === "criteria" ? (
                  <CriteriaEditor icp={icp} onChange={setIcp} />
                ) : (
                  <p className="mt-1 text-[12px] leading-5 text-app-ink3">
                    {icp.criteria.map((c) => `${c.label} ${c.weight}`).join(" · ")}
                  </p>
                )}
                {phase === "criteria" && (
                  <Button variant="primary" className="mt-3" onClick={runResearch} disabled={busy || !valid(icp)}>
                    {busy && <Loader2 className="motion-safe:animate-spin" />}
                    Run research
                  </Button>
                )}
              </div>
            )}

            {run && (
              <div className="mt-4">
                {phase === "running" ? (
                  <Working text={`Researching ${run.companies.filter((c) => !inProgress(c)).length} of ${run.companies.length} companies`} />
                ) : (
                  <>
                    <p className="text-app-ink">{run.summary}</p>
                    {sampleLabel(run.source, run.researched_on) && (
                      <p className="mt-1 text-[12px] text-app-ink3">{sampleLabel(run.source, run.researched_on)}</p>
                    )}
                    <button type="button" onClick={() => setTab("prospects")} className="mt-1.5 font-medium text-app-accent hover:underline md:hidden">
                      View prospects
                    </button>
                  </>
                )}
              </div>
            )}

            {messages.map((m, i) => [
              i === jobAt ? contactsBlock : null,
              m.role === "user" ? (
                <UserLine key={i} text={m.text} failed={m.failed} onRetry={() => resend(i)} />
              ) : (
                <div key={i} className="mt-3">
                  <p className="whitespace-pre-wrap text-app-ink">{m.text}</p>
                  <Receipts actions={m.actions} run={run} onView={() => setTab("prospects")} />
                </div>
              ),
            ])}
            {jobAt >= messages.length && contactsBlock}
            {chatBusy && (
              <div className="mt-3">
                <Working text="Checking the research" />
              </div>
            )}

            {error && (
              <div className="mt-3">
                <ErrorNote text={error} onDismiss={() => setError(null)} />
              </div>
            )}
          </div>

          <Composer
            phase={phase}
            value={draft}
            onChange={setDraft}
            busy={busy || chatBusy}
            onSubmit={submit}
            companies={phase === "start" || phase === "criteria" ? companies : null}
            max={config?.max_companies ?? 20}
            onCompanies={setCompanies}
            onSample={() => {
              setCompanies(sampleList());
              if (!draft.trim() && config && phase === "start") setDraft(config.demo.prompt);
            }}
          />
        </section>

        {/* ------------------------------------------------ prospects */}
        <section aria-label="Prospects" className={cn("flex min-h-0 min-w-0 flex-1 flex-col", tab !== "prospects" && "max-md:hidden")}>
          {run && phase === "results" && (
            <div role="tablist" aria-label="Table" className="flex shrink-0 items-center gap-4 border-b border-app-line px-4">
              {(["companies", "people"] as const).map((v) => (
                <button
                  key={v}
                  role="tab"
                  type="button"
                  aria-selected={view === v}
                  onClick={() => setView(v)}
                  className={cn("-mb-px h-9 border-b-2 text-[13px] capitalize", view === v ? "border-app-ink text-app-ink" : "border-transparent text-app-ink3 hover:text-app-ink")}
                >
                  {v} <span className="text-app-ink3">{v === "companies" ? researched.length : run.contacts.length}</span>
                </button>
              ))}
            </div>
          )}
          {run && view === "people" && phase === "results" ? (
            <PeoplePane
              run={run}
              agentFilter={peopleFilter}
              clearAgentFilter={() => setPeopleFilter(null)}
              selected={contact}
              onSelect={(id) => openContact(contact === id ? null : id)}
              onFind={() => setView("companies")}
            />
          ) : run ? (
            <Prospects
              run={run}
              checked={checked}
              onCheck={(d, on) => setChecked((prev) => {
                const next = new Set(prev);
                if (on) next.add(d);
                else next.delete(d);
                return next;
              })}
              job={job}
              onFindContacts={findContacts}
              fit={fit}
              setFit={setFit}
              query={query}
              setQuery={setQuery}
              agentFilter={agentFilter}
              clearAgentFilter={() => setAgentFilter(null)}
              selected={selected}
              onSelect={(d) => openCompany(selected === d ? null : d)}
              onRetry={retryCompany}
              retrying={retrying}
              retryError={retryError}
            />
          ) : (
            <div className="flex flex-1 items-center justify-center px-6 text-app-ink3">
              {companies?.kind === "urls" ? `${companies.urls.length} companies ready to research.` : "Prospects appear here after research."}
            </div>
          )}
        </section>
      </div>

      {selectedContact && (
        <div className="fixed bottom-0 right-0 top-11 z-40 w-full md:w-[400px]">
          <ContactPanel key={selectedContact.id} contact={selectedContact} onClose={() => setContact(null)} />
        </div>
      )}
      {selectedCompany && (
        <div className="fixed bottom-0 right-0 top-11 z-40 w-full md:w-[400px]">
          <CompanyPanel
            key={selectedCompany.domain}
            company={selectedCompany}
            onClose={() => setSelected(null)}
            onRetry={() => retryCompany(selectedCompany.domain)}
            retrying={retrying === selectedCompany.domain}
            retryError={retryError?.domain === selectedCompany.domain ? retryError.text : null}
          />
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ thread */

function UserLine({ text, note, failed, onRetry }: { text: string; note?: string; failed?: string; onRetry?: () => void }) {
  return (
    <div className="mt-4 first:mt-0">
      <p className={cn("whitespace-pre-wrap font-medium text-app-ink", failed && "text-app-ink3")}>{text}</p>
      {note && <p className="mt-0.5 text-[12px] text-app-ink3">{note}</p>}
      {failed && (
        <p className="mt-1 flex flex-wrap items-center gap-x-1.5 text-[12px] text-app-bad" role="alert">
          Not sent. {failed}
          <button type="button" onClick={onRetry} className="inline-flex items-center gap-1 font-medium text-app-ink hover:underline">
            <RotateCcw className="size-3" /> Retry
          </button>
        </p>
      )}
    </div>
  );
}

function Working({ text }: { text: string }) {
  return (
    <p className="mt-3 inline-flex items-center gap-1.5 text-app-ink3" role="status">
      <Loader2 className="size-3.5 motion-safe:animate-spin" /> {text}
    </p>
  );
}

function Receipts({ actions, run, onView }: { actions?: ChatMessage["actions"]; run: RunView | null; onView: () => void }) {
  if (!actions?.length) return null;
  const name = (d: string) => run?.companies.find((c) => c.domain === d)?.name ?? d;
  return (
    <ul className="mt-1 flex flex-col gap-0.5 text-[12px] text-app-ink3">
      {actions.map((a, i) => (
        <li key={i} className="flex items-center gap-1.5">
          {a.type === "filter" || a.type === "people_filter" ? <ListFilter className="size-3" /> : <Check className="size-3" />}
          {a.type === "filter" && <>Filtered the table: {a.label}</>}
          {a.type === "people_filter" && <>Filtered people: {a.label}</>}
          {a.type === "contacts_started" && <>Started finding contacts</>}
          {a.type === "select" && <>Opened {name(a.domain)}</>}
          {a.type === "export" && <>Exported {a.count} {a.url.includes("contacts.csv") ? (a.count === 1 ? "contact" : "contacts") : a.count === 1 ? "company" : "companies"}</>}
          {(a.type === "filter" || a.type === "people_filter") && (
            <button type="button" onClick={onView} className="font-medium text-app-accent hover:underline md:hidden">
              View
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

function ContactsProgress({ job, onView }: { job: ContactsJob; onView: () => void }) {
  if (job.state === "running") {
    return (
      <ul className="mt-3 flex flex-col gap-0.5 text-app-ink3" role="status">
        {job.steps.filter((s) => s.state !== "pending").map((s) => (
          <li key={s.label} className="flex items-center gap-1.5">
            {s.state === "done" ? <Check className="size-3.5" /> : <Loader2 className="size-3.5 motion-safe:animate-spin" />}
            {s.label}
          </li>
        ))}
      </ul>
    );
  }
  return (
    <div className="mt-3">
      <p className="text-app-ink">{job.summary}</p>
      <button type="button" onClick={onView} className="mt-1 font-medium text-app-accent hover:underline">
        View people
      </button>
    </div>
  );
}

/* ---------------------------------------------------------------- criteria */

function CriteriaEditor({ icp, onChange }: { icp: ICP; onChange: (icp: ICP) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const sum = total(icp);
  const set = (id: string, patch: Partial<ICP["criteria"][number]>) =>
    onChange({ ...icp, criteria: icp.criteria.map((c) => (c.id === id ? { ...c, ...patch } : c)) });
  const add = () => {
    let id = slug("New criterion");
    for (let n = 2; icp.criteria.some((c) => c.id === id); n++) id = `new_criterion_${n}`;
    onChange({ ...icp, criteria: [...icp.criteria, { id, label: "New criterion", description: "", weight: Math.max(0, 100 - sum) }] });
    setOpen(id);
  };

  return (
    <div className="mt-2 border-y border-app-line">
      <ul>
        {icp.criteria.map((c) => (
          <li key={c.id} className="border-b border-app-line2 py-0.5 last:border-b-0">
            <div className="group flex items-center gap-1">
              <button
                type="button"
                onClick={() => setOpen(open === c.id ? null : c.id)}
                aria-expanded={open === c.id}
                aria-label={`Edit what confirms ${c.label}`}
                className="inline-flex size-6 shrink-0 items-center justify-center rounded text-app-ink3 hover:text-app-ink"
              >
                <Plus className={cn("size-3 transition-transform duration-150", open === c.id && "rotate-45")} />
              </button>
              <input aria-label="Criterion" value={c.label} onChange={(e) => set(c.id, { label: e.target.value })} className={cn(field, "-ml-1.5")} />
              <input
                type="number"
                min={0}
                max={100}
                inputMode="numeric"
                aria-label={`Weight for ${c.label}`}
                value={Number.isFinite(c.weight) ? c.weight : ""}
                onChange={(e) => set(c.id, { weight: e.target.value === "" ? NaN : Math.max(0, Math.min(100, Math.round(Number(e.target.value)))) })}
                className={cn(field, "w-12 shrink-0 text-right tabular-nums [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none")}
              />
              <button
                type="button"
                onClick={() => onChange({ ...icp, criteria: icp.criteria.filter((x) => x.id !== c.id) })}
                aria-label={`Remove ${c.label}`}
                className="inline-flex size-6 shrink-0 items-center justify-center rounded text-app-ink3 opacity-0 hover:text-app-bad focus-visible:opacity-100 group-hover:opacity-100 max-md:opacity-100"
              >
                <X className="size-3.5" />
              </button>
            </div>
            {open === c.id && (
              <textarea
                aria-label={`What confirms ${c.label}`}
                value={c.description}
                rows={2}
                placeholder="What on the website confirms this?"
                onChange={(e) => set(c.id, { description: e.target.value })}
                className={cn(field, "mb-1 ml-5 h-auto w-[calc(100%-2.75rem)] resize-none py-1 text-[12px] leading-[18px] text-app-ink2")}
              />
            )}
          </li>
        ))}
      </ul>
      <div className="flex items-center border-t border-app-line2 py-1">
        <button type="button" onClick={add} disabled={icp.criteria.length >= 6} className="inline-flex h-6 items-center gap-1 rounded px-1 text-[12px] text-app-ink3 hover:text-app-ink disabled:opacity-50">
          <Plus className="size-3" /> Add criterion
        </button>
        <span className="flex-1" />
        <span aria-live="polite" className={cn("pr-[30px] text-[12px] tabular-nums", sum === 100 ? "text-app-ink3" : "text-app-bad")}>
          {sum === 100 ? "Total 100" : `Total ${sum}, must be 100`}
        </span>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- composer */

function Composer(props: {
  phase: "start" | "criteria" | "running" | "results";
  value: string;
  onChange: (t: string) => void;
  busy: boolean;
  onSubmit: (t: string) => void;
  companies: Companies | null;
  max: number;
  onCompanies: (c: Companies | null) => void;
  onSample: () => void;
}) {
  const { phase, value, busy, companies } = props;
  const disabled = phase === "running";
  const canSend = !!value.trim() && !busy && !disabled;
  const placeholder = {
    start: "Describe your ideal customer…",
    criteria: "Refine the criteria…",
    running: "Researching…",
    results: "Ask about these prospects…",
  }[phase];
  const submit = () => canSend && props.onSubmit(value.trim());
  const addUrls = (urls: string[], source: string) => {
    if (!urls.length) return;
    const merged = Array.from(new Set([...(companies?.kind === "urls" ? companies.urls : []), ...urls])).slice(0, props.max);
    props.onCompanies({ kind: "urls", urls: merged, label: `${merged.length} ${merged.length === 1 ? "company" : "companies"} · ${source}` });
  };
  const adding = phase === "start" || phase === "criteria";

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className="shrink-0 border-t border-app-line px-3 py-3"
    >
      <div className="rounded-[6px] border border-app-line transition-colors focus-within:border-app-accent/50">
        <label htmlFor="composer" className="sr-only">Message</label>
        <textarea
          id="composer"
          rows={phase === "start" ? 3 : 1}
          value={value}
          disabled={disabled}
          onChange={(e) => props.onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={placeholder}
          className="field-sizing-content block max-h-40 min-h-[34px] w-full resize-none bg-transparent px-2.5 pt-2 text-[13px] leading-5 outline-none placeholder:text-app-ink3 disabled:cursor-not-allowed"
        />
        <div className="flex items-center gap-1.5 px-1.5 pb-1.5">
          {adding && <AddCompanies max={props.max} onAdd={addUrls} onSample={props.onSample} />}
          {adding && companies && (
            <span className="inline-flex min-w-0 items-center gap-1 text-[12px] text-app-ink3">
              <span className="truncate">{companies.label}</span>
              <button type="button" onClick={() => props.onCompanies(null)} aria-label="Remove companies" className="rounded p-0.5 hover:text-app-ink">
                <X className="size-3" />
              </button>
            </span>
          )}
          <span className="flex-1" />
          <button
            type="submit"
            disabled={!canSend}
            aria-label="Send"
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-[5px] bg-app-accent text-white transition-colors hover:bg-app-accent-hover disabled:bg-app-line2 disabled:text-app-ink3"
          >
            {busy ? <Loader2 className="size-3.5 motion-safe:animate-spin" /> : <ArrowUp className="size-3.5" />}
          </button>
        </div>
      </div>
    </form>
  );
}

function AddCompanies({ max, onAdd, onSample }: { max: number; onAdd: (urls: string[], source: string) => void; onSample: () => void }) {
  const [open, setOpen] = useState<false | "menu" | "paste">(false);
  const [text, setText] = useState("");
  const csv = useRef<HTMLInputElement>(null);
  const found = parseUrls(text).length;
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const item = "flex h-8 w-full items-center gap-2 rounded px-2 text-left text-[13px] text-app-ink hover:bg-app-line2 [&_svg]:size-3.5 [&_svg]:text-app-ink3";
  return (
    <div className="relative">
      <Button variant="ghost" className="px-1.5" onClick={() => setOpen(open ? false : "menu")} aria-expanded={!!open}>
        <Plus /> Add companies
      </Button>
      <input
        ref={csv}
        type="file"
        accept=".csv,text/csv"
        className="hidden"
        aria-label="Import CSV"
        onChange={async (e) => {
          const file = e.target.files?.[0];
          if (file) onAdd(parseCsv(await file.text()), file.name);
          e.target.value = "";
        }}
      />
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={() => setOpen(false)} aria-hidden />
          <div
            role="dialog"
            aria-label="Add companies"
            className="absolute bottom-[calc(100%+6px)] left-0 z-40 w-[300px] max-w-[calc(100vw-32px)] rounded-[6px] border border-app-line bg-app-surface p-1"
          >
            {open === "menu" ? (
              <>
                <button type="button" className={item} onClick={() => setOpen("paste")}>
                  <Plus /> Paste websites
                </button>
                <button
                  type="button"
                  className={item}
                  onClick={() => {
                    setOpen(false);
                    csv.current?.click();
                  }}
                >
                  <FileUp /> Import CSV
                </button>
                <button
                  type="button"
                  className={item}
                  onClick={() => {
                    setOpen(false);
                    onSample();
                  }}
                >
                  <List /> Use sample list
                </button>
              </>
            ) : (
              <div className="p-1.5">
                <textarea
                  autoFocus
                  aria-label="Company websites"
                  rows={5}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={"acmewealth.com\nexamplefinancial.com"}
                  className="block w-full resize-none rounded-[5px] border border-app-line px-2 py-1.5 font-app-mono text-[12px] leading-5 outline-none focus:border-app-accent/50"
                />
                <div className="mt-2 flex items-center gap-2">
                  <span className="flex-1 text-[12px] text-app-ink3">{found} found · up to {max}</span>
                  <Button
                    variant="primary"
                    disabled={!found}
                    onClick={() => {
                      onAdd(parseUrls(text), "pasted");
                      setText("");
                      setOpen(false);
                    }}
                  >
                    Add
                  </Button>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

/* --------------------------------------------------------------- prospects */

function Prospects(props: {
  run: RunView;
  checked: Set<string>;
  onCheck: (domain: string, on: boolean) => void;
  job: ContactsJob | null;
  onFindContacts: (persona: string, scope: "all" | "high" | "selected") => Promise<void>;
  fit: FitFilter;
  setFit: (f: FitFilter) => void;
  query: string;
  setQuery: (q: string) => void;
  agentFilter: { label: string; domains: string[] } | null;
  clearAgentFilter: () => void;
  selected: string | null;
  onSelect: (d: string) => void;
  onRetry: (d: string) => void;
  retrying: string | null;
  retryError: { domain: string; text: string } | null;
}) {
  const { run, fit, query, agentFilter } = props;
  const ok = run.companies.filter((c) => c.status !== "failed");
  const failed = run.companies.filter((c) => c.status === "failed");
  const q = query.trim().toLowerCase();
  const visible = ok.filter((c) => {
    if (agentFilter && !agentFilter.domains.includes(c.domain)) return false;
    if (fit !== "All" && c.fit !== fit) return false;
    if (q && ![c.name, c.domain, c.profile?.industry].some((v) => v?.toLowerCase().includes(q))) return false;
    return true;
  });
  const filtered = visible.length !== ok.length;
  const count = (f: FitFilter) => (f === "All" ? ok.length : ok.filter((c) => c.fit === f).length);

  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-app-line px-4 py-2">
        <label className="relative flex items-center">
          <Search className="pointer-events-none absolute left-2 size-3.5 text-app-ink3" />
          <span className="sr-only">Search companies</span>
          <input
            type="search"
            value={query}
            onChange={(e) => props.setQuery(e.target.value)}
            placeholder="Search"
            className="h-7 w-44 rounded-[5px] border border-app-line bg-transparent pl-7 pr-2 text-[13px] outline-none placeholder:text-app-ink3 focus:border-app-accent/50 max-sm:w-32"
          />
        </label>
        <div role="group" aria-label="Filter by fit" className="flex items-center gap-3 overflow-x-auto text-[13px]">
          {FITS.map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={fit === f}
              onClick={() => props.setFit(f)}
              className={cn("whitespace-nowrap rounded hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30", fit === f ? "text-app-ink" : "text-app-ink3")}
            >
              {f} <span className="text-app-ink3">{count(f)}</span>
            </button>
          ))}
        </div>
        {agentFilter && (
          <span className="inline-flex items-center gap-1 text-[13px] text-app-accent">
            {agentFilter.label}
            <button type="button" onClick={props.clearAgentFilter} aria-label="Clear filter" className="rounded p-0.5 hover:bg-app-accent-soft">
              <X className="size-3.5" />
            </button>
          </span>
        )}
        <span className="flex-1" />
        <FindContacts run={run} checked={props.checked} onFind={props.onFindContacts} />
        <a href={api.exportUrl(run.id, filtered ? visible.map((c) => c.domain) : undefined)} className={cn(btn.base, btn.ghost, "-mr-1.5")}>
          <Download /> Export
        </a>
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
        <ProspectTable
          companies={visible}
          criteria={run.icp.criteria}
          selected={props.selected}
          onSelect={props.onSelect}
          checked={props.checked}
          onCheck={props.onCheck}
          job={props.job}
        />
        {visible.length === 0 && ok.length > 0 && (
          <p className="px-4 py-4 text-app-ink3">
            No companies match.{" "}
            <button
              type="button"
              className="font-medium text-app-accent hover:underline"
              onClick={() => {
                props.setFit("All");
                props.setQuery("");
                props.clearAgentFilter();
              }}
            >
              Show all
            </button>
          </p>
        )}

        {failed.length > 0 && (
          <div className="sticky left-0 mt-6 max-w-[720px] px-4 pb-6">
            <h3 className="text-[12px] text-app-ink3">Couldn’t research</h3>
            <ul className="mt-1">
              {failed.map((c) => (
                <li key={c.domain} className="flex min-h-9 flex-wrap items-center gap-x-3 border-b border-app-line2 py-1">
                  <button type="button" onClick={() => props.onSelect(c.domain)} className="flex min-w-0 items-center gap-2 text-left hover:underline">
                    <CompanyLogo company={c} />
                    <span className="truncate">{c.domain}</span>
                  </button>
                  <span className="min-w-0 flex-1 truncate text-app-ink3">
                    {props.retryError?.domain === c.domain ? props.retryError.text : failureReason(c.error)}
                  </span>
                  <Button variant="ghost" onClick={() => props.onRetry(c.domain)} disabled={props.retrying === c.domain}>
                    {props.retrying === c.domain ? <Loader2 className="motion-safe:animate-spin" /> : <RotateCcw />}
                    Retry
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </>
  );
}
