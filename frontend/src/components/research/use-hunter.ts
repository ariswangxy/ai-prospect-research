"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { api, type Contact, type HunterAutoDone, type RunView } from "@/lib/api";

// Keep owner-only information outside run/session objects sent to the agent.
type Overlay = { key: string; rows: Record<string, Contact> };
export type HunterAuto = {
  kind: "auto" | "retry"; state: "running" | "done"; total: number; checked: number; summary: string | null;
  /** The pass left someone not looked up (a failure, the monthly limit): its summary says why. */
  problem?: boolean;
  /** Contacts this pass will still look up. */
  pending: string[];
};

/**
 * Owner-only Hunter results laid over the run's contacts, plus the automatic pass: after a
 * contact search this tab saw start (chat or button) finishes, and once `idle` (the reply is
 * in), one pass looks up the missing work emails. Results arrive one by one. Opening a session
 * or switching segments never starts one; the server also allows only one pass per search.
 * retry() runs the same pass over the contacts Hunter has no answer for yet; cached answers
 * are never requested again.
 */
export function useHunter(run: RunView | null, allowed: boolean,
  options: { auto?: boolean; idle?: boolean; onSummary?: (text: string) => void } = {}) {
  const id = allowed && run && run.contacts.length && run.contacts_job?.state !== "running" ? run.id : null;
  const key = id ? JSON.stringify([id, run?.contacts.map(c => [c.id, c.name, c.domain, c.email])]) : "";
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [auto, setAuto] = useState<HunterAuto | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [loads, setLoads] = useState(0);  // bumped to re-read the saved results after a pass
  const firstJob = useRef(new Map<string, string | null>());  // the search each run had when first seen
  const started = useRef(new Set<string>());
  const summarize = useRef(options.onSummary);
  useEffect(() => { summarize.current = options.onSummary; });

  const put = (row: Contact) =>
    setOverlay(prev => ({ key, rows: { ...(prev?.key === key ? prev.rows : {}), [row.id]: row } }));

  useEffect(() => {
    if (!id) return;
    let active = true;
    api.savedEmails(id).then(contacts => {
      if (!active) return;
      const saved = Object.fromEntries(contacts.filter(c => c.hunter_checked || c.hunter_skipped).map(c => [c.id, c]));
      setOverlay(prev => {
        const rows = { ...(prev?.key === key ? prev.rows : {}) };
        // The server knows best, except for an answer that arrived while it was being read.
        for (const [cid, row] of Object.entries(saved)) if (row.hunter_checked || !rows[cid]?.hunter_checked) rows[cid] = row;
        return { key, rows };
      });
    }).catch(() => { /* Keep public results available if the private cache cannot load. */ });
    return () => { active = false; };
  }, [id, key, loads]);

  /** One pass, streamed: results appear one by one; then the saved results are read again. */
  function runPass(target: string, kind: HunterAuto["kind"], announce = false) {
    let total = 0;
    const done = (contact: string) =>
      setAuto(a => a && { ...a, checked: a.checked + 1, pending: a.pending.filter(p => p !== contact) });
    setAuto({ kind, state: "running", total: 0, checked: 0, summary: null, pending: [] });
    return api.autoEmails(target, event => {
      if (event.type === "start") {
        total = event.total;
        setAuto(a => a && { ...a, total, pending: event.ids });
      } else if (event.type === "result") {
        put(event.contact);
        setErrors(e => drop(e, event.contact.id));
        done(event.contact.id);
      } else if (event.type === "error" || event.type === "skipped") {
        if (event.type === "error") setErrors(e => ({ ...e, [event.id]: event.detail }));
        done(event.id);
      } else {
        const summary = autoSummary(event, total);
        const problem = !!(event.failed || event.unchecked);
        setAuto(a => a && { ...a, state: "done", summary, problem, pending: [] });
        // The automatic pass shows in the contact search's own summary; one asked for says so too.
        if (summary && announce) summarize.current?.(summary);
      }
    }, kind).catch(() => setAuto(a => a && { ...a, state: "done", pending: [] }))  // manual lookups stay available
      .finally(() => setLoads(n => n + 1));
  }

  const job = run?.contacts_job ?? null;
  const jobKey = run && job ? `${run.id}:${job.started_at ?? ""}` : null;
  const runId = run?.id ?? null;
  const ready = !!(options.auto && id && job?.state === "done" && options.idle);
  useEffect(() => {
    if (runId && !firstJob.current.has(runId)) firstJob.current.set(runId, jobKey);
    // Only a search that finished after this run was first seen here, once.
    if (!ready || !id || !jobKey || firstJob.current.get(id) === jobKey || started.current.has(jobKey)) return;
    started.current.add(jobKey);
    runPass(id, "auto");
    // runPass depends only on key, which the pass doesn't change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, id, runId, jobKey]);

  async function check(contact: string) {
    if (!id) return;
    try {
      const row = await api.enrichEmail(id, contact);
      put(row);
      setErrors(e => drop(e, contact));
    } finally {
      setLoads(n => n + 1);  // a refused click (the limit) can change what the others say
    }
  }

  const base = run?.contacts;
  const contacts = useMemo(() => {
    const rows = overlay?.key === key ? overlay.rows : {};
    return (base ?? []).map(c => {
      const r = rows[c.id];
      if (!r) return c;
      if (!r.hunter_checked) return { ...c, hunter_skipped: r.hunter_skipped };
      return { ...c, email: r.email, email_status: r.email_status, email_source_url: r.email_source_url,
        email_provider: r.email_provider, hunter_checked: true, hunter_result: r.hunter_result };
    });
  }, [base, overlay, key]);
  const running = !!id && auto?.state === "running";
  const waiting = running ? auto!.pending : null;
  const pending = useMemo(() => new Set(waiting ?? []), [waiting]);
  const retryable = id && !running ? contacts.filter(c => c.hunter_skipped === "unchecked").length : 0;
  return {
    contacts, enabled: !!id, check, auto: id && auto ? auto : null, errors, retryable,
    /** Contacts still waiting for this pass, for the Companies table's spinners. */
    pending,
    /** announce: started from the conversation, so its summary is a note there too. */
    retry: (announce = false) => { if (id && !running) void runPass(id, "retry", announce); },
  };
}

function drop(errors: Record<string, string>, id: string) {
  if (!(id in errors)) return errors;
  const rest = { ...errors };
  delete rest[id];
  return rest;
}

/** What the pass did, from its counts. Null when there was nothing to look up. */
export function autoSummary(d: HunterAutoDone, total: number): string | null {
  if (d.already || d.disabled || !total) return null;
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  const found = d.found ?? 0, notFound = d.not_found ?? 0, failed = d.failed ?? 0, unchecked = d.unchecked ?? 0;
  const parts: string[] = [];
  if (found) {
    const kinds = [d.verified ? `${d.verified} verified` : "", d.catch_all ? `${d.catch_all} catch-all` : ""].filter(Boolean);
    parts.push(`Hunter found ${n(found, "work email", "work emails")}${kinds.length ? ` (${kinds.join(", ")})` : ""}.`);
    if (notFound) parts.push(`${n(notFound, "person has", "people have")} no address Hunter could source.`);
  } else if (notFound) {
    parts.push(`Hunter found no sourced work email for ${n(notFound, "person", "people")}.`);
  }
  const left = unchecked + failed;
  if (d.stopped === "limit") parts.push(`The monthly Hunter limit is reached${left ? `: ${n(left, "person wasn’t", "people weren’t")} looked up` : ""}.`);
  else if (d.stopped === "provider") parts.push(`Hunter couldn’t complete the lookups: ${n(left, "person wasn’t", "people weren’t")} looked up.`);
  else if (d.stopped === "time") parts.push(`${n(left, "person wasn’t", "people weren’t")} looked up in time.`);
  else if (unchecked) parts.push(`${n(unchecked, "more person", "more people")} can be looked up.`);
  return parts.join(" ") || null;
}
