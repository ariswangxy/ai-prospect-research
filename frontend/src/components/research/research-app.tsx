"use client";

import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, ArrowUp, ArrowUpDown, Check, ChevronDown, ChevronRight, Download, FileUp, List, ListFilter, ListPlus, Loader2, MoreHorizontal, Plus, Repeat, RotateCcw, SlidersHorizontal, X } from "lucide-react";
import { AgentError, accessCode, api, type AgentState, type Target, type Allowance, type AppConfig, type Chip, type RunStream, type ChatMessage, type Company, type ContactsJob, type ICP, type RunView, type SearchPlan, type TurnUsage, type UiAction } from "@/lib/api";
import { parseCsv, parseUrls } from "@/lib/input";
import { localReply, quickIntent } from "@/lib/intent";
import { cn } from "@/lib/utils";
import { CompanyPanel } from "./company-panel";
import { TableScroller } from "./data-table";
import { Button, CompanyLogo, Disclosure, ErrorNote, Popover, SearchToggle, failureReason, field, iconBtn, menuItem, sampleLabel, useIsMobile } from "./parts";
import { useHunter } from "./use-hunter";
import { ContactPanel, type EmailFilter } from "./people";
import { FindContacts, PeoplePane, downloadContacts } from "./people-pane";
import { ProspectList, ProspectTable, SORTS, companyEmails, sortCompanies, type CompanyEmails, type OpenPeople, type SortKey } from "./prospect-grid";
import { ContactsSummary, LiveProgress, ResearchSummary, StepList, StepListInline, isResearchTurn, receipt, reviewNote } from "./agent-thread";
import { RichText } from "./rich-text";

