"use client";

import { useEffect, useMemo } from "react";
import { createColumnHelper } from "@tanstack/react-table";
import { ArrowUpRight, X } from "lucide-react";
import type { Contact, EmailStatus, PersonaFit } from "@/lib/api";
import { cn } from "@/lib/utils";
import { DataTable, features } from "./data-table";
import { hostPath } from "./parts";

const col = createColumnHelper<typeof features, Contact>();
const FIT_RANK: Record<PersonaFit, number> = { "Decision-maker": 2, Influencer: 1, Other: 0 };
const EMAIL_RANK: Record<EmailStatus, number> = { Verified: 4, Published: 3, "Catch-all": 2, Unverified: 1, Unavailable: 0 };

export function FitWord({ fit }: { fit: PersonaFit }) {
  return <span className={fit === "Decision-maker" ? "text-app-ink" : fit === "Influencer" ? "text-app-ink2" : "text-app-ink3"}>{fit}</span>;
}

export function EmailStatusText({ status }: { status: EmailStatus }) {
  const tone = status === "Verified" ? "text-app-ok" : status === "Unavailable" ? "text-app-ink3" : status === "Published" ? "text-app-ink2" : "text-app-warn";
  return <span className={tone}>{status}</span>;
}

function ExternalLink({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}
      className={cn("inline-flex min-w-0 max-w-full items-center gap-0.5 text-app-ink2 hover:text-app-accent hover:underline", className)}
    >
      <span className="truncate">{children}</span>
      <ArrowUpRight className="size-3 shrink-0" />
    </a>
  );
}

export function PeopleTable({ contacts, selected, onSelect }: { contacts: Contact[]; selected: string | null; onSelect: (id: string) => void }) {
  const columns = useMemo(
    () =>
      col.columns([
        col.accessor("name", {
          header: "Name",
          size: 200,
          minSize: 120,
          cell: ({ row }) => <span className="truncate text-app-ink">{row.original.name}</span>,
          meta: { sticky: true },
        }),
        col.accessor("company", {
          header: "Company",
          size: 170,
          minSize: 90,
          cell: ({ row }) => <span className="truncate text-app-ink2">{row.original.company}</span>,
        }),
        col.accessor("title", {
          header: "Job title",
          size: 230,
          minSize: 100,
          cell: ({ row }) => <span className="truncate text-app-ink">{row.original.title}</span>,
        }),
        col.accessor((c) => FIT_RANK[c.persona_fit] * 1000 + c.relevance, {
          id: "fit",
          header: "Persona fit",
          size: 120,
          minSize: 90,
          cell: ({ row }) => <FitWord fit={row.original.persona_fit} />,
          meta: { title: "Inferred from title and bio" },
        }),
        col.accessor((c) => c.email ?? "", {
          id: "email",
          header: "Work email",
          size: 230,
          minSize: 100,
          cell: ({ row }) => (row.original.email ? <span className="truncate text-app-ink">{row.original.email}</span> : <span className="text-app-ink3">–</span>),
        }),
        col.accessor((c) => EMAIL_RANK[c.email_status], {
          id: "status",
          header: "Status",
          size: 104,
          minSize: 80,
          cell: ({ row }) => <EmailStatusText status={row.original.email_status} />,
          meta: { title: "Verified: confirmed by a verification service. Published: shown on a public page (not verified). Unavailable: no public address found; none is guessed." },
        }),
        col.accessor((c) => (c.linkedin ? 1 : 0), {
          id: "linkedin",
          header: "LinkedIn",
          size: 92,
          minSize: 70,
          cell: ({ row }) => (row.original.linkedin ? <ExternalLink href={row.original.linkedin}>Profile</ExternalLink> : <span className="text-app-ink3">–</span>),
        }),
        col.accessor("source_url", {
          id: "source",
          header: "Source",
          size: 200,
          minSize: 90,
          cell: ({ row }) => <ExternalLink href={row.original.source_url}>{hostPath(row.original.source_url)}</ExternalLink>,
        }),
      ]),
    [],
  );
  return (
    <DataTable
      data={contacts}
      columns={columns}
      rowId={(c) => c.id}
      rowLabel={(c) => c.name}
      selected={selected}
      onSelect={onSelect}
      initialSort={[{ id: "fit", desc: true }]}
    />
  );
}

