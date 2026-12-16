"use client";

import { useLayoutEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowUp,
  Check,
  CloudOff,
  Loader2,
  Pencil,
  RotateCcw,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { ChatAction, ChatMessage } from "@/lib/api";
import { AgentMark } from "./marks";

/** A suggested prompt: a short `label` on the chip, the full `text` it sends. */
export interface Prompt {
  label: string;
  text: string;
  icon: LucideIcon;
}

interface Props {
  messages: ChatMessage[];
  busy: boolean;
  onSend: (text: string) => void;
  onRetry: (index: number) => void;
  onDiscard: (index: number) => void;
  suggestions: Prompt[];
  /** Company names by domain, for receipts like "Opened Plancorp". */
  names: Record<string, string>;
}

// Every turn shares one rhythm: 12px above and below, so turns sit 24px apart.
const TURN = "py-3";

export function ChatDock({ messages, busy, onSend, onRetry, onDiscard, suggestions, names }: Props) {
  const [text, setText] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // Receipts only land with a stamp for replies that arrive now, not ones reloaded with the run.
  const [freshFrom] = useState(messages.length);

  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, busy]);

  const send = (value: string) => {
    if (!value.trim() || busy) return;
    onSend(value.trim());
    setText("");
  };

  const edit = (index: number) => {
    setText(messages[index].text);
    onDiscard(index);
    inputRef.current?.focus();
  };

  // Like the welcome's prompts, they're there to start the conversation, and go once it has.
  const showSuggestions = !busy && !messages.some((m) => m.role === "user");
  const hasConversation = messages.length > 0 || busy;

  return (
    <div className="relative shrink-0 bg-background px-5 pb-5">
      {/* The table passes softly behind the dock's edge rather than ending at a line. */}
      <div aria-hidden className="pointer-events-none absolute inset-x-0 -top-6 h-6 bg-gradient-to-t from-background to-transparent" />
      <div className="mx-auto flex w-full max-w-[760px] flex-col">
        {hasConversation && (
          <div className="relative">
            <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 z-10 h-5 bg-gradient-to-b from-background to-transparent" />
            <div ref={scrollRef} className="max-h-[min(28vh,240px)] overflow-y-auto pt-3" aria-live="polite">
              {messages.map((m, i) =>
                m.role === "user" ? (
                  m.failed ? (
                    <FailedMessage key={i} text={m.text} reason={m.failed} onRetry={() => onRetry(i)} onEdit={() => edit(i)} />
                  ) : (
                    <UserMessage key={i} text={m.text} />
                  )
                ) : (
                  <AssistantMessage key={i} message={m} names={names} fresh={i >= freshFrom} />
                ),
              )}
              {busy && <TypingDots />}
            </div>
          </div>
        )}

        {showSuggestions && suggestions.length > 0 && (
          <div className="flex flex-wrap justify-center gap-1 pb-2 pt-3">
            {suggestions.map((s) => (
              <PromptChip key={s.text} prompt={s} onPick={() => send(s.text)} />
            ))}
          </div>
        )}

        <div className={cn(hasConversation || showSuggestions ? "pt-2" : "pt-4")}>
          <Composer ref={inputRef} value={text} onChange={setText} onSend={() => send(text)} sending={busy} />
        </div>
      </div>
    </div>
  );
}

/** The person's own words: a soft bubble on the right. */
function UserMessage({ text }: { text: string }) {
  return (
    <div className={cn(TURN, "flex justify-end")}>
      <p className="max-w-[80%] whitespace-pre-wrap rounded-xl bg-secondary px-3.5 py-2 text-[14px] leading-[22px]">{text}</p>
    </div>
  );
}

/** The agent's turn: its mark in the gutter, centred on the first line, and the reply unboxed beside it. */
function AgentTurn({ children }: { children: React.ReactNode }) {
  return (
    <div className={cn(TURN, "flex gap-3")}>
      <div className="flex h-[22px] shrink-0 items-center">
        <AgentMark size={22} />
      </div>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

function AssistantMessage({ message, names, fresh }: { message: ChatMessage; names: Record<string, string>; fresh: boolean }) {
  // Blank lines become paragraph gaps rather than a full empty line.
  const paragraphs = message.text.split(/\n\s*\n/).map((t) => t.trim()).filter(Boolean);
  const actions = message.actions ?? [];
  return (
    <AgentTurn>
      <div className="flex flex-col gap-2.5">
        {paragraphs.map((t, i) => (
          <p key={i} className="whitespace-pre-wrap text-[14px] leading-[22px]">{t}</p>
        ))}
      </div>
      {actions.length > 0 && (
        <div className="mt-2.5 flex flex-col gap-1.5">
          {actions.map((a, i) => (
            <Receipt key={i} action={a} names={names} pop={fresh} delay={i * 80} />
          ))}
        </div>
      )}
      {message.mode === "offline" && (
        <p className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
          <CloudOff className="size-3.5" strokeWidth={1.75} />
          Offline answer · without an API key only common questions are understood
        </p>
      )}
    </AgentTurn>
  );
}

/** What each action becomes once it has happened: a receipt line with a check that lands like a stamp. */
function Receipt({ action, names, pop, delay }: { action: ChatAction; names: Record<string, string>; pop: boolean; delay: number }) {
  const plural = (n: number) => `${n} ${n === 1 ? "company" : "companies"}`;
  const [verb, detail] =
    action.type === "filter"
      ? ["Filtered the table", `${action.label} · ${plural(action.domains.length)}`]
      : action.type === "select"
        ? ["Opened", names[action.domain] ?? action.domain]
        : ["Exported to CSV", plural(action.count)];
  return (
    <div className="flex items-start gap-2 text-[13px] leading-[18px]">
      <span
        className={cn(
          "inline-flex size-[18px] shrink-0 items-center justify-center rounded-full bg-[#2f8a4f] text-white",
          pop && "motion-safe:animate-[stamp_360ms_cubic-bezier(0.34,1.56,0.64,1)_both]",
        )}
        style={pop ? { animationDelay: `${120 + delay}ms` } : undefined}
      >
        <Check className="size-[11px]" strokeWidth={3} />
      </span>
      <span className="min-w-0">
        <span className="font-medium">{verb}</span>
        <span className="text-muted-foreground"> · {detail}</span>
      </span>
    </div>
  );
}

/** The agent is working: its mark, beside three dots breathing in turn. */
function TypingDots() {
  return (
    <AgentTurn>
      <div className="flex h-[22px] items-center gap-1.5 px-1" role="status">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            aria-hidden
            className="size-1.5 rounded-full bg-muted-foreground opacity-50 motion-safe:animate-[breathe_1.32s_ease-in-out_infinite]"
            style={{ animationDelay: `${i * 160}ms` }}
          />
        ))}
        <span className="sr-only">Checking the research…</span>
      </div>
    </AgentTurn>
  );
}

