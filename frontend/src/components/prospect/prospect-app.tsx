"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, type AppConfig, type ChatMessage, type ICP, type RunView } from "@/lib/api";
import { CriteriaReview } from "./criteria-review";
import { AgentMark } from "./marks";
import { ResearchProgress } from "./research-progress";
import { ResultsWorkspace } from "./results-workspace";
import { type CompanyInput, StartScreen } from "./start-screen";

type Stage = "start" | "criteria" | "running" | "results";

function setRunInUrl(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("run", id);
  else url.searchParams.delete("run");
  window.history.replaceState(null, "", url);
}

export function ProspectApp() {
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [stage, setStage] = useState<Stage>("start");
  const [prompt, setPrompt] = useState("");
  const [companies, setCompanies] = useState<CompanyInput | null>(null);
  const [icp, setIcp] = useState<ICP | null>(null);
  const [icpSource, setIcpSource] = useState<"cached_demo" | "generated">("generated");
  const [run, setRun] = useState<RunView | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatBusy, setChatBusy] = useState(false);
  const [agentFilter, setAgentFilter] = useState<{ label: string; domains: string[] } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  const showRun = useCallback((view: RunView) => {
    setRun(view);
    setStage(view.state === "done" ? "results" : "running");
    setMessages((current) => (current.length ? current : view.messages));
  }, []);

  // Load config, and reopen a run if the URL has ?run=<id>.
  useEffect(() => {
    api.config().then(setConfig).catch(() => setError("Can’t reach the research backend. Is it running on port 8010?"));
    const id = new URL(window.location.href).searchParams.get("run");
    if (id) api.getRun(id).then(showRun).catch(() => setRunInUrl(null));
  }, [showRun]);

  // Poll real progress while research is running.
  useEffect(() => {
    if (stage !== "running" || !run) return;
    const timer = setInterval(async () => {
      try {
        const view = await api.getRun(run.id);
        setRun(view);
        if (view.state === "done") {
          setStage("results");
          const top = [...view.companies].sort((a, b) => (b.score ?? -1) - (a.score ?? -1))[0];
          setSelected(top?.domain ?? null);
        }
      } catch {
        /* keep polling; transient network errors are fine */
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [stage, run]);

  const generateCriteria = async () => {
    if (!companies) return setError("Add companies to research first.");
    setBusy(true);
    setError(null);
    try {
      const result = await api.generateIcp(prompt, companies.kind === "sample");
      setIcp(result.icp);
      setIcpSource(result.source);
      setStage("criteria");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const startResearch = async () => {
    if (!icp || !companies) return;
    setBusy(true);
    setError(null);
    try {
      const { run_id } = await api.startRun(prompt, icp, companies.urls, companies.kind === "sample");
      setRunInUrl(run_id);
      const view = await api.getRun(run_id);
      setMessages([]);
      setAgentFilter(null);
      showRun(view);
      if (view.state === "done") {
        const top = [...view.companies].sort((a, b) => (b.score ?? -1) - (a.score ?? -1))[0];
        setSelected(top?.domain ?? null);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const sendMessage = async (text: string) => {
    if (!run) return;
    setMessages((m) => [...m, { role: "user", text }]);
    setChatBusy(true);
    try {
      const result = await api.chat(run.id, text);
      setMessages((m) => [...m, { role: "assistant", text: result.reply, actions: result.actions, mode: result.mode }]);
      for (const action of result.actions) {
        if (action.type === "filter") setAgentFilter({ label: action.label, domains: action.domains });
        if (action.type === "select") setSelected(action.domain);
        if (action.type === "export") window.location.href = action.url;
      }
    } catch (e) {
      // The message stays where it was written, marked as not sent, with Retry and Edit.
      const reason = (e as Error).message || "Something went wrong.";
      setMessages((m) => m.map((msg, i) => (i === m.length - 1 && msg.role === "user" ? { ...msg, failed: reason } : msg)));
    } finally {
      setChatBusy(false);
    }
  };

  const discardMessage = (index: number) => setMessages((m) => m.filter((_, i) => i !== index));

  const retryMessage = (index: number) => {
    const text = messages[index]?.text;
    if (!text) return;
    discardMessage(index);
    sendMessage(text);
  };

  const restart = () => {
    setStage("start");
    setRun(null);
    setIcp(null);
    setMessages([]);
    setAgentFilter(null);
    setSelected(null);
    setError(null);
    setRunInUrl(null);
  };

  const companiesLabel = companies
    ? companies.kind === "sample" ? companies.label : `${companies.urls.length} companies · ${companies.label}`
    : "";

  return (
    <div className={stage === "results" ? "flex h-dvh flex-col" : "flex min-h-dvh flex-col"}>
      <header className="flex h-[52px] shrink-0 items-center gap-2.5 border-b border-[#efede8] px-5">
        <button type="button" onClick={restart} className="flex items-center gap-2.5" aria-label="Prospect Research home">
          <AgentMark />
          <span className="font-semibold">Prospect Research</span>
        </button>
        <span className="flex-1" />
        {stage === "start" && config && (
          <span className="text-[13px] text-muted-foreground">
            Up to {config.max_companies} companies per run{config.openai_enabled ? "" : " · demo mode (no API key)"}
          </span>
        )}
        {stage !== "start" && (
          <Button variant="outline" size="sm" onClick={restart}>New research</Button>
        )}
      </header>

      {stage === "start" && (
        <StartScreen
          prompt={prompt}
          onPrompt={setPrompt}
          companies={companies}
          onCompanies={setCompanies}
          demoPrompt={config?.demo.prompt ?? ""}
          demoCount={config?.demo.domains.length ?? 8}
          maxCompanies={config?.max_companies ?? 20}
          busy={busy}
          error={error}
          onSubmit={generateCriteria}
        />
      )}
      {stage === "criteria" && icp && (
        <CriteriaReview
          prompt={prompt}
          companiesLabel={companiesLabel}
          icp={icp}
          source={icpSource}
          onChange={setIcp}
          onRun={startResearch}
          onBack={() => { setStage("start"); setError(null); }}
          busy={busy}
          error={error}
        />
      )}
      {stage === "running" && run && <ResearchProgress run={run} />}
      {stage === "results" && run && (
        <ResultsWorkspace
          run={run}
          messages={messages}
          chatBusy={chatBusy}
          onSend={sendMessage}
          onRetry={retryMessage}
          onDiscard={discardMessage}
          agentFilter={agentFilter}
          onClearAgentFilter={() => setAgentFilter(null)}
          selected={selected}
          onSelect={setSelected}
        />
      )}
    </div>
  );
}
