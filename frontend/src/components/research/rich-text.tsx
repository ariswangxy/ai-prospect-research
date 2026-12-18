import { Fragment, type ReactNode } from "react";

/**
 * The little Markdown the agent writes: paragraphs, "- " and "1. " lists, **bold**, and links,
 * either [label](https://…) or a bare https:// address. Everything is rendered as React text, so
 * no HTML from the reply reaches the page; only http(s) links become clickable, and they open in
 * a new tab without the page's referrer. The server already turns links to sites the research
 * never saw into plain text.
 */
const INLINE = /\[([^\]\n]{1,200})\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>"')\]]+)|\*\*([^*\n]+?)\*\*/g;
const BULLET = /^\s*(?:[-*•]|\d{1,2}[.)])\s+/;

function safeUrl(raw: string): string | null {
  try {
    const url = new URL(raw);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

function Anchor({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="break-words text-app-accent underline decoration-app-accent/40 underline-offset-2 hover:decoration-app-accent">
      {children}
    </a>
  );
}

export function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const [whole, label, url, bare, bold] = m;
    if (label !== undefined && url !== undefined) {
      const href = safeUrl(url);
      out.push(href ? <Anchor key={at} href={href}>{label}</Anchor> : label);
    } else if (bare !== undefined) {
      const trail = bare.match(/[.,;:!?]+$/)?.[0] ?? "";  // sentence punctuation isn't part of the address
      const core = bare.slice(0, bare.length - trail.length);
      const href = safeUrl(core);
      out.push(href ? <Anchor key={at} href={href}>{core}</Anchor> : core, trail);
    } else if (bold !== undefined) {
      out.push(<strong key={at} className="font-semibold">{bold}</strong>);
    } else {
      out.push(whole);
    }
    last = at + whole.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Block = { kind: "p"; lines: string[] } | { kind: "ul" | "ol"; items: string[] };

function blocks(text: string): Block[] {
  const out: Block[] = [];
  for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.replace(/^#{1,6}\s+/, "");  // a stray heading reads as a plain line
    const last = out.at(-1);
    if (!line.trim()) {
      out.push({ kind: "p", lines: [] });
      continue;
    }
    if (BULLET.test(line)) {
      const kind = /^\s*\d/.test(line) ? "ol" : "ul";
      const item = line.replace(BULLET, "");
      if (last && last.kind === kind) last.items.push(item);
      else out.push({ kind, items: [item] });
    } else if (last && last.kind === "p") last.lines.push(line);
    else out.push({ kind: "p", lines: [line] });
  }
  return out.filter((b) => (b.kind === "p" ? b.lines.length > 0 : b.items.length > 0));
}

/** A reply from the agent, with its links, bold and lists rendered. */
export function RichText({ text, className }: { text: string; className?: string }) {
  return (
    <div className={className}>
      {blocks(text).map((b, i) =>
        b.kind === "p" ? (
          <p key={i} className="mt-1.5 first:mt-0">
            {b.lines.map((line, j) => (
              <Fragment key={j}>
                {j > 0 && <br />}
                {inline(line)}
              </Fragment>
            ))}
          </p>
        ) : b.kind === "ul" ? (
          <ul key={i} className="mt-1.5 list-disc pl-5 first:mt-0">
            {b.items.map((item, j) => <li key={j}>{inline(item)}</li>)}
          </ul>
        ) : (
          <ol key={i} className="mt-1.5 list-decimal pl-5 first:mt-0">
            {b.items.map((item, j) => <li key={j}>{inline(item)}</li>)}
          </ol>
        ),
      )}
    </div>
  );
}
