// SPDX-License-Identifier: AGPL-3.0-or-later
import { Check, X } from "lucide-react";
import { useState } from "react";
import { boardOverview, isBoardProposal } from "./board";
import { formatCost, formatTime } from "./format";
import { format, type Locale, type Messages } from "./i18n";
import type { Proposal } from "./types";

export interface ProposalPanelProps {
  proposal: Proposal;
  locale: Locale;
  messages: Messages;
  /** Indexes of the unpaid changes the user kept checked. Paid ones are never included. */
  onAccept: (only: number[]) => void;
  onDiscard: () => void;
  onClose?: () => void;
  /** «Ask for another version» (whole-board proposals): the host throws this one away. */
  onAnother?: () => void;
  busy?: boolean;
}

export function ProposalPanel({
  proposal,
  locale,
  messages,
  onAccept,
  onDiscard,
  onClose,
  onAnother,
  busy,
}: ProposalPanelProps) {
  // Paid and already decided changes start unchecked and cannot be checked here (paid ones are
  // approved separately by the host).
  const open = (c: Proposal["changes"][number]) => !c.paid && !c.state;
  const [checked, setChecked] = useState<Set<number>>(
    () => new Set(proposal.changes.flatMap((c, i) => (open(c) ? [i] : []))),
  );
  const board = isBoardProposal(proposal.changes);
  const [review, setReview] = useState(!board);
  const toggle = (i: number) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
  const selected = [...checked]
    .filter((i) => {
      const c = proposal.changes[i];
      return c !== undefined && open(c);
    })
    .sort((a, b) => a - b);
  const overview = board ? boardOverview(proposal.changes) : null;
  const dash = messages.board.none;

  return (
    <aside
      aria-label={messages.ask.label}
      data-testid="proposal-panel"
      className="flex h-full w-[20rem] shrink-0 flex-col gap-3 border-l border-[var(--border)] bg-[var(--surface)] p-4"
    >
      <header className="flex items-center justify-between">
        <span className="font-[family-name:var(--font-mono)] text-[0.625rem] tracking-[1.5px] text-[var(--fg-muted)]">
          {board
            ? messages.board.label
            : proposal.changes.length === 1
              ? messages.proposal.titleOne
              : format(messages.proposal.title, { n: proposal.changes.length })}
        </span>
        {onClose && (
          <button
            type="button"
            aria-label={messages.proposal.close}
            onClick={onClose}
            className="text-[var(--fg-muted)]"
          >
            <X aria-hidden="true" size={16} />
          </button>
        )}
      </header>

      {overview ? (
        <section data-testid="board-overview" className="space-y-2">
          <h2 className="font-[family-name:var(--font-display)] text-[1.25rem] leading-tight">
            {overview.shots === 1
              ? messages.board.titleOne
              : format(messages.board.title, { n: overview.shots })}
          </h2>
          <dl className="text-[0.8125rem]">
            {(
              [
                [
                  messages.board.vision,
                  overview.vision
                    ? format(messages.board.visionValue, { n: overview.contrasts })
                    : dash,
                ],
                [
                  messages.board.parts,
                  overview.parts > 0
                    ? format(messages.board.partsValue, {
                        n: overview.parts,
                        time: overview.durationS != null ? formatTime(overview.durationS) : dash,
                      })
                    : dash,
                ],
                [messages.board.shots, String(overview.shots)],
                [
                  messages.board.places,
                  overview.places > 0
                    ? format(messages.board.placesValue, { n: overview.places })
                    : dash,
                ],
                [
                  messages.board.voice,
                  overview.voiceSlots > 0
                    ? format(messages.board.voiceValue, { n: overview.voiceSlots })
                    : dash,
                ],
              ] as const
            ).map(([label, value]) => (
              <div
                key={label}
                className="flex items-baseline justify-between border-b border-[var(--border)] py-1.5"
              >
                <dt className="text-[var(--fg-muted)]">{label}</dt>
                <dd className="font-[family-name:var(--font-mono)] text-[0.75rem]">{value}</dd>
              </div>
            ))}
          </dl>
          {proposal.summary && (
            <p className="text-[0.75rem] leading-snug text-[var(--fg-muted)]">{proposal.summary}</p>
          )}
        </section>
      ) : (
        <p className="text-[0.875rem] leading-snug">{proposal.summary}</p>
      )}

      {proposal.criteria.length > 0 && (
        <section className="rounded-[var(--radius-sm)] bg-[var(--bg)] p-3">
          <h3 className="mb-1.5 font-[family-name:var(--font-mono)] text-[0.625rem] tracking-[1.5px] text-[var(--fg-muted)]">
            {messages.proposal.criteria}
          </h3>
          <ul className="space-y-1 text-[0.75rem] text-[var(--fg-muted)]">
            {proposal.criteria.map((c) => (
              <li key={c}>· {c}</li>
            ))}
          </ul>
        </section>
      )}

      {board && (
        <section
          data-testid="board-not-done"
          className="rounded-[var(--radius-sm)] bg-[var(--bg)] p-3"
        >
          <h3 className="mb-1.5 font-[family-name:var(--font-mono)] text-[0.625rem] tracking-[1.5px] text-[var(--fg-muted)]">
            {messages.board.notDone}
          </h3>
          <ul className="space-y-1 text-[0.75rem] text-[var(--fg-muted)]">
            <li>· {messages.board.notDoneFrames}</li>
            <li>· {messages.board.notDoneReality}</li>
            <li>· {messages.board.notDoneVoice}</li>
          </ul>
        </section>
      )}

      <ul
        aria-label={messages.proposal.changes}
        hidden={!review}
        className="flex-1 space-y-2 overflow-y-auto"
      >
        {proposal.changes.map((c, i) => {
          const id = `chg-${proposal.id}-${i}`;
          return (
            <li key={id}>
              <label
                htmlFor={id}
                className="flex cursor-pointer items-start gap-2 rounded-[var(--radius-sm)] border border-[var(--border)] p-2.5"
              >
                <input
                  id={id}
                  type="checkbox"
                  checked={checked.has(i) && open(c)}
                  disabled={!open(c)}
                  onChange={() => toggle(i)}
                  className="mt-0.5 accent-[var(--accent)]"
                />
                <span className="min-w-0 text-[0.75rem]">
                  <span className="block text-[0.8125rem] font-medium">{c.title ?? c.op}</span>
                  <span className="block text-[var(--fg-muted)]">{c.why}</span>
                  {c.state && (
                    <span
                      data-testid="decided-label"
                      className="mt-1 block font-[family-name:var(--font-mono)] text-[0.625rem] text-[var(--fg-muted)]"
                    >
                      {c.state === "applied"
                        ? messages.proposal.applied
                        : messages.proposal.discarded}
                    </span>
                  )}
                  {c.paid && (
                    <span
                      data-testid="paid-label"
                      className="mt-1 block font-[family-name:var(--font-mono)] text-[0.625rem] text-[var(--warn)]"
                    >
                      {c.cost != null &&
                        `${format(messages.proposal.paidLabel, { cost: formatCost(c.cost, locale) })} · `}
                      {messages.proposal.paidNote}
                    </span>
                  )}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {!review && <div className="flex-1" />}

      {proposal.estimated_cost != null && (
        <div className="font-[family-name:var(--font-mono)] text-[0.6875rem] text-[var(--fg-muted)]">
          {messages.proposal.estimatedCost}: {formatCost(proposal.estimated_cost, locale)}
        </div>
      )}

      <button
        type="button"
        disabled={busy || selected.length === 0}
        onClick={() => onAccept(selected)}
        className="inline-flex items-center justify-center gap-2 rounded-[var(--radius-sm)] bg-[var(--primary)] px-3 py-2 text-[0.8125rem] font-medium text-[var(--primary-fg)] disabled:opacity-50"
      >
        <Check aria-hidden="true" size={14} />
        {selected.length === 0
          ? messages.proposal.acceptNone
          : board && selected.length === proposal.changes.filter(open).length
            ? messages.board.acceptBoard
            : selected.length === 1
              ? messages.proposal.acceptOne
              : format(messages.proposal.accept, { n: selected.length })}
      </button>
      {board && (
        <button
          type="button"
          aria-expanded={review}
          onClick={() => setReview((v) => !v)}
          className="rounded-[var(--radius-sm)] border border-[var(--control-border)] px-3 py-2 text-[0.8125rem]"
        >
          {review ? messages.board.hideReview : messages.board.review}
        </button>
      )}
      {board && onAnother && (
        <button
          type="button"
          onClick={onAnother}
          disabled={busy}
          className="text-[0.8125rem] text-[var(--fg-muted)]"
        >
          {messages.board.another}
        </button>
      )}
      <button
        type="button"
        onClick={onDiscard}
        disabled={busy}
        className="text-[0.8125rem] text-[var(--fg-muted)]"
      >
        {messages.proposal.discard}
      </button>
      <p className="text-center text-[0.6875rem] text-[var(--fg-muted)]">
        {messages.proposal.undoNote}
      </p>
    </aside>
  );
}
