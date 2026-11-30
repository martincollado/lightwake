// SPDX-License-Identifier: AGPL-3.0-or-later
import { Check, Loader2, Sparkles } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import type { Messages } from "./i18n";
import type { SentenceStep } from "./types";

export interface FromSentenceProps {
  messages: Messages;
  /** The sentence of an earlier try, put back in the box (e.g. after «ask for another version»). */
  initial?: string;
  busy?: boolean;
  /** Steps of the running turn, oldest first; the last one is the active one. */
  steps?: SentenceStep[];
  /** Why the last try gave no board: a question from the assistant, or a failure. */
  notice?: { kind: "reply" | "error"; text?: string } | null;
  onSubmit: (sentence: string) => void;
}

/**
 * E25 · the empty canvas: «Tell the project in one sentence». The sentence goes to the Writer,
 * whose answer arrives as a board of ghost nodes. Enter sends, Shift+Enter breaks the line.
 */
export function FromSentence({
  messages,
  initial = "",
  busy,
  steps = [],
  notice,
  onSubmit,
}: FromSentenceProps) {
  const [value, setValue] = useState(initial);
  const ref = useRef<HTMLTextAreaElement>(null);
  const t = messages.sentence;

  useEffect(() => {
    ref.current?.focus();
  }, []);

  const send = () => {
    const text = value.trim();
    if (text && !busy) onSubmit(text);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    send();
  };

  return (
    <form
      onSubmit={submit}
      aria-label={t.title}
      data-testid="from-sentence"
      className="nodrag nopan pointer-events-auto w-[min(760px,calc(100%-48px))] rounded-[var(--radius)] border border-[var(--control-border)] bg-[var(--surface)] p-5 shadow-[0_10px_30px_rgba(0,0,0,0.4)]"
    >
      <div className="mb-3 flex items-center gap-2 font-[family-name:var(--font-mono)] text-[0.625rem] tracking-[1.5px] text-[var(--accent)]">
        <Sparkles aria-hidden="true" size={16} />
        <span>{t.label}</span>
      </div>
      <h2 className="font-[family-name:var(--font-display)] text-[1.375rem] leading-tight">
        {t.title}
      </h2>
      <p className="mt-1 mb-3 text-[0.8125rem] text-[var(--fg-muted)]">{t.hint}</p>
      <textarea
        ref={ref}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={onKeyDown}
        placeholder={t.placeholder}
        aria-label={t.title}
        disabled={busy}
        rows={3}
        maxLength={2000}
        className="w-full resize-none rounded-[var(--radius-sm)] border border-[var(--control-border)] bg-[var(--bg)] p-3 text-[1rem] leading-snug text-[var(--fg)] outline-none placeholder:text-[var(--fg-muted)] focus:border-[var(--accent)] disabled:opacity-60"
      />

      {notice && (
        <p
          role={notice.kind === "error" ? "alert" : "status"}
          data-testid="from-sentence-notice"
          className={`mt-2 text-[0.75rem] ${notice.kind === "error" ? "text-[var(--destructive)]" : "text-[var(--fg-muted)]"}`}
        >
          {notice.kind === "error" ? t.error : notice.text || t.tooShort}
        </p>
      )}

      {busy && (
        <ol
          aria-label={t.steps}
          data-testid="from-sentence-steps"
          className="mt-3 space-y-1 text-[0.75rem] text-[var(--fg-muted)]"
        >
          {steps.length === 0 && (
            <li className="flex items-center gap-2">
              <Loader2 aria-hidden="true" size={12} className="animate-spin" />
              {t.working}
            </li>
          )}
          {steps.map((step, i) => {
            const active = i === steps.length - 1;
            return (
              <li
                key={step.id}
                data-state={active ? "active" : "done"}
                className="flex items-center gap-2"
              >
                {active ? (
                  <Loader2 aria-hidden="true" size={12} className="animate-spin" />
                ) : (
                  <Check aria-hidden="true" size={12} className="text-[var(--ok)]" />
                )}
                {step.text}
              </li>
            );
          })}
        </ol>
      )}

      <div className="mt-3 flex justify-end">
        <button
          type="submit"
          disabled={busy || value.trim() === ""}
          className="inline-flex items-center gap-2 rounded-[var(--radius-sm)] bg-[var(--primary)] px-4 py-2 text-[0.8125rem] font-medium text-[var(--primary-fg)] disabled:opacity-50"
        >
          <Sparkles aria-hidden="true" size={14} />
          {t.submit}
        </button>
      </div>
    </form>
  );
}
