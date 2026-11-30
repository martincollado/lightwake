// SPDX-License-Identifier: AGPL-3.0-or-later
import { Pencil, RotateCw, Sparkles, TriangleAlert } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { format, type Messages } from "./i18n";

/**
 * Why a request did not go: it failed (the generic line), a guardrail refused it (`blocked`, with
 * the coarse reason the API gives) or the guardrail itself could not run (`notChecked`).
 */
export type AskFailure =
  | { kind: "failed" }
  | { kind: "blocked"; reason: "secrets" | "other" | null }
  | { kind: "notChecked" };

/**
 * What a failed «ask» is, from the problem the host's API threw (`code`, and `context.reason` for a
 * refusal): the host's error is read by shape, so this package needs no import of it.
 */
export function askFailureOf(error: unknown): AskFailure {
  const problem = error as { code?: unknown; context?: { reason?: unknown } } | null;
  if (problem?.code === "guardrail_error") return { kind: "notChecked" };
  if (problem?.code === "guardrail_blocked") {
    const reason = problem.context?.reason;
    return { kind: "blocked", reason: reason === "secrets" || reason === "other" ? reason : null };
  }
  return { kind: "failed" };
}

export interface AskBarProps {
  messages: Messages;
  /** Number of selected nodes; 0 = the whole board. */
  selectionCount: number;
  busy?: boolean;
  error?: boolean;
  /** More than `error` says: a refusal by a guardrail gets its own notice and action. */
  failure?: AskFailure | null;
  onSubmit: (request: string) => void;
}

/** «Ask the canvas»: context chip, input and the ⌘K / Ctrl+K shortcut. */
export function AskBar({ messages, selectionCount, busy, error, failure, onSubmit }: AskBarProps) {
  const [value, setValue] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  // what was asked, for «Editar el mensaje» and «Reintentar» (the box is cleared on submit)
  const last = useRef("");
  const refused = failure?.kind === "blocked" || failure?.kind === "notChecked";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        ref.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const text = value.trim();
    if (!text || busy) return;
    last.current = text;
    onSubmit(text);
    setValue("");
  };

  const context =
    selectionCount === 0
      ? messages.ask.contextBoard
      : selectionCount === 1
        ? messages.ask.contextSelectionOne
        : format(messages.ask.contextSelection, { n: selectionCount });

  return (
    <form
      onSubmit={submit}
      aria-label={messages.ask.label}
      className="pointer-events-auto w-[min(760px,calc(100%-32px))] rounded-[var(--radius)] shadow-[0_10px_30px_rgba(0,0,0,0.4)] border border-[var(--control-border)] bg-[var(--surface)] p-3"
    >
      <div className="mb-2 flex items-center gap-2">
        <span
          data-testid="context-chip"
          className="rounded-full border border-[var(--accent)] bg-[var(--accent-soft)] px-2.5 py-0.5 text-[0.6875rem] text-[var(--accent)]"
        >
          {context}
        </span>
        {error && !refused && (
          <span role="alert" className="text-[0.6875rem] text-[var(--destructive)]">
            {messages.ask.error}
          </span>
        )}
      </div>
      {error && failure && refused && (
        <div
          role="alert"
          className="mb-2 flex flex-wrap items-center gap-2 rounded-[var(--radius)] border border-[var(--warn)] px-2.5 py-1.5 text-[0.75rem] text-[var(--fg)]"
        >
          <TriangleAlert aria-hidden="true" size={14} className="text-[var(--warn)]" />
          <span className="min-w-0 flex-1">
            {failure.kind === "notChecked"
              ? messages.ask.notChecked
              : failure.reason === "secrets"
                ? messages.ask.blockedSecrets
                : messages.ask.blockedOther}
          </span>
          {failure.kind === "blocked" ? (
            <button
              type="button"
              onClick={() => {
                // the text goes back to the box and the focus with it
                setValue(last.current);
                ref.current?.focus();
              }}
              className="inline-flex h-7 items-center gap-1.5 rounded-md border border-[var(--control-border)] px-2.5 text-[0.75rem] font-medium hover:bg-[var(--surface-2)] focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:outline-none"
            >
              <Pencil aria-hidden="true" size={12} />
              {messages.ask.edit}
            </button>
          ) : (
            <button
              type="button"
              disabled={busy || last.current === ""}
              onClick={() => onSubmit(last.current)}
              className="inline-flex h-7 items-center gap-1.5 rounded-md border border-[var(--control-border)] px-2.5 text-[0.75rem] font-medium hover:bg-[var(--surface-2)] focus-visible:ring-2 focus-visible:ring-[var(--accent)] focus-visible:outline-none disabled:opacity-50"
            >
              <RotateCw aria-hidden="true" size={12} />
              {messages.ask.retry}
            </button>
          )}
        </div>
      )}
      <div className="flex items-center gap-2">
        <Sparkles aria-hidden="true" size={16} className="text-[var(--accent)]" />
        <input
          ref={ref}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder={busy ? messages.ask.thinking : messages.ask.placeholder}
          aria-label={messages.ask.label}
          disabled={busy}
          className="nodrag min-w-0 flex-1 bg-transparent text-[0.875rem] text-[var(--fg)] outline-none placeholder:text-[var(--fg-muted)]"
        />
        <kbd
          title={messages.ask.shortcut}
          className="rounded border border-[var(--border)] px-1.5 font-[family-name:var(--font-mono)] text-[0.625rem] text-[var(--fg-muted)]"
        >
          ⌘K
        </kbd>
        <button type="submit" className="sr-only">
          {messages.ask.send}
        </button>
      </div>
    </form>
  );
}