type Companies = { kind: "sample" | "urls" | "discover"; urls: string[]; label: string };
type FitFilter = "All" | "High" | "Medium" | "Low" | "Needs review";
const FITS: FitFilter[] = ["All", "High", "Medium", "Needs review", "Low"];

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
  const [deepening, setDeepening] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<{ domain: string; text: string } | null>(null);
  const [view, setView] = useState<"companies" | "people">("companies");
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [contact, setContact] = useState<string | null>(null);
  const [peopleFilter, setPeopleFilter] = useState<{ label: string; ids: string[] } | null>(null);
  const [peopleView, setPeopleView] = useState<{ company: string; email: EmailFilter }>({ company: "", email: "all" });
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
  // What the conversation's actions ask to show (a filter, People, a download), applied once the
  // turn's reply is on screen, with the same handlers as the toolbar.
  const uiQueue = useRef<UiAction[]>([]);
  const [uiTick, setUiTick] = useState(0);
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
        setIntro(saved.messages.map(({ role, text, ask, kind, by }) => ({ role, text, ask, kind, by })));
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
  }, [phase, messages.length, intro.length, chatBusy, replying, icp?.criteria.length, steps.length, agentState?.next?.chips.length, agentBusy]);

  // One message to the research agent: it researches, searches and scores on its own, and
  // the table fills as companies are researched. Rate limits and spending are the server's.
  // `sending` blocks a second turn before agentBusy re-renders (a double click, click + Enter):
  // each turn may be charged.
  const sending = useRef(false);
  const agentSend = async (text: string, retryIndex?: number, options: { fromButton?: boolean; action?: string } = {}) => {
    if (agentBusy || sending.current) return;
    // A button sends only its own text: what's typed in the composer, or attached, stays there.
    const urls = companies?.kind === "urls" && !options.fromButton ? companies.urls : [];
    const message = urls.length ? `${text}\n\nWebsites: ${urls.join(", ")}` : text;
    const before = retryIndex == null ? intro : intro.filter((_, i) => i !== retryIndex);
    setIntro([...before, { role: "user", text: message }]);
    if (!options.fromButton) setDraft("");
    setError(null);
    if (!config?.live) {
      const reason = config?.live_blocked ?? "Live research isn’t available right now. Try the sample.";
      setIntro([...before, { role: "user", text: message, failed: reason }]);
      return;
    }
    sending.current = true;
    if (urls.length) setCompanies(null);
    const lines: string[] = [];
    setSteps([]);
    setAgentBusy(true);
    streams.current += 1;
    let session = sessionId;
    const contactsBefore = run?.contacts.length ?? 0;
    let contactsNow = contactsBefore;
    let last: AgentState | null = null;
    const ui: UiAction[] = [];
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
          contactsNow = view?.contacts.length ?? 0;
          setRun(view);
        },
        state: (next) => {
          last = next;
          setAgentState(next);
          if (next.icp) setIcp(next.icp);
        },
        ui: (action) => ui.push(action),
      }, { selected: [...checked], action: options.action });
      // The question the app asked after this reply (kept with it on the server).
      const final = last as AgentState | null;
      const answered = final?.messages.at(-1);
      const ask = !reply.casual && answered?.role === "assistant" ? answered.ask ?? null : null;
      // What the turn did, for its summary: the server says (also after a reload), else what streamed.
      const kind = reply.casual ? null
        : reply.kind ?? (contactsNow !== contactsBefore ? "contacts" : isResearchTurn(lines) ? "research" : null);
      setIntro((m) => [...m, { role: "assistant", text: reply.text, steps: lines, usage: reply.casual ? undefined : reply.usage, local: reply.casual, ask, kind, by: answered?.by }]);
      // Show what the turn produced: contacts in People, companies found or researched in Companies.
      if (kind === "contacts") setView("people");
      else if (kind === "research") setView("companies");
      if (ui.length) {
        uiQueue.current.push(...ui);
        setUiTick((n) => n + 1);
      }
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
      sending.current = false;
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
      refreshSession();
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
  const idle = !busy && !chatBusy && !retrying && !deepening && phase !== "running" && run?.contacts_job?.state !== "running";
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
          setPeopleView({ company: "", email: "all" });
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
    const lastAsked = (last?.role === "assistant" && (!agentMode || last.text.trim().endsWith("?") || !!last.ask))
      || (agentMode && !!(agentState?.next?.question || agentState?.next?.pending));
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

  const deeperCompany = async (domain: string, criteria: string[] | null) => {
    if (!run) return;
    setDeepening(domain);
    setRetryError(null);
    try {
      const stream = api.deeper(run.id, domain, criteria, onView);
      follow(stream);
      await stream.done;  // the button shows progress until the whole pass is done, not the first update
    } catch (e) {
      setRetryError({ domain, text: humanize((e as Error).message) });
    } finally {
      setDeepening(null);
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
      showSegment();
    } catch (e) {
      setError(humanize((e as Error).message));
    } finally {
      setSwitching(false);
    }
  };
  /** Another segment's table is on screen: nothing ticked, filtered or open from the last one. */
  const showSegment = () => {
    setChecked(new Set());
    setSelected(null);
    setContact(null);
    setAgentFilter(null);
    setFit("All");
    setPeopleFilter(null);
    setPeopleView({ company: "", email: "all" });
    setView("companies");
  };
  const refreshSession = () => {
    if (sessionId) api.getSession(sessionId).then((s) => setAgentState(s)).catch(() => {});
  };
  const segments = agentMode ? agentState?.segments ?? [] : [];
  const openContact = (id: string | null) => {
    setSelected(null);
    setContact(id);
  };

  const findContacts = async (persona: string, scope: "all" | "high" | "selected") => {
    if (!run) return;
    // In a conversation the search joins it: the server adds its outcome as the app's reply.
    const stream = api.findContacts(run.id, persona, scope, [...checked], onView, { searchWeb: agentMode, sessionId: agentMode ? sessionId : null });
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
        if (summary) setIntro((m) => [...m, { role: "assistant", text: summary, kind: "contacts", by: "app" }]);
        if (view.contacts.length) setView("people");
        refreshSession(); // the next step follows the button's search too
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
    setPeopleView({ company: "", email: "all" });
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
  const hunter = useHunter(run, !!config?.hunter_enabled && agentMode, {
    auto: !!config?.hunter_auto,
    idle: !agentBusy && !buttonJob,
    // Owner-only and kept in this browser: local messages never reach the agent or the session.
    // The automatic pass reports in the contact search's summary; a lookup asked for in the
    // conversation also answers there.
    onSummary: (text) => setIntro((m) => [...m, { role: "assistant", text, local: true }]),
  });
  const emails = useMemo(() => companyEmails(hunter.contacts, hunter.pending), [hunter.contacts, hunter.pending]);
  const openPeople = useCallback<OpenPeople>((domain, withEmail) => {
    setPeopleFilter(null);
    setPeopleView({ company: domain, email: withEmail ? "email" : "all" });
    setContact(null);
    setView("people");
  }, []);
  const hunterProgress = hunter.auto?.state === "running"
    ? `Finding work emails with Hunter${hunter.auto.total ? ` · ${Math.min(hunter.auto.checked + 1, hunter.auto.total)} of ${hunter.auto.total}` : ""}`
    : null;
  const selectedContact = hunter.contacts.find((c) => c.id === contact) ?? null;

  /** What a chat action asks to show: the toolbar's own handlers (fit filter, tabs, Export, the
   * segment menu's reset, the criteria editor's Edit, People's Retry skipped). */
  const runUi = (a: UiAction) => {
    if (a.type === "filter") {
      const fits = a.fit ?? [];
      setQuery("");
      if (fits.length <= 1) {
        setAgentFilter(null);
        setFit((fits[0] as FitFilter | undefined) ?? "All");
      } else {
        setFit("All");
        setAgentFilter({ label: fits.join(" or "), domains: (run?.companies ?? []).filter((c) => fits.includes(c.fit ?? "")).map((c) => c.domain) });
      }
      setView("companies");
    } else if (a.type === "view") {
      if (a.view === "people") setPeopleFilter(null);
      setView(a.view);
    } else if (a.type === "export") {
      if (!run) return;
      if (a.target === "companies") window.location.assign(api.exportUrl(run.id, a.domains ?? undefined));
      else downloadContacts(run, hunter.contacts, a.kind, hunter.enabled).catch(() => setError("Could not export contacts."));
    } else if (a.type === "segment") {
      showSegment();
    } else if (a.type === "edit_criteria") {
      setEditSignal((n) => n + 1);
    } else if (a.type === "hunter") {
      if (hunter.enabled && hunter.retryable > 0) hunter.retry(true);
      else setIntro((m) => [...m, { role: "assistant", text: "Every contact has already been looked up.", local: true }]);
    }
  };
  const runUiRef = useRef(runUi);
  useEffect(() => { runUiRef.current = runUi; });
  useEffect(() => {
    if (agentBusy) return;
    uiQueue.current.splice(0).forEach((a) => runUiRef.current(a));
  }, [agentBusy, uiTick]);

  // Quick replies under the latest response: the server's (from the results), and for the owner the
  // Hunter lookups still waiting, run here (their results never leave this browser).
  const next = agentMode ? agentState?.next ?? null : null;
  const hunterChip: Chip | null = hunter.enabled && hunter.retryable > 0 && hunter.auto?.state !== "running"
    ? { id: "hunter", label: `Find ${hunter.retryable} missing ${hunter.retryable === 1 ? "email" : "emails"}`, message: "Find the missing work emails", paid: false, local: "hunter" }
    : null;
  // A filter the table already shows isn't offered again (the server doesn't see the browser's filters).
  const chips = [...(hunterChip ? [hunterChip] : []), ...(next?.chips ?? [])]
    .filter((c) => !(c.id.startsWith("filter:") && c.id.slice(7) === fit && !agentFilter))
    .slice(0, 3);
  const sendChip = (c: Chip) => {
    if (agentBusy || sending.current || applying || switching) return;
    if (c.local === "hunter") {
      setIntro((m) => [...m, { role: "user", text: c.message, local: true }]);
      hunter.retry(true);
      return;
    }
    setTab("research");
    void agentSend(c.message, undefined, { fromButton: true, action: c.id });
  };
  const job = run?.contacts_job ?? null;
  const jobAt = contactsAt ?? messages.length;
  const contactsBlock = job && (!agentMode || buttonJob) && (
    <ContactsProgress key="contacts" job={job} onView={() => { setView("people"); setTab("prospects"); }} />
  );
  const researched = run?.companies.filter((c) => c.status !== "failed") ?? [];
  const welcome = phase === "start" && !busy && intro.length === 0;
  // The latest research turn gets the structured summary (built from the table, no model call).
  const summaryAt = agentMode && run && !agentBusy
    ? intro.findLastIndex((m) => m.role === "assistant" && (m.kind === "research" || (!m.kind && isResearchTurn(m.steps))))
    : -1;
  // The latest contact search gets one summary from the People table, Hunter's answers included.
  const contactsTurn = agentMode && run?.contacts_job && run.contacts_job.state === "done" && !agentBusy && !buttonJob
    ? intro.findLastIndex((m) => m.role === "assistant" && m.kind === "contacts")
    : -1;
  const lookingUp = hunter.auto?.state === "running" && hunter.auto.kind === "auto"
    ? { checked: hunter.auto.checked, total: hunter.auto.total } : null;
  const lastReply = intro.findLastIndex((m) => m.role === "assistant" && !m.local);
  /** The question under a reply: the one kept with it, and under the latest one, the next step now. */
  const askFor = (m: ChatMessage, i: number) => {
    if (i === contactsTurn && lookingUp) return null;  // asked once the summary is final
    if (i === lastReply && !agentBusy && next?.question) {
      // Not asked again when the reply before already asked it (a filter in between changes nothing).
      const before = intro.slice(0, i).findLast((x) => x.role === "assistant" && x.ask)?.ask;
      return next.question === before && m.ask !== next.question ? null : next.question;
    }
    return m.ask ?? null;
  };
  /** "Search this segment": the same message as typing "Search …" and pressing Enter, sent at
   * once. The agent searches the segment in use with its saved criteria and seller profile. */
  const searchSegment = (segment: string) => {
    if (agentBusy || applying || switching) return;
    setTab("research");  // phones: the message and its progress show in the conversation
    const index = segments.findIndex((g) => g.segment === segment);
    void agentSend(`Search ${segment}`, undefined, { fromButton: true, ...(index >= 0 ? { action: `search:${index}` } : {}) });
  };
  const prefill = (text: string) => {
    setDraft(text);
    setTab("research");
    requestAnimationFrame(() => composerRef.current?.focus());
  };
  const nextSegment = segments.length > 1 ? segments[((agentState?.segment ?? 0) + 1) % segments.length] : null;
  const hasResults = !!run && phase === "results";
  // Secondary actions live in the ⋯ menu. They act only when picked.
  const moreItems: MenuAction[] = [
    ...(talking && hasResults && agentState?.icp ? [
      {
        label: "Edit criteria",
        icon: <SlidersHorizontal />,
        title: "Change the criteria or their weights",
        onClick: () => { setTab("research"); setEditSignal((n) => n + 1); },
      },
      {
        label: "Research another segment",
        icon: <Repeat />,
        title: nextSegment?.run_id ? `Switch to ${nextSegment.segment}` : "Fills in the request: sending it uses 1 search",
        onClick: () => nextSegment?.run_id
          ? switchSegment(segments.indexOf(nextSegment))
          : prefill(nextSegment ? `Search ${nextSegment.segment}` : "Suggest another customer segment to research"),
      },
      {
        label: "Find more companies",
        icon: <ListPlus />,
        title: "Fills in the request: sending it uses 1 search",
        onClick: () => prefill(`Find more ${agentState?.target?.segment ?? "companies like these"}`),
      },
    ] : []),
    ...(phase !== "start" ? [{ label: "New research", icon: <Plus />, onClick: restart, mobileOnly: true, divider: true }] : []),
  ];
  const hasMore = (talking && hasResults && !!agentState?.icp) || phase !== "start";
  const allowance = config?.limits && phase !== "running" && !welcome ? allowanceNote(config.limits) : null;
  const tableTabs = hasResults ? (
    <div role="tablist" aria-label="Table" className="flex shrink-0 items-center gap-1">
      {(["companies", "people"] as const).map((v) => (
        <button
          key={v}
          role="tab"
          type="button"
          aria-selected={view === v}
          onClick={() => setView(v)}
          className={cn(
            "h-8 rounded-[7px] px-2.5 text-[14px] capitalize transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30",
            view === v ? "bg-[#f2f2f3] font-medium text-app-ink" : "text-app-ink3 hover:text-app-ink",
          )}
        >
          {v}
          {v === "people" && run.contacts.length > 0 && <>{" "}<span className="font-normal text-app-ink3">{run.contacts.length}</span></>}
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
      placeholder={welcome ? "Enter a company name or website..." : talking ? (agentBusy ? "Researching…" : applying ? "Applying criteria…" : run ? "Ask a follow-up..." : "Reply…") : undefined}
      bare={welcome}
      onSample={() => {
        setCompanies(sampleList());
        if (!draft.trim() && config && phase === "start") setDraft(config.demo.prompt);
      }}
    />
  );
  const openFromThread = (domain: string) => openCompany(domain);
  const findFromThread = () => { setView("companies"); setTab("prospects"); setFindSignal((n) => n + 1); };
  const viewAll = () => { setView("companies"); setTab("prospects"); };
  const segmentName = agentState?.target?.segment ?? run?.discovery?.plan?.segment;
  const segmentLabel = segments.length > 1 ? (
    <SegmentMenu segments={segments} active={agentState?.segment ?? 0} disabled={agentBusy || applying || switching} onSelect={switchSegment} />
  ) : segmentName ? (
    <span className="min-w-0 truncate text-[18px] font-semibold md:text-[16px]">{segmentName}</span>
  ) : null;
  // Which view the prospects pane shows: its toolbar (with the segment selector) comes with either.
  const showsPeople = !!run && view === "people" && phase === "results";
  const showsTable = !!run && !(agentBusy && run.companies.length === 0);
  // People appear on phones once there are contacts (or a search for them), on a line of their own.
  const peopleOnPhone = !!run && (run.contacts.length > 0 || !!run.contacts_job || view === "people");
  const lead = (
    <>
      {segmentLabel && <div className="flex min-w-0 max-w-full items-center max-md:flex-1 max-md:basis-0">{segmentLabel}</div>}
      {tableTabs && (
        <div className={cn("flex items-center max-md:order-last max-md:basis-full max-md:-ml-2.5", !peopleOnPhone && "max-md:hidden")}>
          {segmentLabel && <span aria-hidden className="mx-3 h-[18px] w-px bg-app-line max-md:hidden" />}
          {tableTabs}
        </div>
      )}
    </>
  );

  return (
    // On desktop pin both edges independently of page scroll and document height.
    <div className="flex min-w-0 flex-col overflow-clip bg-app-ground max-md:h-dvh md:fixed md:inset-0">
      <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-app-line2 pl-4 pr-2 md:pl-5 md:pr-3">
        <button type="button" onClick={restart} aria-label="Prospect Research: start over" className="inline-flex h-11 shrink-0 items-center gap-2.5 whitespace-nowrap rounded text-[14px] font-semibold max-md:w-11 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30">
          <span aria-hidden className="size-[18px] rounded-[5px] bg-app-accent" />
          <span className="max-md:hidden">Prospect Research</span>
        </button>
        <nav className="flex flex-1 justify-center md:hidden" aria-label="View">
          <div className="flex rounded-[10px] bg-[#f2f2f3] p-0.5">
            {(["research", "prospects"] as const).map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTab(t)}
                aria-current={tab === t ? "page" : undefined}
                className={cn(
                  "h-8 rounded-[8px] px-3.5 text-[14px] capitalize transition-colors",
                  tab === t ? "bg-app-surface font-medium text-app-ink shadow-[0_1px_2px_rgb(0_0_0/0.08)]" : "text-app-ink2",
                )}
              >
                {t}
                {t === "prospects" && researched.length > 0 && <span className="ml-1 font-normal text-app-ink3">{researched.length}</span>}
              </button>
            ))}
          </div>
        </nav>
        <span className="flex-1 max-md:hidden" />
        {phase !== "start" && (
          <button type="button" onClick={restart} aria-label="New research" title="New research" className={cn(iconBtn, "max-md:hidden")}>
            <Plus />
          </button>
        )}
        {hasMore || allowance ? (
          <MoreMenu items={moreItems} note={allowance} />
        ) : (
          <span aria-hidden className="size-11 md:hidden" />
        )}
      </header>

      <div className="flex min-h-0 flex-1">
        {/* ------------------------------------------------ conversation */}
        <section
          aria-label="Research"
          className={cn("flex min-h-0 min-w-0 w-full flex-col border-app-line md:w-[400px] md:shrink-0 md:border-r xl:w-[420px]", tab !== "research" && "max-md:hidden")}
        >
          <div ref={thread} className="min-h-0 flex-1 overflow-y-auto overscroll-contain [overflow-wrap:anywhere] px-5 py-5 max-md:text-[15px] max-md:leading-6 md:px-7 md:py-7">
            {welcome && (
              <div className="flex min-h-full flex-col justify-center py-6">
                <h1 className="text-[24px] font-semibold leading-8 tracking-[-0.01em] text-app-ink">What’s your company’s name or website?</h1>
                <div className="mt-6 -mx-3">{composer}</div>
                <p className="mt-2 text-[13px] leading-5 text-app-ink3">Or describe who you sell to.</p>
                {config?.access_required && (
                  <p className="mt-2 text-[13px] text-app-ink3">Live research is private and needs an access code.</p>
                )}
                {config && !config.access_required && !config.live && (
                  <p className="mt-2 text-[13px] text-app-ink3">{config.live_blocked ?? "Live research isn’t available right now."}</p>
                )}
                {config?.access_required && <AccessCode onChange={() => api.config().then(setConfig)} />}
                <button type="button" onClick={trySample} disabled={!config}
                  title="Estate-planning software → advisory firms"
                  className="mt-8 inline-flex h-11 items-center gap-1.5 self-start text-[14px] font-medium text-app-accent disabled:opacity-50">
                  View a sample <ArrowRight className="size-4" />
                </button>
              </div>
            )}

            {intro.map((m, i) =>
              m.role === "user" ? (
                <UserLine key={`intro-${i}`} text={m.text} failed={m.failed} onRetry={() => agentSend(m.text, i)}
                  note={!agentMode && i === intro.findIndex((x) => x.role === "user" && !x.local) ? companies?.label : undefined} />
              ) : (
                i === summaryAt && run ? (
                  <Fragment key={`intro-${i}`}>
                    <ResearchSummary run={run} seconds={m.usage?.seconds} onOpen={openFromThread} onFindContacts={findFromThread} onViewAll={viewAll}
                      lead={shortReply(m) ? m.text : null} hasQuestion={!!askFor(m, i)} />
                    {isTableReply(m) && <TableNotice message={m} />}
                    <ResearchDetails key={run.id} state={agentState} icp={agentState?.icp ?? run.icp} run={run} applying={applying || agentBusy}
                      live={!!config?.live} onApply={agentState?.icp ? applyCriteria : undefined} editSignal={editSignal}
                      turn={{ lines: m.steps ?? [], reply: shortReply(m) ? "" : m.text, usage: m.usage }} />
                    {askFor(m, i) && <Ask text={askFor(m, i)!} />}
                  </Fragment>
                ) : i === contactsTurn && run ? (
                  <ContactsSummary key={`intro-${i}`} run={run} contacts={hunter.contacts} lookingUp={lookingUp}
                    note={hunter.auto?.kind === "auto" && hunter.auto.state === "done" && hunter.auto.problem ? hunter.auto.summary : null}>
                    {m.by !== "app" && shortReply(m) && <RichText text={m.text} className="mt-3 text-app-ink" />}
                    {((m.steps?.length ?? 0) > 0 || (m.by !== "app" && !shortReply(m))) && (
                      <StepList lines={m.steps ?? []} usage={m.usage?.charged ? m.usage : undefined} className="mt-3"
                        extra={m.by !== "app" && !shortReply(m) ? m.text : undefined} />
                    )}
                    {askFor(m, i) && <Ask text={askFor(m, i)!} />}
                  </ContactsSummary>
                ) : (
                  <div key={`intro-${i}`} className="mt-4">
                    {isTableReply(m) ? (
                      <>
                        <TableNotice message={m} historical />
                        <Fold title="Full reply"><RichText text={m.text} className="text-app-ink" /></Fold>
                      </>
                    ) : m.text && <RichText text={m.text} className="text-app-ink" />}
                    {((m.steps?.length ?? 0) > 0 || !!m.usage?.charged) && (
                      <StepList lines={m.steps ?? []} usage={m.usage?.charged ? m.usage : undefined} className="mt-2" />
                    )}
                    {askFor(m, i) && <Ask text={askFor(m, i)!} />}
                  </div>
                )
              ),
            )}
            {chips.length > 0 && !agentBusy && !applying && !switching && !buttonJob && hunter.auto?.state !== "running" && (
              <QuickReplies chips={chips} onPick={sendChip} costs={!!config?.limits} />
            )}
            {agentBusy && <LiveProgress lines={steps} run={run} state={agentState} />}
            {hunterProgress && hunter.auto?.kind === "auto" && contactsTurn < 0 && <Working text={hunterProgress} />}
            {agentMode && agentState?.icp && summaryAt < 0 && (
              <ResearchDetails key={run?.id ?? "criteria"} state={agentState} icp={agentState.icp} run={run} applying={applying || agentBusy}
                live={!!config?.live} onApply={applyCriteria} editSignal={editSignal} />
            )}
            {/* The request itself, unless the conversation above already shows it (web search mode). */}
            {asked && !intro.some((m) => m.role === "user" && !m.local) && <UserLine text={asked} note={companies?.label} />}

            {busy && phase === "start" && (
              <Working text={intro.filter((m) => !m.local).length > 1 ? "Thinking" : "Drafting criteria"} />
            )}

            {icp && !agentMode && phase !== "results" && (
              <div className="mt-6">
                <p className="text-app-ink">{phase === "criteria" ? "Adjust the criteria, then run research." : "Criteria"}</p>
                {phase === "criteria" ? (
                  <CriteriaEditor icp={icp} onChange={setIcp} />
                ) : (
                  <p className="mt-1 text-[13px] leading-5 text-app-ink3">
                    {icp.criteria.map((c) => `${c.label} ${c.weight}`).join(" · ")}
                  </p>
                )}
                {(plan?.plan ?? run?.discovery?.plan) && <PlanLine plan={(plan?.plan ?? run?.discovery?.plan)!} />}
                {phase === "criteria" && (
                  <Button variant="primary" className="mt-3 h-9 px-3.5" onClick={runResearch} disabled={busy || !valid(icp)}>
                    {busy && <Loader2 className="motion-safe:animate-spin" />}
                    Run research
                  </Button>
                )}
              </div>
            )}

            {run && !agentMode && (
              phase === "running" ? (
                <div className="mt-4">
                  {run.discovery ? <DiscoveryProgress run={run} /> : (
                    <Working text={`Researching ${run.companies.filter((c) => !inProgress(c)).length} of ${run.companies.length} companies`} />
                  )}
                </div>
              ) : (
                <>
                  {run.discovery?.error && <p className="mt-4 text-app-bad">{run.discovery.error}</p>}
                  <ResearchSummary run={run} seconds={run.source === "cached_demo" ? null : run.costs.seconds}
                    tag={sampleLabel(run.source, run.researched_on)}
                    onOpen={openFromThread} onFindContacts={findFromThread} onViewAll={viewAll} />
                  <ResearchDetails key={run.id} state={null} icp={run.icp} run={run} applying={false} live={false} editSignal={0}
                    extra={
                      <>
                        {run.discovery?.plan && <Row label="Search"><PlanLine plan={run.discovery.plan} /></Row>}
                        {run.discovery && <Row label="Steps"><DiscoveryProgress run={run} /></Row>}
                        {run.summary && <Row label="Summary">{run.summary}</Row>}
                        {run.source !== "cached_demo" && <Row label="Usage"><UsageLine run={run} /></Row>}
                      </>
                    } />
                </>
              )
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
          {/* The segment selector shows once: in the table's toolbar, or here when there is no table yet. */}
          {segmentLabel && !showsPeople && !showsTable && (
            <div className="flex min-h-[60px] shrink-0 items-center px-5 md:px-6">{segmentLabel}</div>
          )}
          {showsPeople ? (
            <PeoplePane
              privateExport={hunter.enabled}
              hunterStatus={hunterProgress ?? hunter.auto?.summary}
              run={{ ...run, contacts: hunter.contacts }}
              agentFilter={peopleFilter}
              clearAgentFilter={() => setPeopleFilter(null)}
              filter={peopleView}
              setFilter={setPeopleView}
              retryable={hunter.retryable}
              onRetry={() => hunter.retry()}
              selected={contact}
              onSelect={(id) => openContact(contact === id ? null : id)}
              onFind={() => setView("companies")}
              lead={lead}
            />
          ) : showsTable ? (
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
              emails={emails}
              onPeople={openPeople}
              onFindContacts={findContacts}
              suggestedRoles={agentMode ? agentState?.buyer_roles : undefined}
              findSignal={findSignal}
              researching={agentBusy || applying}
              lead={lead}
              onClearChecked={() => setChecked(new Set())}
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
                <div className="max-w-sm">
                  <p>Not searched yet.</p>
                  <Button variant="primary" className="mt-4 h-9 px-3.5" onClick={() => searchSegment(agentState.target!.segment)}
                    disabled={applying || switching}
                    title={`Uses 1 search${agentState.icp ? `. Criteria: ${agentState.icp.criteria.map((c) => `${c.label} ${c.weight}`).join(" · ")}` : ""}`}>
                    Search this segment
                  </Button>
                </div>
              ) : companies?.kind === "urls" ? (
                `${companies.urls.length} companies ready to research.`
              ) : (
                <ResearchProgress lines={steps} run={run} active={agentBusy}
                  target={agentBusy && !segmentLabel ? agentState?.target?.segment : undefined} icp={agentBusy && agentState?.target ? agentState.icp : undefined} />
              )}
            </div>
          )}
        </section>
      </div>

      {selectedContact && (
        <div className="fixed inset-x-0 bottom-0 top-0 z-40 md:left-auto md:top-[52px] md:w-[420px]">
          <ContactPanel key={run?.id + ":" + selectedContact.id} contact={selectedContact}
            onEnrich={hunter.enabled ? () => hunter.check(selectedContact.id) : undefined}
            autoError={hunter.errors[selectedContact.id]} onClose={() => setContact(null)} />
        </div>
      )}
      {selectedCompany && (
        <div className="fixed inset-x-0 bottom-0 top-0 z-40 md:left-auto md:top-[52px] md:w-[420px]">
          <CompanyPanel
            key={selectedCompany.domain}
            company={selectedCompany}
            onClose={() => setSelected(null)}
            onRetry={() => retryCompany(selectedCompany.domain)}
            retrying={retrying === selectedCompany.domain}
            retryError={retryError?.domain === selectedCompany.domain ? retryError.text : null}
            onDeeper={run?.source === "cached_demo" ? undefined : (criteria) => deeperCompany(selectedCompany.domain, criteria)}
            deepening={deepening === selectedCompany.domain}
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
      {/* The criteria (and the segment, unless the selector above names it) as soon as the agent sets them. */}
      {icp && (
        <div className="mb-4">
          {target && <p className="text-[13px] text-app-ink">{target}</p>}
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
  const cols = ["Company", "Score", "Fit", "Coverage", "Criteria"];
  return (
    <div className="flex w-full max-w-[560px] flex-col items-center text-left">
      <div aria-hidden className="w-full overflow-hidden">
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
      <p className="mt-6 text-[14px] text-app-ink3">Your scored prospects appear here.</p>
    </div>
  );
}

/* ------------------------------------------------------------------ thread */

function UserLine({ text, note, failed, onRetry }: { text: string; note?: string; failed?: string; onRetry?: () => void }) {
  return (
    <div className="mt-6 flex flex-col items-end first:mt-0">
      <p className={cn("max-w-[85%] whitespace-pre-wrap break-words rounded-[18px] bg-[#f2f2f3] px-3.5 py-2.5 text-app-ink", failed && "text-app-ink3")}>{text}</p>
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

// Saved turns can lose their usage metadata on reload. Recognize the server's
// results_reply tally as well, without collapsing ordinary follow-up answers.
function isTableReply(m: ChatMessage) {
  return !!m.usage?.recovered || /^\d+ (?:company was|companies were) researched and scored[.:]/m.test(m.text);
}

function TableNotice({ message, historical }: { message: ChatMessage; historical?: boolean }) {
  const lines = message.text.split("\n");
  const status = lines[0].replace(/ (?:From the results table|What's saved so far):$/, "");
  const problem = message.usage?.recovered || /^(The research finished|This turn stopped)/.test(status);
  const tally = historical && lines.find((line) => /^\d+ .* researched and scored/.test(line));
  const notes = lines.filter((line) =>
    /^(Fewer companies than asked for:|No companies were researched|\d+ (?:websites? couldn't|compan(?:y wasn’t|ies weren’t)))/.test(line)
  );
  if (!problem && !tally && !notes.length) return null;
  return (
    <div className="mt-3 space-y-1 text-[13px] leading-5 text-app-ink2 max-md:text-[14px]">
      {tally && <p>{tally}</p>}
      {problem && <p>{status}</p>}
      {notes.map((line) => <p key={line}>{line.replace(/^Fewer companies than asked for: (.)/, (_, first: string) => first.toUpperCase())}</p>)}
    </div>
  );
}

/** A reply to read in the thread: a short paragraph (2-4 sentences). Longer ones, and lists that
 * repeat the table, stay under the details. */
const shortReply = (m: ChatMessage) =>
  !!m.text && !isTableReply(m) && m.text.length <= 600 && !/^\s*([-*]|\d+\.)\s/m.test(m.text)
  && m.text.split("\n").filter((l) => l.trim()).length <= 2;

/** The next-step question the app asked after a reply. */
function Ask({ text }: { text: string }) {
  return <p className="mt-5 text-app-ink">{text}</p>;
}

/** Up to three quick replies under the latest response. Each sends its words as a message. */
function QuickReplies({ chips, onPick, costs }: { chips: Chip[]; onPick: (c: Chip) => void; costs: boolean }) {
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <div role="group" aria-label="Suggested replies" className="mt-3 flex flex-wrap gap-1.5">
      {chips.map((c) => (
        <button
          key={c.id}
          type="button"
          disabled={picked !== null}
          title={c.paid ? "Uses 1 search" : undefined}
          onClick={() => { setPicked(c.id); onPick(c); }}
          className="inline-flex h-8 max-w-full items-center gap-1.5 rounded-full border border-app-line bg-app-surface px-3 text-[13px] text-app-ink transition-colors hover:bg-[#f2f2f3] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 disabled:opacity-50 max-md:h-9 max-md:text-[14px]"
        >
          <span className="truncate">{c.label}</span>
          {c.paid && costs && <span className="shrink-0 text-app-ink3">· 1 search</span>}
          {c.paid && !costs && <span className="sr-only">(uses 1 search)</span>}
        </button>
      ))}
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

/** One labelled line under Research details. */
function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-app-ink3">{label}</dt>
      <dd className="min-w-0 break-words text-app-ink2">{children}</dd>
    </>
  );
}

/** A nested, collapsed piece of Research details (the steps, the agent's full reply). */
function Fold({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="group/f">
      <summary className="inline-flex min-h-6 cursor-pointer list-none items-center gap-1 text-app-ink2 hover:text-app-ink [&::-webkit-details-marker]:hidden">
        {title}
        <ChevronRight aria-hidden className="size-3.5 text-app-ink3 transition-transform duration-150 group-open/f:rotate-90" />
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  );
}

/**
 * Everything behind the results, collapsed by default: whom the agent looked for, the criteria
 * (editable once there are results), assumptions, the steps it took, its full reply and usage.
 * Editing applies straight away: new weights rescore the table, changed criteria research the
 * same companies again.
 */
function ResearchDetails({ state, icp, run, applying, live, onApply, editSignal, turn, extra }: {
  state: AgentState | null; icp: ICP; run: RunView | null; applying: boolean; live: boolean;
  onApply?: (icp: ICP) => void; editSignal: number;
  turn?: { lines: string[]; reply: string; usage?: TurnUsage };
  extra?: React.ReactNode;
}) {
  const [draft, setDraft] = useState<ICP | null>(null);
  const [open, setOpen] = useState(false);
  const lastSignal = useRef(editSignal);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (editSignal === lastSignal.current) return;
    lastSignal.current = editSignal;
    setOpen(true);
    setDraft(icp);
    // Opened from the ⋯ menu: bring the editor into view.
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    requestAnimationFrame(() => box.current?.scrollIntoView({ block: "start", behavior: smooth ? "smooth" : "auto" }));
  }, [editSignal, icp]);
  const sameQuestions = (a: ICP, b: ICP) =>
    a.criteria.length === b.criteria.length &&
    a.criteria.every((c, i) => c.id === b.criteria[i].id && c.label === b.criteria[i].label && c.description === b.criteria[i].description);
  const changed = !!draft && JSON.stringify(draft.criteria) !== JSON.stringify(icp.criteria);
  const rescore = !!draft && sameQuestions(draft, icp);
  const n = run?.companies.length ?? 0;
  const target = state?.target;
  const segment = target?.segment ?? run?.discovery?.plan?.segment;
  const meta = [segment, `${icp.criteria.length} ${icp.criteria.length === 1 ? "criterion" : "criteria"}`].filter(Boolean).join(" · ");
  const review = run ? reviewNote(run) : null;
  return (
    <div ref={box} className="scroll-mt-4">
    <Disclosure className="mt-5 border-t-0" title={<span className="font-normal text-app-ink3">Research details</span>} meta={`· ${meta}`} open={open} onToggle={setOpen}>
      <dl className="grid grid-cols-[84px_minmax(0,1fr)] gap-x-3 gap-y-2.5 pt-1 text-[13px] leading-5 max-md:grid-cols-[92px_minmax(0,1fr)] max-md:text-[14px]">
        {target && <Row label="Segment">{target.segment}{target.location ? ` · ${target.location}` : ""}</Row>}
        {state?.seller && <Row label="Selling for">{state.seller.company}</Row>}
        {target?.offering && <Row label="Offering">{target.offering}</Row>}
        {!draft && (
          <Row label="Criteria">
            {icp.criteria.map((c, i) => (
              <span key={c.id}>
                {i > 0 && " · "}
                {c.label}{c.required && <span className="text-app-warn" aria-label="required">*</span>} <span className="tabular-nums text-app-ink3">{c.weight}</span>
              </span>
            ))}
            {run && onApply && (
              <button type="button" onClick={() => setDraft(icp)} disabled={applying}
                className="ml-2 inline-flex min-h-6 items-center font-medium text-app-accent hover:underline disabled:opacity-50">
                {applying ? "Applying…" : "Edit"}
              </button>
            )}
          </Row>
        )}
        {!!state?.buyer_roles?.length && <Row label="Contact">{state.buyer_roles.join(", ")}</Row>}
        {!!state?.assumptions.length && <Row label="Assumed">{state.assumptions.join("; ")}</Row>}
        {review && <Row label="Review">{review}</Row>}
        {turn && turn.lines.length > 0 && (
          <Row label="Steps"><Fold title={`${turn.lines.length} ${turn.lines.length === 1 ? "step" : "steps"}`}><StepListInline lines={turn.lines} /></Fold></Row>
        )}
        {turn?.reply && <Row label="Reply"><Fold title="Full reply"><RichText text={turn.reply} className="text-app-ink" /></Fold></Row>}
        {turn?.usage && <Row label="Usage"><span className="tabular-nums">{receipt(turn.usage)}</span></Row>}
        {extra}
      </dl>
      {draft && onApply && (
        <div className="mt-3">
          <CriteriaEditor icp={draft} onChange={setDraft} />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button variant="primary" disabled={!changed || !valid(draft) || applying || !run || (!rescore && !live)}
              onClick={() => { onApply(draft); setDraft(null); }}>
              {rescore ? "Rescore" : `Research ${n} ${n === 1 ? "company" : "companies"} again`}
            </Button>
            <Button variant="ghost" onClick={() => setDraft(null)}>Cancel</Button>
            <span className="text-[12px] text-app-ink3">
              {rescore ? "New weights: free." : "Changed criteria: 1 search."}
            </span>
          </div>
        </div>
      )}
    </Disclosure>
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
  placeholder?: string;
  /** No padding: shown inline on the welcome screen. */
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
    results: "Ask a follow-up...",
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
      className={cn("shrink-0", props.bare ? "px-3" : "px-3 pb-[max(12px,env(safe-area-inset-bottom))] pt-2 md:px-5 md:pb-5")}
    >
      {adding && companies && (
        <p className="mb-1.5 flex min-w-0 items-center gap-1 px-3 text-[13px] text-app-ink3">
          <span className="truncate">{companies.label}</span>
          <button type="button" onClick={() => props.onCompanies(null)} aria-label="Remove companies" className="inline-flex size-6 items-center justify-center rounded hover:text-app-ink">
            <X className="size-3.5" />
          </button>
        </p>
      )}
      <div className="flex items-end gap-1 rounded-[22px] bg-[#f2f2f3] p-1.5 transition-shadow focus-within:shadow-[0_0_0_2px_rgb(31_59_112/0.18)]">
        {adding && <AddCompanies max={props.max} onAdd={addUrls} onSample={props.onSample} />}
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
          className={cn(
            "field-sizing-content block max-h-40 min-h-8 min-w-0 flex-1 resize-none bg-transparent py-1.5 text-[16px] leading-5 outline-none placeholder:text-app-ink3 disabled:cursor-not-allowed md:text-[14px]",
            !adding && "pl-2.5",
          )}
        />
        <button
          type="submit"
          disabled={!canSend}
          aria-label="Send"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-app-accent text-white transition-colors hover:bg-app-accent-hover disabled:bg-[#d9d9dc] disabled:text-white"
        >
          {busy ? <Loader2 className="size-4 motion-safe:animate-spin" /> : <ArrowUp className="size-4" strokeWidth={2.5} />}
        </button>
      </div>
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
      <button type="button" onClick={() => setOpen(open ? false : "menu")} aria-expanded={!!open} aria-label="Add companies" title="Add companies"
        className="inline-flex size-8 shrink-0 items-center justify-center rounded-full text-app-ink2 hover:bg-app-line hover:text-app-ink">
        <Plus className="size-[18px]" />
      </button>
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
  onClearChecked: () => void;
  job: ContactsJob | null;
  emails: Map<string, CompanyEmails>;
  onPeople: OpenPeople;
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
  const mobile = useIsMobile();
  const [sort, setSort] = useState<SortKey>("score");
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
  };
  const showAll = () => {
    props.setFit("All");
    props.setQuery("");
    props.clearAgentFilter();
  };
  const find = (
    <FindContacts run={run} checked={props.checked} onFind={props.onFindContacts} suggested={props.suggestedRoles?.join(", ")}
      openSignal={props.findSignal} busy={props.researching} block={mobile} />
  );

  if (!ready) {
    return (
      <>
        <div className="flex min-h-[60px] shrink-0 flex-wrap items-center gap-x-1 gap-y-1 px-4 py-2 md:px-6">{props.lead}</div>
        <p className="flex flex-1 items-center justify-center gap-2 px-6 text-app-ink3" aria-live="polite">
          <Loader2 className="size-4 motion-safe:animate-spin" />
          Researching {run.companies.length} {run.companies.length === 1 ? "company" : "companies"}…
        </p>
      </>
    );
  }

  return (
    <>
      <div className="flex min-h-[60px] shrink-0 flex-wrap items-center gap-x-1 gap-y-1 py-2 pl-5 pr-2 md:pl-6 md:pr-5">
        {props.lead}
        <span className="flex-1" />
        <SearchToggle value={query} onChange={props.setQuery} label="Search companies" />
        {mobile && <SortMenu value={sort} onChange={setSort} />}
        <a href={api.exportUrl(run.id, filtered ? visible.map((c) => c.domain) : undefined)} className={iconBtn} aria-label="Export CSV" title="Export CSV">
          <Download />
        </a>
        {!mobile && <span className="ml-2">{find}</span>}
      </div>

      <div role="group" aria-label="Filter by fit" className="flex shrink-0 items-center gap-1.5 overflow-x-auto px-5 pb-3 text-[13px] [scrollbar-width:none] md:px-6 max-md:text-[14px]">
        {FITS.filter((f) => f === "All" || f === fit || count(f) > 0).map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={fit === f}
            onClick={() => props.setFit(f)}
            className={cn(
              "inline-flex h-7 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-3 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 max-md:h-[34px]",
              fit === f ? "bg-app-ink text-white" : "bg-[#f2f2f3] text-app-ink hover:bg-app-line",
            )}
          >
            {mobile && f === "Needs review" ? "Review" : f}
            <span className={fit === f ? "text-white/60" : "text-app-ink3"}>{count(f)}</span>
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

      {mobile && props.checked.size > 0 && (
        <p className="flex shrink-0 items-center gap-3 border-y border-app-line2 bg-app-raised px-5 py-1.5 text-[14px] text-app-ink2">
          <span className="flex-1">{props.checked.size} selected</span>
          <button type="button" onClick={props.onClearChecked} className="h-9 font-medium text-app-accent">Clear</button>
        </p>
      )}

      {mobile ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <ProspectList companies={sortCompanies(visible, sort)} criteria={run.icp.criteria.length} selected={props.selected}
            onSelect={props.onSelect} checked={props.checked} onCheck={props.onCheck} job={props.job}
            emails={props.emails} onPeople={props.onPeople} />
          {visible.length === 0 && ok.length > 0 && <NoMatch onShowAll={showAll} />}
          <Failed failed={failed} {...props} />
        </div>
      ) : (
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
            emails={props.emails}
            onPeople={props.onPeople}
          />
          {visible.length === 0 && ok.length > 0 && <NoMatch onShowAll={showAll} />}
          <div className="sticky left-0 max-w-[720px]"><Failed failed={failed} {...props} /></div>
        </TableScroller>
      )}

      {mobile && <div className="shrink-0 px-4 pb-[max(12px,env(safe-area-inset-bottom))] pt-3">{find}</div>}
    </>
  );
}

function NoMatch({ onShowAll }: { onShowAll: () => void }) {
  return (
    <p className="px-5 py-5 text-app-ink3 md:px-6">
      No companies match.{" "}
      <button type="button" className="font-medium text-app-accent hover:underline" onClick={onShowAll}>Show all</button>
    </p>
  );
}

/** Sites that couldn't be read: one collapsed row at the end of the list. */
function Failed({ failed, onSelect, onRetry, retrying, retryError }: {
  failed: Company[]; onSelect: (d: string) => void; onRetry: (d: string) => void;
  retrying: string | null; retryError: { domain: string; text: string } | null;
}) {
  if (!failed.length) return null;
  return (
    <details className="group/x px-5 pb-6 pt-4 md:px-6">
      <summary className="inline-flex h-9 cursor-pointer list-none items-center gap-1.5 text-[13px] text-app-ink3 hover:text-app-ink max-md:text-[14px] [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden className="size-3.5 transition-transform duration-150 group-open/x:rotate-90" />
        Couldn’t research {failed.length}
      </summary>
      <ul className="mt-1">
        {failed.map((c) => (
          <li key={c.domain} className="flex min-h-11 flex-wrap items-center gap-x-3 border-b border-app-line2 py-1 last:border-b-0">
            <button type="button" onClick={() => onSelect(c.domain)} className="flex min-w-0 items-center gap-2 text-left hover:underline">
              <CompanyLogo company={c} />
              <span className="truncate">{c.domain}</span>
            </button>
            <span className="min-w-0 flex-1 truncate text-[13px] text-app-ink3">
              {retryError?.domain === c.domain ? retryError.text : failureReason(c.error)}
            </span>
            <Button variant="ghost" onClick={() => onRetry(c.domain)} disabled={retrying === c.domain}>
              {retrying === c.domain ? <Loader2 className="motion-safe:animate-spin" /> : <RotateCcw />}
              Retry
            </Button>
          </li>
        ))}
      </ul>
    </details>
  );
}

function SortMenu({ value, onChange }: { value: SortKey; onChange: (k: SortKey) => void }) {
  return (
    <Popover
      label="Sort by"
      align="right"
      trigger={({ open, toggle }) => (
        <button type="button" onClick={toggle} aria-expanded={open} aria-haspopup="menu" className={iconBtn} aria-label={`Sort: ${SORTS[value]}`} title="Sort">
          <ArrowUpDown />
        </button>
      )}
    >
      {(close) => (Object.keys(SORTS) as SortKey[]).map((k) => (
        <button key={k} type="button" role="menuitemradio" aria-checked={value === k} className={menuItem}
          onClick={() => { onChange(k); close(); }}>
          <span className="flex-1">{SORTS[k]}</span>
          {value === k && <Check className="!text-app-accent" />}
        </button>
      ))}
    </Popover>
  );
}

/** The customer segment in use, as a dropdown: the others, and those not searched yet, inside it. */
function SegmentMenu({ segments, active, disabled, onSelect }: {
  segments: (Target & { run_id: string | null })[]; active: number; disabled: boolean; onSelect: (index: number) => void;
}) {
  const searched = segments.map((g, i) => ({ g, i })).filter(({ g }) => g.run_id);
  const unsearched = segments.map((g, i) => ({ g, i })).filter(({ g }) => !g.run_id);
  const item = (g: Target & { run_id: string | null }, i: number, close: () => void) => (
    <button key={g.segment} type="button" role="menuitemradio" aria-checked={i === active} className={cn(menuItem, i === active && "bg-app-line2 font-medium", !g.run_id && i !== active && "text-app-ink2")}
      onClick={() => { onSelect(i); close(); }}>
      <span className="min-w-0 flex-1 truncate">{g.segment}</span>
      {i === active && <Check className="!text-app-accent" />}
    </button>
  );
  return (
    <Popover
      label="Customer segments"
      className="min-w-0 max-w-full"
      panelClassName="w-[280px] max-w-[calc(100vw-24px)]"
      trigger={({ open, toggle }) => (
        <button type="button" onClick={toggle} disabled={disabled} aria-expanded={open} aria-haspopup="menu"
          className="flex h-11 min-w-0 max-w-full items-center gap-1 rounded text-[18px] font-semibold text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30 disabled:opacity-60 md:h-9 md:text-[16px]">
          <span className="truncate">{segments[active]?.segment}</span>
          <ChevronDown className={cn("size-[18px] shrink-0 text-app-ink3 transition-transform duration-150", open && "rotate-180")} />
        </button>
      )}
    >
      {(close) => (
        <>
          {searched.map(({ g, i }) => item(g, i, close))}
          {unsearched.length > 0 && (
            <>
              <p className="px-2.5 pb-0.5 pt-2.5 text-[12px] text-app-ink3 max-md:text-[13px]">Not searched yet</p>
              {unsearched.map(({ g, i }) => item(g, i, close))}
            </>
          )}
        </>
      )}
    </Popover>
  );
}

type MenuAction = { label: string; icon: React.ReactNode; onClick: () => void; title?: string; mobileOnly?: boolean; divider?: boolean };

/** Secondary actions, behind ⋯ in the header. */
function MoreMenu({ items, note }: { items: MenuAction[]; note: string | null }) {
  const desktopEmpty = items.every((a) => a.mobileOnly) && !note;
  return (
    <Popover
      label="More"
      align="right"
      className={cn(desktopEmpty && "md:hidden")}
      panelClassName="w-[260px]"
      trigger={({ open, toggle }) => (
        <button type="button" onClick={toggle} aria-expanded={open} aria-haspopup="menu" className={iconBtn} aria-label="More" title="More">
          <MoreHorizontal />
        </button>
      )}
    >
      {(close) => (
        <>
          {items.map((a, i) => (
            <div key={a.label} className={cn(a.mobileOnly && "md:hidden")}>
              {a.divider && i > 0 && <div className="mx-2.5 my-1 h-px bg-app-line2" />}
              <button type="button" role="menuitem" title={a.title} className={menuItem} onClick={() => { close(); a.onClick(); }}>
                {a.icon}
                {a.label}
              </button>
            </div>
          ))}
          {note && <p className={cn("px-2.5 pb-1 text-[12px] leading-[18px] text-app-ink3 max-md:text-[13px]", items.length > 0 && "mt-1 border-t border-app-line2 pt-2")}>{note}</p>}
        </>
      )}
    </Popover>
  );
}
