"use client";

import { useEffect, useRef, useState } from "react";
import { api, type Contact, type HunterAutoDone, type RunView } from "@/lib/api";

// Keep owner-only information outside run/session objects sent to the agent.
type Overlay = { key: string; rows: Record<string, Contact> };
export type HunterAuto = { state: "running" | "done"; total: number; checked: number; summary: string | null };

/**
 * Owner-only Hunter results laid over the run's contacts, plus the automatic pass: after a
 * contact search this tab saw start (chat or button) finishes, and once `idle` (the reply is
 * in), one pass looks up the missing work emails. Results arrive one by one. Opening a session
 * or switching segments never starts one; the server also allows only one pass per search.
 */
export function useHunter(run: RunView | null, allowed: boolean,
  options: { auto?: boolean; idle?: boolean; onSummary?: (text: string) => void } = {}) {
  const id = allowed && run && run.contacts.length && run.contacts_job?.state !== "running" ? run.id : null;
  const key = id ? JSON.stringify([id, run?.contacts.map(c => [c.id, c.name, c.domain, c.email])]) : "";
  const [overlay, setOverlay] = useState<Overlay | null>(null);
  const [auto, setAuto] = useState<HunterAuto | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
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
      const rows = Object.fromEntries(contacts.filter(c => c.hunter_checked).map(c => [c.id, c]));
      setOverlay(prev => ({ key, rows: { ...rows, ...(prev?.key === key ? prev.rows : {}) } }));
    }).catch(() => { /* Keep public results available if the private cache cannot load. */ });
    return () => { active = false; };
  }, [id, key]);

  const job = run?.contacts_job ?? null;
  const jobKey = run && job ? `${run.id}:${job.started_at ?? ""}` : null;
  const runId = run?.id ?? null;
  const ready = !!(options.auto && id && job?.state === "done" && options.idle);
  useEffect(() => {
    if (runId && !firstJob.current.has(runId)) firstJob.current.set(runId, jobKey);
    // Only a search that finished after this run was first seen here, once.
    if (!ready || !id || !jobKey || firstJob.current.get(id) === jobKey || started.current.has(jobKey)) return;
    started.current.add(jobKey);
    let total = 0;
    setAuto({ state: "running", total: 0, checked: 0, summary: null });
    api.autoEmails(id, event => {
      if (event.type === "start") {
        total = event.total;
        setAuto(a => a && { ...a, total });
      } else if (event.type === "result") {
        put(event.contact);
        setAuto(a => a && { ...a, checked: a.checked + 1 });
      } else if (event.type === "error" || event.type === "skipped") {
        if (event.type === "error") setErrors(e => ({ ...e, [event.id]: event.detail }));
        setAuto(a => a && { ...a, checked: a.checked + 1 });
      } else {
        const summary = autoSummary(event, total);
        setAuto(a => a && { ...a, state: "done", summary });
        if (summary) summarize.current?.(summary);
      }
    }).catch(() => setAuto(a => a && { ...a, state: "done" }));  // manual lookups stay available
    // put depends only on key, which the pass doesn't change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, id, runId, jobKey]);

  async function check(contact: string) {
    if (!id) return;
    const row = await api.enrichEmail(id, contact);
    put(row);
    setErrors(e => {
      const rest = { ...e };
      delete rest[contact];
      return rest;
    });
  }

  const contacts = (run?.contacts ?? []).map(c => {
    const result = overlay?.key === key ? overlay.rows[c.id] : undefined;
    return result ? { ...c, email: result.email, email_status: result.email_status,
      email_source_url: result.email_source_url, email_provider: result.email_provider,
      hunter_checked: true, hunter_result: result.hunter_result } : c;
  });
  return { contacts, enabled: !!id, check, auto: id && auto ? auto : null, errors };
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
  else if (d.stopped === "provider") parts.push(`Hunter couldn’t complete the lookups: ${n(left, "person wasn’t", "people weren’t")} looked up. Retry from each contact.`);
  else if (d.stopped === "time") parts.push(`${n(left, "person wasn’t", "people weren’t")} looked up in time. Look them up from each contact.`);
  else if (unchecked) parts.push(`${n(unchecked, "more person", "more people")} can be looked up from each contact.`);
  return parts.join(" ") || null;
}
