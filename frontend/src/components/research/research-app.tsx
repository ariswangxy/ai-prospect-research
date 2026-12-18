"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, Check, Download, FileUp, List, ListFilter, Loader2, Plus, RotateCcw, Search, X } from "lucide-react";
import { AgentError, accessCode, api, type AgentState, type Target, type Allowance, type AppConfig, type RunStream, type ChatMessage, type Company, type ContactsJob, type ICP, type RunView, type SearchPlan } from "@/lib/api";
import { parseCsv, parseUrls } from "@/lib/input";
import { localReply, quickIntent } from "@/lib/intent";
import { cn } from "@/lib/utils";
import { CompanyPanel } from "./company-panel";
import { TableScroller } from "./data-table";
import { Button, CompanyLogo, Disclosure, ErrorNote, btn, failureReason, field, sampleLabel } from "./parts";
import { ContactPanel } from "./people";
import { FindContacts, PeoplePane } from "./people-pane";
import { ProspectTable, TableLegend } from "./prospect-grid";
import { LiveProgress, ResearchSummary, StepList, isResearchTurn, receipt } from "./agent-thread";
import { RichText } from "./rich-text";

type Companies = { kind: "sample" | "urls" | "discover"; urls: string[]; label: string };
type FitFilter = "All" | "High" | "Medium" | "Low" | "Needs review";
const FITS: FitFilter[] = ["All", "High", "Medium", "Low", "Needs review"];

const inProgress = (c: Company) => c.status === "queued" || c.status === "scraping" || c.status === "extracting" || !!c.refining;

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