/** A message that got no answer: it stays where it was written, with what went wrong and a way forward. */
function FailedMessage({ text, reason, onRetry, onEdit }: { text: string; reason: string; onRetry: () => void; onEdit: () => void }) {
  return (
    <div className={cn(TURN, "flex flex-col items-end")} role="alert">
      <p className="max-w-[80%] whitespace-pre-wrap rounded-xl bg-secondary px-3.5 py-2 text-[14px] leading-[22px] opacity-70">{text}</p>
      <div className="mt-1.5 flex max-w-[440px] flex-col items-start">
        <p className="flex items-start gap-1.5 text-[13px] leading-[18px] text-muted-foreground">
          <AlertCircle className="mt-0.5 size-3.5 shrink-0 text-destructive" />
          <span>
            <span className="font-medium text-destructive">Not sent. </span>
            {reason}
          </span>
        </p>
        <div className="-ml-1 mt-0.5 flex items-center">
          <InlineAction label="Retry" icon={RotateCcw} onClick={onRetry} />
          <InlineAction label="Edit" icon={Pencil} onClick={onEdit} />
        </div>
      </div>
    </div>
  );
}

function InlineAction({ label, icon: Icon, onClick }: { label: string; icon: LucideIcon; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] transition-colors hover:bg-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      <Icon className="size-3.5" strokeWidth={2} />
      {label}
    </button>
  );
}

/** A suggested prompt: a light label with an icon that leans in under the pointer. No border. */
function PromptChip({ prompt, onPick }: { prompt: Prompt; onPick: () => void }) {
  const Icon = prompt.icon;
  return (
    <button
      type="button"
      onClick={onPick}
      title={prompt.text}
      aria-label={`${prompt.label}. Sends: ${prompt.text}`}
      className="group inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[13px] text-muted-foreground transition-colors duration-150 hover:bg-secondary hover:text-foreground active:bg-[#ebe9e3] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      <Icon
        className="size-3.5 transition-transform duration-200 ease-out group-hover:-rotate-6 group-hover:scale-110"
        strokeWidth={1.75}
      />
      {prompt.label}
    </button>
  );
}

/**
 * The composer: a white field lifted off the page by a soft drop, with the send button inside on
 * the right. One line to start, it grows with the text to 132px and then scrolls. Enter sends,
 * Shift+Enter starts a new line. Focus darkens the border and adds a faint halo.
 */
function Composer({
  ref,
  value,
  onChange,
  onSend,
  sending,
}: {
  ref: React.Ref<HTMLTextAreaElement>;
  value: string;
  onChange: (t: string) => void;
  onSend: () => void;
  sending: boolean;
}) {
  const canSend = value.trim().length > 0 && !sending;
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSend();
      }}
      className={cn(
        "flex min-h-[56px] items-end gap-2 rounded-xl border border-border bg-card py-1.5 pl-3.5 pr-2",
        "shadow-[0_1px_2px_0_rgba(31,30,27,0.04),0_8px_24px_-12px_rgba(31,30,27,0.14)]",
        "transition-[border-color,box-shadow] duration-200 ease-out",
        "focus-within:border-foreground/25 focus-within:shadow-[0_1px_2px_0_rgba(31,30,27,0.04),0_8px_24px_-12px_rgba(31,30,27,0.14),0_0_0_4px_rgba(31,30,27,0.06)]",
      )}
    >
      <label htmlFor="chat-input" className="sr-only">Ask about these results</label>
      <textarea
        ref={ref}
        id="chat-input"
        rows={1}
        value={value}
        maxLength={4000}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (canSend) onSend();
          }
        }}
        placeholder="Ask about these results…"
        className="field-sizing-content max-h-[132px] min-h-[42px] flex-1 resize-none overflow-y-auto bg-transparent px-1 py-2.5 text-[14px] leading-[22px] outline-none placeholder:text-muted-foreground"
      />
      <button
        type="submit"
        disabled={!canSend}
        aria-label={sending ? "Sending" : "Send"}
        aria-busy={sending}
        className={cn(
          "mb-[5px] inline-flex size-8 shrink-0 items-center justify-center rounded-lg transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
          canSend ? "bg-foreground text-background hover:bg-foreground/90 active:scale-95" : "bg-secondary text-[#a3a19a]",
        )}
      >
        {sending ? (
          <Loader2 className="size-4 text-muted-foreground motion-safe:animate-spin" />
        ) : (
          <ArrowUp className="size-4" strokeWidth={2.25} />
        )}
      </button>
    </form>
  );
}