export function ContactPanel({ contact: c, onClose }: { contact: Contact; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <aside aria-label={c.name} className="flex h-full w-full flex-col border-l border-app-line bg-app-surface motion-safe:animate-[app-in_120ms_ease-out]">
      <div className="flex items-start gap-2.5 border-b border-app-line px-4 py-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-[14px] font-medium leading-5">
            {c.name}
            {c.credentials && <span className="font-normal text-app-ink3">, {c.credentials}</span>}
          </h2>
          <p className="truncate text-[12px] text-app-ink3">
            {c.title} · {c.company}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="-mr-1 rounded p-1 text-app-ink3 hover:bg-app-line2 hover:text-app-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-app-accent/30"
        >
          <X className="size-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
        <Section label="Why relevant" note={c.basis === "AI" ? "AI inference" : "Inferred from title"}>
          <p>
            <FitWord fit={c.persona_fit} />
            <span className="text-app-ink3"> · {c.seniority}{c.department ? ` · ${c.department}` : ""}</span>
          </p>
          <p className="mt-1 text-app-ink2">{c.reason}</p>
        </Section>

        <Section label="Work email">
          {c.email ? (
            <>
              <p className="flex flex-wrap items-baseline gap-x-2">
                <a href={`mailto:${c.email}`} className="text-app-ink hover:text-app-accent hover:underline">{c.email}</a>
                <EmailStatusText status={c.email_status} />
              </p>
              {c.email_source_url && (
                <p className="mt-1 text-[12px] text-app-ink3">
                  Published on <ExternalLink href={c.email_source_url} className="text-app-ink3">{hostPath(c.email_source_url)}</ExternalLink>
                </p>
              )}
              <p className="mt-1 text-[12px] text-app-ink3">
                {c.email_status === "Verified"
                  ? `Confirmed deliverable${c.email_provider ? ` by ${c.email_provider}` : ""}.`
                  : c.email_status === "Published" ? "Shown publicly; not checked by a verification service." : null}
              </p>
            </>
          ) : (
            <>
              <EmailStatusText status="Unavailable" />
              <p className="mt-1 text-[12px] text-app-ink3">No public address found. None is guessed.</p>
            </>
          )}
        </Section>

        <Section label="LinkedIn">
          {c.linkedin ? (
            <>
              <ExternalLink href={c.linkedin}>{c.linkedin.replace(/^https:\/\/www\./, "")}</ExternalLink>
              {c.linkedin_source_url && <p className="mt-1 text-[12px] text-app-ink3">Linked from {hostPath(c.linkedin_source_url)}</p>}
            </>
          ) : (
            <p className="text-app-ink3">Not linked from the company’s website.</p>
          )}
        </Section>

        {c.bio && (
          <Section label="Background">
            <p className="text-app-ink2">{c.bio}</p>
            {c.bio_source_url && (
              <p className="mt-1 text-[12px]">
                <ExternalLink href={c.bio_source_url} className="text-app-ink3">{hostPath(c.bio_source_url)}</ExternalLink>
              </p>
            )}
          </Section>
        )}

        <Section label="Evidence">
          <p className="text-app-ink2">
            Listed as “{c.evidence.title_line}” on <ExternalLink href={c.evidence.source_url}>{hostPath(c.evidence.source_url)}</ExternalLink>
          </p>
          {c.evidence.third_party && (
            <p className="mt-1 text-[12px] text-app-ink3">Not on the company’s own site. Found by web search; the role may have changed.</p>
          )}
          <p className="mt-1 text-[12px] text-app-ink3">Researched {c.researched_on} · {c.method}</p>
        </Section>
      </div>
    </aside>
  );
}

function Section({ label, note, children }: { label: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="mb-5 last:mb-0">
      <h3 className="mb-1 flex items-baseline gap-2 text-[12px] text-app-ink3">
        {label}
        {note && <span className="text-[11px]">· {note}</span>}
      </h3>
      {children}
    </section>
  );
}