function setSessionInUrl(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("session", id);
  else url.searchParams.delete("session");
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
  const [replying, setReplying] = useState(false); // a greeting is being answered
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
  const [plan, setPlan] = useState<{ id: string; plan: SearchPlan } | null>(null);
  // The conversation before research starts: the request, and any clarifying questions.
  const [intro, setIntro] = useState<ChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  // The research agent (POST /api/chat) holds the conversation for everything but the
  // cached sample: what the server knows, the turn in flight and its live steps.
  const [agentState, setAgentState] = useState<AgentState | null>(null);
  const [agentBusy, setAgentBusy] = useState(false);
  const [steps, setSteps] = useState<string[]>([]);
  const [applying, setApplying] = useState(false);
  // A contact search started with the Find contacts button while talking to the agent.
  const [buttonJob, setButtonJob] = useState(false);
  // Bumped to open the Find contacts dialog, or the criteria editor, from the thread or composer.
  const [findSignal, setFindSignal] = useState(0);
  const [editSignal, setEditSignal] = useState(0);
  const composerRef = useRef<HTMLTextAreaElement>(null);
  const agentMode = companies?.kind !== "sample" && run?.source !== "cached_demo";
  const talking = agentMode && (agentBusy || intro.some((m) => !m.local));

  const phase = talking
    ? (agentBusy || applying ? "running" : "results")
    : !icp ? "start" : !run ? "criteria" : run.state !== "done" ? "running" : "results";

  const showRun = useCallback((view: RunView) => {
    setRun(view);
    setIcp(view.icp);
    setAsked(view.prompt);
    setMessages((m) => (m.length ? m : view.messages));
  }, []);

  useEffect(() => {
    // The owner's access code can arrive as #access=CODE: kept in this browser, and
    // never sent to the server as part of the address.
    const codeFromLink = () => {
      const code = new URLSearchParams(window.location.hash.slice(1)).get("access");
      if (!code) return false;
      accessCode.set(code);
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      return true;
    };
    codeFromLink();
    const onHash = () => codeFromLink() && api.config().then(setConfig).catch(() => {});
    window.addEventListener("hashchange", onHash);
    api.config().then(setConfig).catch(() => setError("Couldn’t reach the research service. Refresh to try again."));
    const resume = new URL(window.location.href).searchParams.get("session");
    if (resume)
      api.getSession(resume).then((saved) => {
        setSessionId(saved.id);
        setAgentState(saved);
        setIntro(saved.messages.map(({ role, text }) => ({ role, text })));
        if (saved.icp) setIcp(saved.icp);
        if (saved.run) setRun(saved.run);
      }).catch(() => setSessionInUrl(null));
    const id = resume ? null : new URL(window.location.href).searchParams.get("run");
    if (id)
      api.getRun(id).then((view) => {
        setCompanies(view.discovery
          ? { kind: "discover", urls: [], label: "Companies: found on the web" }
          : { kind: "urls", urls: [], label: `${view.companies.length} companies` });
        showRun(view);
      }).catch(() => setRunInUrl(null));
    return () => window.removeEventListener("hashchange", onHash);
  }, [showRun]);

  // Progress arrives on the streaming request doing the work. Polling is the fallback:
  // after a reload, or if the stream goes quiet (dropped or buffered by a proxy).
  const streams = useRef(0);
  const lastStreamed = useRef(0);
  const onView = useCallback((view: RunView) => {
    lastStreamed.current = Date.now();
    setRun(view);
  }, []);
  const follow = useCallback((stream: RunStream) => {
    streams.current += 1;
    stream.done.catch(() => null).finally(() => {
      streams.current -= 1;
    });
    return stream.first;
  }, []);

  const runId = run?.id;
  const polling = !!run && (run.state !== "done" || run.companies.some(inProgress) || run.contacts_job?.state === "running");
  useEffect(() => {
    if (!polling || !runId) return;
    const timer = setInterval(async () => {
      if (streams.current > 0 && Date.now() - lastStreamed.current < 3000) return;
      const view = await api.getRun(runId).catch(() => null);
      if (view) setRun(view);
    }, 1000);
    return () => clearInterval(timer);
  }, [polling, runId]);

  const thread = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    thread.current?.scrollTo({ top: thread.current.scrollHeight });
  }, [phase, messages.length, intro.length, chatBusy, replying, icp?.criteria.length, steps.length]);

  // One message to the research agent: it researches, searches and scores on its own, and
  // the table fills as companies are researched. Rate limits and spending are the server's.
  const agentSend = async (text: string, retryIndex?: number) => {
    if (agentBusy) return;
    const urls = companies?.kind === "urls" ? companies.urls : [];
    const message = urls.length ? `${text}\n\nWebsites: ${urls.join(", ")}` : text;
    const before = retryIndex == null ? intro : intro.filter((_, i) => i !== retryIndex);
    setIntro([...before, { role: "user", text: message }]);
    setDraft("");
    setError(null);
    if (!config?.live) {
      const reason = config?.live_blocked ?? "Live research isn’t available right now. Try the sample.";
      setIntro([...before, { role: "user", text: message, failed: reason }]);
      return;
    }
    if (urls.length) setCompanies(null);
    const lines: string[] = [];
    setSteps([]);
    setAgentBusy(true);
    streams.current += 1;
    let session = sessionId;
    const contactsBefore = run?.contacts.length ?? 0;
    let contactsNow = contactsBefore;
    try {
      const reply = await api.agentChat(message, sessionId, {
        session: (id) => {
          session = id;
          setSessionId(id);
          setSessionInUrl(id);
        },
        progress: (line) => {
          lines.push(line);
          setSteps([...lines]);
        },
        run: (view) => {
          lastStreamed.current = Date.now();
          contactsNow = view.contacts.length;
          setRun(view);
        },
        state: (next) => {
          setAgentState(next);
          if (next.icp) setIcp(next.icp);
        },
      }, { selected: [...checked] });
      setIntro((m) => [...m, { role: "assistant", text: reply.text, steps: lines, usage: reply.casual ? undefined : reply.usage, local: reply.casual }]);
      if (contactsNow !== contactsBefore) setView("people"); // the agent found contacts: show them
    } catch (e) {
      const err = e instanceof AgentError ? e : new AgentError((e as Error).message);
      if (err.notSent) {
        setIntro((m) => m.map((x, i) => (i === m.length - 1 && x.role === "user" ? { ...x, failed: humanize(err.message) } : x)));
      } else {
        // The turn started: the server kept what it finished. Show it, and say what happened.
        if (lines.length) setIntro((m) => [...m, { role: "assistant", text: "", steps: lines }]);
        const saved = session ? await api.getSession(session).catch(() => null) : null;
        if (saved) {
          setAgentState(saved);
          if (saved.icp) setIcp(saved.icp);
          if (saved.run) setRun(saved.run);
        }
        const kept = saved?.run?.companies.length ? " Results so far are in the table." : "";
        // A limit (no credits, today's budget) won't clear by sending again: don't suggest it.
        const again = err.status === 429 ? "" : " Send your message again to continue.";
        setError(`${humanize(err.message)}${err.cutOff ? " The reply didn’t arrive." : ""}${kept}${again}`);
      }
    } finally {
      streams.current -= 1;
      setAgentBusy(false);
      setSteps([]);
    }
  };

  // Edited criteria apply without a confirmation step: new weights rescore the table,
  // changed criteria research the same companies again (one search).
  const applyCriteria = async (next: ICP) => {
    if (!sessionId) return;
    setApplying(true);
    setError(null);
    try {
      const stream = api.applyCriteria(sessionId, next, onView);
      streams.current += 1;
      try {
        await stream.done;
      } finally {
        streams.current -= 1;
      }
      setIcp(next);
      setAgentState((s) => (s ? { ...s, icp: next } : s));
    } catch (e) {
      setError(humanize((e as Error).message));
    } finally {
      setApplying(false);
    }
  };

  const draftCriteria = async (text: string, chosen = companies, shown = intro, session = sessionId) => {
    const history = shown.filter((m) => !m.local); // casual exchanges never reach the planner
    const awaiting = history.at(-1)?.role === "assistant";
    if (quickIntent(text, awaiting)) return setDraft(""); // greetings and noise: nothing happens
    // No websites added: find the companies on the web (needs the API key).
    let list = chosen;
    if (!list || list.kind === "discover") {
      if (!config?.live) return setError(config?.live_blocked ?? "Add company websites, or try the sample.");
      list = { kind: "discover", urls: [], label: `Companies: found on the web (up to ${config.max_discovered})` };
      setCompanies(list);
    }
    const discover = list.kind === "discover";
    const turns: ChatMessage[] = [...shown, { role: "user", text }];
    if (discover) setIntro(turns);
    setDraft("");
    setBusy(true);
    setError(null);
    try {
      const result = await api.generateIcp(text, list.kind === "sample", discover, discover ? history : [], session);
      if (result.session_id) setSessionId(result.session_id);
      if (result.action === "none") {
        setIntro(shown);
        return;
      }
      if (result.clarify) {
        setIntro([...turns, { role: "assistant", text: result.clarify }]);
        return;
      }
      if (!result.icp) return;
      setPlan(result.plan && result.plan_id ? { id: result.plan_id, plan: result.plan } : null);
      setIcp(result.icp);
      setAsked(result.prompt ?? text);
    } catch (e) {
      if (discover) setIntro(shown);
      setDraft(text);
      setError(humanize((e as Error).message));
    } finally {
      setBusy(false);
    }
  };

  // Keep the free allowance shown under the input current once each piece of work ends.
  const idle = !busy && !chatBusy && !retrying && phase !== "running" && run?.contacts_job?.state !== "running";
  const limited = !!config?.limits;
  useEffect(() => {
    if (idle && limited) api.config().then(setConfig).catch(() => {});
  }, [idle, limited]);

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
      const view = await follow(api.startRun(asked, icp, companies.urls, companies.kind === "sample",
        companies.kind === "discover" ? plan?.id : undefined, onView));
      setRunInUrl(view.id);
      setMessages([]);
      setAgentFilter(null);
      showRun(view);
    } catch (e) {
      setError(humanize((e as Error).message));
    } finally {
      setBusy(false);
    }
  };

  const send = async (text: string) => {
    if (!run || chatBusy) return;
    if (quickIntent(text)) return; // greetings and noise: keep the workspace exactly as it is
    setMessages((m) => [...m, { role: "user", text }]);
    setChatBusy(true);
    try {
      const result = await api.chat(run.id, text);
      if (result.intent === "greeting" || result.intent === "invalid") {
        setMessages((m) => m.slice(0, -1));
        return;
      }
      setMessages((m) => [...m, { role: "assistant", text: result.reply, actions: result.actions, mode: result.mode }]);
      for (const a of result.actions) {
        if (a.type === "filter") {
          setAgentFilter({ label: a.label, domains: a.domains });
          setFit("All");
          setQuery("");
        }
        if (a.type === "select") openCompany(a.domain);
        if (a.type === "export") window.location.assign(a.url);
        if (a.type === "new_research") {
          restart();
          draftCriteria(a.prompt, null, [], null);
          return;
        }
        if (a.type === "contacts_started") {
          setContactsAt(messages.length + 2);
          setRun(await api.getRun(run.id));
        }
        if (a.type === "find_contacts") {
          setContactsAt(messages.length + 2);
          follow(api.findContacts(run.id, a.persona, "selected", a.domains, onView,
            { perCompany: a.per_company, searchWeb: a.search_web }))
            .catch((e) => setError(humanize((e as Error).message)));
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
    // Greetings, thanks and noise get a short reply made here: nothing is sent or spent,
    // and the research on screen stays as it is.
    const last = intro.filter((m) => !m.local).at(-1);
    // With the agent, a short reply ("yes", "the second one") answers its question when it asked one.
    const lastAsked = last?.role === "assistant" && (!agentMode || last.text.trim().endsWith("?"));
    const casual = phase !== "running" && quickIntent(text, (phase !== "results" || agentMode) && lastAsked);
    if (casual) {
      setDraft("");
      const add = (m: ChatMessage) => (phase === "start" || agentMode ? setIntro((x) => [...x, m]) : setMessages((x) => [...x, m]));
      const after = agentMode ? !!run : phase === "results";
      add({ role: "user", text, local: true });
      const builtIn = () => add({ role: "assistant", text: localReply(text, casual, after), local: true });
      if (!config?.live) return builtIn(); // no access: answered here, nothing sent
      setReplying(true);
      api.smalltalk(text, after)
        .then((r) => (r.reply ? add({ role: "assistant", text: r.reply, local: true, mode: "agent" }) : builtIn()))
        .catch(builtIn)
        .finally(() => setReplying(false));
      return;
    }
    if (phase === "running") return;
    if (agentMode) return agentSend(text);
    if (phase === "results") {
      setDraft("");
      return send(text);
    }
    // Before research, a new message refines the description and redrafts the criteria.
    // When searching the web, the conversation so far travels with it instead.
    if (companies?.kind === "discover" || (!companies && phase === "start")) return draftCriteria(text);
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
      await follow(api.retry(run.id, domain, onView));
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

  // Another customer segment: its criteria and its own results table. Free, no AI.
  const [switching, setSwitching] = useState(false);
  const switchSegment = async (index: number) => {
    if (!sessionId || agentBusy || applying || switching || index === agentState?.segment) return;
    setSwitching(true);
    setError(null);
    try {
      const next = await api.switchSegment(sessionId, index);
      setAgentState(next);
      if (next.icp) setIcp(next.icp);
      setRun(next.run);
      setChecked(new Set());
      setSelected(null);
      setContact(null);
      setAgentFilter(null);
      setPeopleFilter(null);
      setView("companies");
    } catch (e) {
      setError(humanize((e as Error).message));
    } finally {
      setSwitching(false);
    }
  };
  const segments = agentMode ? agentState?.segments ?? [] : [];
  const openContact = (id: string | null) => {
    setSelected(null);
    setContact(id);
  };

  const findContacts = async (persona: string, scope: "all" | "high" | "selected") => {
    if (!run) return;
    const stream = api.findContacts(run.id, persona, scope, [...checked], onView, { searchWeb: agentMode });
    await follow(stream);
    setContactsAt(messages.length);
    if (!agentMode) return;
    // Talking to the agent: the outcome joins the conversation (the agent sees it in its next turn).
    setButtonJob(true);
    stream.done
      .then(() => api.getRun(run.id))
      .then((view) => {
        setRun(view);
        const summary = view.contacts_job?.summary;
        if (summary) setIntro((m) => [...m, { role: "assistant", text: summary, local: true }]);
        if (view.contacts.length) setView("people");
      })
      .catch((e) => setError(humanize((e as Error).message)))
      .finally(() => setButtonJob(false));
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
    setPlan(null);
    setIntro([]);
    setSessionId(null);
    setRunInUrl(null);
    setAgentState(null);
    setSteps([]);
    setSessionInUrl(null);
    setButtonJob(false);
  };

  const selectedCompany = run?.companies.find((c) => c.domain === selected) ?? null;
  const selectedContact = run?.contacts.find((c) => c.id === contact) ?? null;
  const job = run?.contacts_job ?? null;
  const jobAt = contactsAt ?? messages.length;
  const contactsBlock = job && (!agentMode || buttonJob) && (
    <ContactsProgress key="contacts" job={job} onView={() => { setView("people"); setTab("prospects"); }} />
  );
  const researched = run?.companies.filter((c) => c.status !== "failed") ?? [];
  const welcome = phase === "start" && !busy && intro.length === 0;
  // The latest research turn gets the structured summary (built from the table, no model call).
  const summaryAt = agentMode && run && !agentBusy
    ? intro.findLastIndex((m) => m.role === "assistant" && isResearchTurn(m.steps))
    : -1;
  const prefill = (text: string) => {
    setDraft(text);
    setTab("research");
    requestAnimationFrame(() => composerRef.current?.focus());
  };
  const nextSegment = segments.length > 1 ? segments[((agentState?.segment ?? 0) + 1) % segments.length] : null;
  const actions = talking && run && phase === "results" && agentState?.icp ? [
    {
      label: "Research another segment",
      title: nextSegment?.run_id ? `Switch to ${nextSegment.segment}` : "Fills in the request: sending it uses 1 search",
      onClick: () => nextSegment?.run_id
        ? switchSegment(segments.indexOf(nextSegment))
        : prefill(nextSegment ? `Search ${nextSegment.segment}` : "Suggest another customer segment to research"),
    },
    { label: "Edit criteria", title: "Change the criteria or their weights", onClick: () => setEditSignal((n) => n + 1) },
  ] : [];
  const tableTabs = run && phase === "results" ? (
    <div role="tablist" aria-label="Table" className="flex shrink-0 items-center gap-0.5 rounded-[6px] bg-app-line2 p-0.5">
      {(["companies", "people"] as const).map((v) => (
        <button
          key={v}
          role="tab"
          type="button"
          aria-selected={view === v}
          onClick={() => setView(v)}
          className={cn(
            "h-6 rounded-[5px] px-2 text-[12px] capitalize transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30",
            view === v ? "bg-app-surface font-medium text-app-ink shadow-[0_0_0_1px_var(--color-app-line)]" : "text-app-ink3 hover:text-app-ink",
          )}
        >
          {v} <span className="font-normal text-app-ink3">{v === "companies" ? researched.length : run.contacts.length}</span>
        </button>
      ))}
    </div>
  ) : null;
  const composer = (
    <Composer
      inputRef={composerRef}
      phase={phase}
      value={draft}
      onChange={setDraft}
      busy={busy || chatBusy || replying}
      onSubmit={submit}
      companies={phase === "start" || phase === "criteria" ? companies : null}
      max={config?.max_companies ?? 20}
      onCompanies={setCompanies}
      note={config?.limits && phase !== "running" && !welcome ? allowanceNote(config.limits) : null}
      placeholder={welcome ? "Enter a company name or website..." : talking ? (agentBusy ? "Researching…" : applying ? "Applying criteria…" : run ? "Ask a follow-up or refine your search..." : "Reply…") : undefined}
      actions={actions}
      bare={welcome}
      onSample={() => {
        setCompanies(sampleList());
        if (!draft.trim() && config && phase === "start") setDraft(config.demo.prompt);
      }}
    />
  );

  return (
    <div className="flex h-dvh flex-col bg-app-ground">
      <header className="flex h-12 shrink-0 items-center gap-3 overflow-hidden border-b border-app-line px-4 max-[360px]:gap-2.5 max-[360px]:px-3">
        <button type="button" onClick={restart} className="inline-flex items-center gap-2 whitespace-nowrap rounded text-[13px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30">
          <span aria-hidden className="size-4 rounded-[4px] bg-app-accent max-[360px]:hidden" />
          Prospect Research
        </button>
        <nav className="flex items-center gap-3 md:hidden" aria-label="View">
          {(["research", "prospects"] as const).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              aria-current={tab === t ? "page" : undefined}
              className={cn("h-12 border-b-2 text-[13px] capitalize", tab === t ? "border-app-ink text-app-ink" : "border-transparent text-app-ink3")}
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
          className={cn("flex min-h-0 w-full flex-col border-app-line md:w-[400px] md:shrink-0 md:border-r xl:w-[420px]", tab !== "research" && "max-md:hidden")}
        >
          <div ref={thread} className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
            {welcome && (
              <div className="flex min-h-full flex-col justify-center py-6">
                <h1 className="text-[22px] font-semibold leading-7 tracking-[-0.01em] text-app-ink">What’s your company’s name or website?</h1>
                <p className="mt-2 leading-5 text-app-ink2">
                  I’ll research your business, identify potential customers, and help you find the right people to contact.
                </p>
                <div className="mt-5 -mx-3">{composer}</div>
                <p className="mt-1 text-[12px] leading-[18px] text-app-ink3">
                  Or describe who you sell to, e.g. “We sell routing software to regional freight carriers.”
                </p>
                {config?.access_required && (
                  <p className="mt-2 text-[12px] text-app-ink3">Live research is private and needs an access code.</p>
                )}
                {config && !config.access_required && !config.live && (
                  <p className="mt-2 text-[12px] text-app-ink3">{config.live_blocked ?? "Live research isn’t available right now."}</p>
                )}
                {config?.access_required && <AccessCode onChange={() => api.config().then(setConfig)} />}
                <div className="mt-6 flex items-center gap-3 border-t border-app-line2 pt-4">
                  <p className="min-w-0 flex-1 text-[12px] leading-[18px] text-app-ink3">
                    Not ready to type? Explore a sample: estate-planning software → advisory firms.
                  </p>
                  <Button onClick={trySample} disabled={!config}>View sample</Button>
                </div>
              </div>
            )}

            {intro.map((m, i) =>
              m.role === "user" ? (
                <UserLine key={`intro-${i}`} text={m.text} failed={m.failed} onRetry={() => agentSend(m.text, i)}
                  note={!agentMode && i === intro.findIndex((x) => x.role === "user" && !x.local) ? companies?.label : undefined} />
              ) : (
                i === summaryAt && run ? (
                  <ResearchSummary key={`intro-${i}`} run={run} state={agentState} lines={m.steps ?? []} usage={m.usage} reply={m.text}
                    onFindContacts={() => { setView("companies"); setTab("prospects"); setFindSignal((n) => n + 1); }}
                    onFindMore={() => prefill(`Find more ${agentState?.target?.segment ?? "companies like these"}`)} />
                ) : (
                  <div key={`intro-${i}`} className="mt-3">
                    {m.text && <RichText text={m.text} className="text-app-ink" />}
                    {m.steps && m.steps.length > 0 && <StepList lines={m.steps} className="mt-2" />}
                    {m.usage && <p className="mt-1 text-[12px] tabular-nums text-app-ink3">{receipt(m.usage)}</p>}
                  </div>
                )
              ),
            )}
            {agentBusy && <LiveProgress lines={steps} run={run} state={agentState} />}
            {agentMode && agentState?.icp && (
              <AgentCriteria key={run?.id ?? "criteria"} state={agentState} icp={agentState.icp} run={run} applying={applying || agentBusy}
                live={!!config?.live} onApply={applyCriteria} editSignal={editSignal} />
            )}
            {/* The request itself, unless the conversation above already shows it (web search mode). */}
            {asked && !intro.some((m) => m.role === "user" && !m.local) && <UserLine text={asked} note={companies?.label} />}

            {busy && phase === "start" && (
              <Working text={intro.filter((m) => !m.local).length > 1 ? "Thinking" : "Drafting criteria"} />
            )}

            {icp && !agentMode && (
              <div className="mt-4">
                <p className="text-app-ink">{phase === "criteria" ? "Criteria from your description. Adjust them, then run research." : "Criteria"}</p>
                {phase === "criteria" ? (
                  <CriteriaEditor icp={icp} onChange={setIcp} />
                ) : (
                  <p className="mt-1 text-[12px] leading-5 text-app-ink3">
                    {icp.criteria.map((c) => `${c.label} ${c.weight}`).join(" · ")}
                  </p>
                )}
                {(plan?.plan ?? run?.discovery?.plan) && <PlanLine plan={(plan?.plan ?? run?.discovery?.plan)!} />}
                {phase === "criteria" && (
                  <Button variant="primary" className="mt-3" onClick={runResearch} disabled={busy || !valid(icp)}>
                    {busy && <Loader2 className="motion-safe:animate-spin" />}
                    Run research
                  </Button>
                )}
              </div>
            )}

            {run && !agentMode && (
              <div className="mt-4">
                {phase === "running" && run.discovery ? (
                  <DiscoveryProgress run={run} />
                ) : phase === "running" ? (
                  <Working text={`Researching ${run.companies.filter((c) => !inProgress(c)).length} of ${run.companies.length} companies`} />
                ) : (
                  <>
                    {run.discovery?.error && <p className="text-app-bad">{run.discovery.error}</p>}
                    {run.discovery && <DiscoveryProgress run={run} />}
                    <p className={cn("text-app-ink", run.discovery && "mt-2")}>{run.summary}</p>
                    {sampleLabel(run.source, run.researched_on) && (
                      <p className="mt-1 text-[12px] text-app-ink3">{sampleLabel(run.source, run.researched_on)}</p>
                    )}
                    {run.source !== "cached_demo" && <UsageLine run={run} />}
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
                  <RichText text={m.text} className="text-app-ink" />
                  <Receipts actions={m.actions} run={run} onView={() => setTab("prospects")} />
                </div>
              ),
            ])}
            {jobAt >= messages.length && contactsBlock}
            {(chatBusy || replying) && (
              <div className="mt-3">
                <Working text={replying ? "Replying" : "Checking the research"} />
              </div>
            )}

            {error && (
              <div className="mt-3">
                <ErrorNote text={error} onDismiss={() => setError(null)} />
              </div>
            )}
          </div>

          {!welcome && composer}
        </section>

        {/* ------------------------------------------------ prospects */}
        <section aria-label="Prospects" className={cn("flex min-h-0 min-w-0 flex-1 flex-col", tab !== "prospects" && "max-md:hidden")}>
          {segments.length > 1 && (
            <SegmentTabs segments={segments} active={agentState?.segment ?? 0} disabled={agentBusy || applying || switching}
              onSelect={switchSegment} />
          )}
          {run && view === "people" && phase === "results" ? (
            <PeoplePane
              run={run}
              agentFilter={peopleFilter}
              clearAgentFilter={() => setPeopleFilter(null)}
              selected={contact}
              onSelect={(id) => openContact(contact === id ? null : id)}
              onFind={() => setView("companies")}
              lead={tableTabs}
            />
          ) : run && !(agentBusy && run.companies.length === 0) ? (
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
              suggestedRoles={agentMode ? agentState?.buyer_roles : undefined}
              findSignal={findSignal}
              researching={agentBusy || applying}
              lead={tableTabs}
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
            <div className="flex flex-1 items-center justify-center px-6 text-center text-app-ink3">
              {!agentBusy && segments.length > 1 && agentState?.target ? (
                <div className="max-w-sm text-[13px] leading-5">
                  <p>“{agentState.target.segment}” hasn’t been searched yet.</p>
                  {agentState.icp && <p className="mt-1 text-[12px]">Criteria: {agentState.icp.criteria.map((c) => `${c.label} ${c.weight}`).join(" · ")}</p>}
                  <Button className="mt-3" onClick={() => prefill(`Search ${agentState.target!.segment}`)} title="Fills in the request: sending it uses 1 search">
                    Search this segment
                  </Button>
                </div>
              ) : companies?.kind === "urls" ? (
                `${companies.urls.length} companies ready to research.`
              ) : (
                <ResearchProgress lines={steps} run={run} active={agentBusy}
                  target={agentBusy ? agentState?.target?.segment : undefined} icp={agentBusy ? agentState?.icp : undefined} />
              )}
            </div>
          )}
        </section>
      </div>

      {selectedContact && (
        <div className="fixed bottom-0 right-0 top-12 z-40 w-full md:w-[400px]">
          <ContactPanel key={selectedContact.id} contact={selectedContact} onClose={() => setContact(null)} />
        </div>
      )}
      {selectedCompany && (
        <div className="fixed bottom-0 right-0 top-12 z-40 w-full md:w-[400px]">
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

/* ------------------------------------------------------------- progress */

// The stages of a research turn, and the progress lines (from the server's tools) that start each.
const STAGES: { label: string; starts: RegExp | null }[] = [
  { label: "Researching your business", starts: null },
  { label: "Identifying your customers", starts: /^(Profiled |Using the saved profile)/ },
  { label: "Finding companies", starts: /^(Looking for |Chose \d+ customer segments|Searching the web for |Checking \d+ candidate)/ },
  { label: "Evaluating prospects", starts: /^(Researching \d+ compan|Researched |Following up)/ },
];

/** The empty results pane: what research will do, and while it runs, how far it has got. */
function ResearchProgress({ lines, run, active, target, icp }: {
  lines: string[]; run: RunView | null; active: boolean; target?: string; icp?: ICP | null;
}) {
  const at = active
    ? STAGES.reduce((found, st, i) => (st.starts && lines.some((l) => st.starts!.test(l)) ? i : found), 0)
    : -1;
  const total = run?.companies.length ?? 0;
  const researched = run?.companies.filter((c) => c.status === "done" || c.status === "failed").length ?? 0;
  const detail = (i: number) => {
    if (i !== at) return null;
    if (i >= 2 && total) return i === 3 ? `${researched} of ${total} researched` : `${total} found so far`;
    return lines.at(-1) ?? null;
  };
  if (!active) return <EmptyDatabase />;
  return (
    <div className="w-full max-w-xs text-left" aria-live="polite">
      {/* The segment and criteria, as soon as the agent sets them: the search runs on these. */}
      {target && icp && (
        <div className="mb-4">
          <p className="text-[13px] text-app-ink">{target}</p>
          <p className="mt-0.5 text-[12px] leading-[18px] text-app-ink3">{icp.criteria.map((c) => `${c.label} ${c.weight}`).join(" · ")}</p>
        </div>
      )}
      <ol className="flex flex-col gap-2.5">
        {STAGES.map((st, i) => {
          const done = active && i < at;
          const now = i === at;
          return (
            <li key={st.label} className="flex gap-2.5">
              <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                {done ? (
                  <Check className="size-3.5 text-app-ok" strokeWidth={2.5} aria-label="Done" />
                ) : now ? (
                  <Loader2 className="size-3.5 text-app-accent motion-safe:animate-spin" aria-label="In progress" />
                ) : (
                  <span className="text-[11px] text-app-ink3">{i + 1}</span>
                )}
              </span>
              <span className="min-w-0">
                <span className={cn("block text-[13px]", now ? "text-app-ink" : done ? "text-app-ink2" : "text-app-ink3")}>{st.label}</span>
                {detail(i) && <span className="block truncate text-[12px] text-app-ink3">{detail(i)}</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** Before any research: what the table will hold, shown as a faint outline of it. */
function EmptyDatabase() {
  const cols = ["Company", "Fit", "Score", "Coverage", "Criteria"];
  return (
    <div className="flex w-full max-w-[560px] flex-col items-center text-left">
      <div aria-hidden className="w-full overflow-hidden rounded-[6px] border border-app-line2">
        <div className="grid grid-cols-[2fr_1fr_1fr_1fr_1.4fr] gap-3 border-b border-app-line2 px-3 py-2 text-[12px] text-[#a3a3a3]">
          {cols.map((c) => <span key={c}>{c}</span>)}
        </div>
        {[0.9, 0.7, 0.8].map((w, i) => (
          <div key={i} className="grid grid-cols-[2fr_1fr_1fr_1fr_1.4fr] items-center gap-3 border-b border-app-line2 px-3 py-3 last:border-b-0">
            <span className="h-2 rounded-full bg-app-line2" style={{ width: `${w * 100}%` }} />
            <span className="h-2 w-10 rounded-full bg-app-line2" />
            <span className="h-2 w-6 rounded-full bg-app-line2" />
            <span className="h-2 w-12 rounded-full bg-app-line2" />
            <span className="h-2 w-16 rounded-full bg-app-line2" />
          </div>
        ))}
      </div>
      <h2 className="mt-8 text-[15px] font-semibold text-app-ink">Your prospect database</h2>
      <p className="mt-1 max-w-sm text-center text-[13px] leading-5 text-app-ink3">
        Companies that match your ideal customer appear here, scored against your criteria with evidence from their websites.
      </p>
      <ol className="mt-5 flex flex-wrap justify-center gap-x-6 gap-y-2 text-[13px] text-app-ink2">
        {["Research your business", "Find and score companies", "Find the right people"].map((t, i) => (
          <li key={t} className="flex items-center gap-2">
            <span className="flex size-5 items-center justify-center rounded-full border border-app-line text-[11px] text-app-ink3">{i + 1}</span>
            {t}
          </li>
        ))}
      </ol>
    </div>
  );
}

/* ------------------------------------------------------------------ thread */

function UserLine({ text, note, failed, onRetry }: { text: string; note?: string; failed?: string; onRetry?: () => void }) {
  return (
    <div className="mt-5 flex flex-col items-end first:mt-0">
      <p className={cn("max-w-[85%] whitespace-pre-wrap break-words rounded-[10px] bg-[#f3f3f4] px-3 py-2 text-app-ink", failed && "text-app-ink3")}>{text}</p>
      {note && <p className="mt-1 text-[12px] text-app-ink3">{note}</p>}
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

function AccessCode({ onChange }: { onChange: () => Promise<unknown> }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [state, setState] = useState<"idle" | "checking" | "wrong">(accessCode.get() ? "wrong" : "idle");
  if (!open) {
    return (
      <p className="mt-2 text-[12px] text-app-ink3">
        {state === "wrong" && "That access code didn’t work. "}
        <button type="button" onClick={() => setOpen(true)} className="font-medium text-app-ink2 hover:text-app-ink hover:underline">
          Have an access code?
        </button>
      </p>
    );
  }
  return (
    <form
      className="mt-2 flex items-center gap-1.5"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!value.trim()) return;
        setState("checking");
        accessCode.set(value);
        await onChange();
        setState("wrong"); // still shown only if the code didn't unlock live research
        setOpen(false);
      }}
    >
      <label htmlFor="access-code" className="sr-only">Access code</label>
      <input
        id="access-code"
        type="password"
        autoComplete="off"
        autoFocus
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Access code"
        className={cn(field, "h-7 w-40 text-[12px]")}
      />
      <Button type="submit" disabled={state === "checking" || !value.trim()}>
        {state === "checking" && <Loader2 className="motion-safe:animate-spin" />}
        Unlock
      </Button>
    </form>
  );
}

function PlanLine({ plan }: { plan: SearchPlan }) {
  return (
    <p className="mt-2 text-[12px] leading-5 text-app-ink3">
      Looking for {plan.count} {plan.segment}
      {plan.target_roles.length > 0 && <> · contacts: {plan.target_roles.join(", ")}</>}
    </p>
  );
}

function DiscoveryProgress({ run }: { run: RunView }) {
  const d = run.discovery!;
  const done = run.companies.filter((c) => !inProgress(c)).length;
  const rejected = d.candidates.filter((c) => c.result !== "Verified");
  return (
    <div>
      <ul className="flex flex-col gap-0.5 text-app-ink3" role={run.state === "done" ? undefined : "status"}>
        {d.steps.filter((s) => s.state !== "pending").map((s, i) => (
          <li key={s.label} className={cn("flex items-center gap-1.5", s.state === "failed" && "text-app-bad")}>
            {s.state === "active" ? <Loader2 className="size-3.5 motion-safe:animate-spin" /> : s.state === "failed" ? <X className="size-3.5" /> : <Check className="size-3.5" />}
            {s.label}
            {i === 2 && s.state === "active" && run.companies.length > 0 && <> ({done} of {run.companies.length})</>}
            {s.seconds != null && <span className="tabular-nums">· {s.seconds}s</span>}
          </li>
        ))}
      </ul>
      {rejected.length > 0 && run.state === "done" && (
        <details className="mt-1 text-[12px] text-app-ink3">
          <summary className="cursor-pointer hover:text-app-ink">{rejected.length} search {rejected.length === 1 ? "result" : "results"} not used</summary>
          <ul className="mt-1 flex flex-col gap-0.5">
            {rejected.map((c, i) => <li key={i}>{c.name}: {c.result}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}

function UsageLine({ run }: { run: RunView }) {
  const t = run.costs.total;
  const tokens = (t.input_tokens ?? 0) + (t.output_tokens ?? 0);
  const parts = [
    `${t.calls ?? 0} AI calls`,
    t.web_searches ? `${t.web_searches} web ${t.web_searches === 1 ? "search" : "searches"}` : null,
    `${tokens.toLocaleString()} tokens`,
    `$${(t.cost_usd ?? 0).toFixed(4)}`,
    run.costs.seconds != null ? `${Math.round(run.costs.seconds)}s` : null,
  ].filter(Boolean);
  return (
    <details className="mt-1 text-[12px] text-app-ink3">
      <summary className="cursor-pointer tabular-nums hover:text-app-ink">{parts.join(" · ")}</summary>
      <table className="mt-1 tabular-nums">
        <tbody>
          {Object.entries(run.costs.parts).map(([name, p]) => (
            <tr key={name}>
              <td className="pr-3">{name}</td>
              <td className="pr-3 text-right">{p.calls ?? 0} {p.calls === 1 ? "call" : "calls"}</td>
              <td className="pr-3 text-right">{p.web_searches ? `${p.web_searches} ${p.web_searches === 1 ? "search" : "searches"}` : ""}</td>
              <td className="pr-3 text-right">{((p.input_tokens ?? 0) + (p.output_tokens ?? 0)).toLocaleString()} tokens</td>
              <td className="text-right">${(p.cost_usd ?? 0).toFixed(4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1">Estimated from token counts and list prices.</p>
    </details>
  );
}

/** The customer segments the agent proposed: one results table each. */
function SegmentTabs({ segments, active, disabled, onSelect }: {
  segments: (Target & { run_id: string | null })[]; active: number; disabled: boolean; onSelect: (index: number) => void;
}) {
  return (
    <div role="tablist" aria-label="Customer segments" className="flex shrink-0 flex-wrap gap-x-6 border-b border-app-line px-4">
      {segments.map((g, i) => (
        <button
          key={g.segment}
          role="tab"
          type="button"
          aria-selected={i === active}
          disabled={disabled}
          onClick={() => onSelect(i)}
          className={cn(
            "-mb-px flex min-w-0 max-w-full items-baseline gap-2 border-b-2 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 disabled:opacity-60",
            i === active ? "border-app-ink" : "border-transparent hover:border-app-line",
          )}
        >
          <span className={cn("truncate text-[13px]", i === active ? "font-medium text-app-ink" : "text-app-ink2")}>{g.segment}</span>
          <span className="shrink-0 truncate text-[12px] text-app-ink3">
            {g.run_id ? g.offering ?? "" : "Not searched"}
          </span>
        </button>
      ))}
    </div>
  );
}

/** What the agent is looking for and the criteria in use, behind a disclosure. Editing applies
 * straight away: new weights rescore the table, changed criteria research the same companies again. */
function AgentCriteria({ state, icp, run, applying, live, onApply, editSignal }: {
  state: AgentState; icp: ICP; run: RunView | null; applying: boolean; live: boolean; onApply: (icp: ICP) => void; editSignal: number;
}) {
  const [draft, setDraft] = useState<ICP | null>(null);
  const [open, setOpen] = useState(false);
  const lastSignal = useRef(editSignal);
  useEffect(() => {
    if (editSignal === lastSignal.current) return;
    lastSignal.current = editSignal;
    setOpen(true);
    setDraft(icp);
  }, [editSignal, icp]);
  const sameQuestions = (a: ICP, b: ICP) =>
    a.criteria.length === b.criteria.length &&
    a.criteria.every((c, i) => c.id === b.criteria[i].id && c.label === b.criteria[i].label && c.description === b.criteria[i].description);
  const changed = !!draft && JSON.stringify(draft.criteria) !== JSON.stringify(icp.criteria);
  const rescore = !!draft && sameQuestions(draft, icp);
  const n = run?.companies.length ?? 0;
  const meta = [state.target?.segment, `${icp.criteria.length} ${icp.criteria.length === 1 ? "criterion" : "criteria"}`].filter(Boolean).join(" · ");
  return (
    <Disclosure className="mt-3" title="Research criteria" meta={meta} open={open} onToggle={setOpen}>
      <div className="text-[12px] leading-5 text-app-ink3">
        {state.target && (
          <p>
            Looking for {state.target.segment}{state.target.location ? ` in ${state.target.location}` : ""}
            {state.seller && <> · selling for {state.seller.company}</>}
          </p>
        )}
        {state.target?.offering && <p>Offering: {state.target.offering}</p>}
        {state.assumptions.length > 0 && <p>Assuming: {state.assumptions.join("; ")}</p>}
        {!!state.buyer_roles?.length && <p>Who to contact: {state.buyer_roles.join(", ")}</p>}
      </div>
      {draft ? (
        <>
          <CriteriaEditor icp={draft} onChange={setDraft} />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button variant="primary" disabled={!changed || !valid(draft) || applying || !run || (!rescore && !live)}
              onClick={() => { onApply(draft); setDraft(null); }}>
              {rescore ? "Rescore" : `Research ${n} ${n === 1 ? "company" : "companies"} again`}
            </Button>
            <Button variant="ghost" onClick={() => setDraft(null)}>Cancel</Button>
            <span className="text-[12px] text-app-ink3">
              {rescore ? "Same criteria, new weights: free." : "Changed criteria: counts as 1 search."}
            </span>
          </div>
        </>
      ) : (
        <>
          <ul className="mt-2 flex flex-col gap-1 text-[12px] leading-[18px]">
            {icp.criteria.map((c) => (
              <li key={c.id} className="flex gap-2">
                <span className="min-w-0 flex-1 text-app-ink2">
                  {c.label}{c.required && <span className="text-app-warn" aria-label="required"> *</span>}
                </span>
                <span className="shrink-0 tabular-nums text-app-ink3">{c.weight}</span>
              </li>
            ))}
          </ul>
          {run && (
            <button type="button" onClick={() => setDraft(icp)} disabled={applying}
              className="mt-2 text-[12px] font-medium text-app-accent hover:underline disabled:opacity-50">
              {applying ? "Applying…" : "Edit"}
            </button>
          )}
        </>
      )}
    </Disclosure>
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
          {(a.type === "contacts_started" || a.type === "find_contacts") && <>Started finding contacts</>}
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

function Composer({ inputRef, ...props }: {
  phase: "start" | "criteria" | "running" | "results";
  value: string;
  onChange: (t: string) => void;
  busy: boolean;
  onSubmit: (t: string) => void;
  companies: Companies | null;
  max: number;
  onCompanies: (c: Companies | null) => void;
  onSample: () => void;
  note?: string | null;
  placeholder?: string;
  /** Quick actions under the input once there are results. They act only when clicked. */
  actions?: { label: string; title: string; onClick: () => void }[];
  /** No top border or padding: shown inline on the welcome screen. */
  bare?: boolean;
  inputRef?: React.Ref<HTMLTextAreaElement>;
}) {
  const { phase, value, busy, companies } = props;
  const disabled = phase === "running";
  const canSend = !!value.trim() && !busy && !disabled;
  const placeholder = props.placeholder ?? {
    start: "Enter a company name or website...",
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
      className={cn("shrink-0 px-3", props.bare ? "py-0" : "border-t border-app-line py-3")}
    >
      {!!props.actions?.length && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {props.actions.map((a) => (
            <button key={a.label} type="button" onClick={a.onClick} title={a.title}
              className="h-6 rounded-[5px] border border-app-line px-2 text-[12px] text-app-ink2 transition-colors hover:border-[#d4d4d4] hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30">
              {a.label}
            </button>
          ))}
        </div>
      )}
      <div className="rounded-[8px] border border-app-line bg-app-surface transition-colors focus-within:border-app-accent/50">
        <label htmlFor="composer" className="sr-only">Message</label>
        <textarea
          ref={inputRef}
          id="composer"
          rows={1}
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
      {props.note && <p className="px-1 pt-1.5 text-[11px] text-app-ink3">{props.note}</p>}
    </form>
  );
}

function allowanceNote({ search, message }: NonNullable<AppConfig["limits"]>) {
  const left = (a: Allowance) => Math.max(0, a.limit - a.used);
  const s = left(search), m = left(message);
  return `Free today: ${s} ${s === 1 ? "search" : "searches"} and ${m} ${m === 1 ? "message" : "messages"} left`;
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
  suggestedRoles?: string[];
  findSignal: number;
  researching: boolean;
  lead?: React.ReactNode;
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
  // Until a company is researched there is nothing to search, filter, export or find contacts for.
  const ready = run.companies.some((c) => c.status === "done" || c.status === "failed");
  const show = {
    scores: run.companies.some((c) => c.status === "done"),
    contacts: !!props.job || run.companies.some((c) => c.contacts_found != null),
    industry: run.companies.some((c) => c.profile?.industry),
  };

  return (
    <>
      {!ready ? (
        <p className="flex min-h-11 shrink-0 items-center gap-3 border-b border-app-line px-4 py-2 text-[13px] text-app-ink3" aria-live="polite">
          {props.lead}
          <span><Loader2 className="mr-1.5 inline size-3.5 align-[-2px] motion-safe:animate-spin" />
          Researching {run.companies.length} {run.companies.length === 1 ? "company" : "companies"}…</span>
        </p>
      ) : (
      <div className="flex min-h-11 shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-app-line px-4 py-2">
        {props.lead}
        {props.lead && <span aria-hidden className="h-4 w-px bg-app-line max-sm:hidden" />}
        <label className="relative flex items-center">
          <Search className="pointer-events-none absolute left-2 size-3.5 text-app-ink3" />
          <span className="sr-only">Search companies</span>
          <input
            type="search"
            value={query}
            onChange={(e) => props.setQuery(e.target.value)}
            placeholder="Search"
            className="h-7 w-36 rounded-[5px] border border-app-line bg-transparent pl-7 pr-2 text-[13px] outline-none placeholder:text-app-ink3 focus:border-app-accent/50 max-sm:w-32"
          />
        </label>
        <div role="group" aria-label="Filter by fit" className="flex items-center gap-0.5 overflow-x-auto text-[12px]">
          {FITS.filter((f) => f === "All" || f === fit || count(f) > 0).map((f) => (
            <button
              key={f}
              type="button"
              aria-pressed={fit === f}
              onClick={() => props.setFit(f)}
              className={cn("h-6 whitespace-nowrap rounded-[5px] px-1.5 transition-colors hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30", fit === f ? "bg-app-line2 font-medium text-app-ink" : "text-app-ink3")}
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
        <a href={api.exportUrl(run.id, filtered ? visible.map((c) => c.domain) : undefined)} className={cn(btn.base, btn.secondary)}>
          <Download /> Export CSV
        </a>
        <FindContacts run={run} checked={props.checked} onFind={props.onFindContacts} suggested={props.suggestedRoles?.join(", ")} openSignal={props.findSignal} busy={props.researching} />
      </div>
      )}

      <TableScroller label="Prospects table">
        <ProspectTable
          companies={visible}
          criteria={run.icp.criteria}
          show={show}
          selected={props.selected}
          onSelect={props.onSelect}
          checked={props.checked}
          onCheck={props.onCheck}
          job={props.job}
        />
        {show.scores && visible.length > 0 && <div className="sticky left-0"><TableLegend required={run.icp.criteria.some((c) => c.required)} /></div>}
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
      </TableScroller>
    </>
  );
}
