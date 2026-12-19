"use client";

import { useEffect, useState } from "react";
import { api, type Contact, type RunView } from "@/lib/api";

// Keep owner-only information outside run/session objects sent to the agent.
type Overlay = { key: string; rows: Record<string, Contact> };

export function useHunter(run: RunView | null, allowed: boolean) {
  const id = allowed && run && run.contacts.length && run.contacts_job?.state !== "running" ? run.id : null;
  const key = id ? JSON.stringify([id, run?.contacts.map(c => [c.id, c.name, c.domain, c.email])]) : "";
  const [overlay, setOverlay] = useState<Overlay | null>(null);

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

  async function check(contact: string) {
    if (!id) return;
    const row = await api.enrichEmail(id, contact);
    setOverlay(prev => ({ key, rows: { ...(prev?.key === key ? prev.rows : {}), [row.id]: row } }));
  }

  const contacts = (run?.contacts ?? []).map(c => {
    const result = overlay?.key === key ? overlay.rows[c.id] : undefined;
    return result ? { ...c, email: result.email, email_status: result.email_status,
      email_source_url: result.email_source_url, email_provider: result.email_provider,
      hunter_checked: true, hunter_result: result.hunter_result } : c;
  });
  return { contacts, enabled: !!id, check };
}
