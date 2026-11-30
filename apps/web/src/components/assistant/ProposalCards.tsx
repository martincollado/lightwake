// SPDX-License-Identifier: AGPL-3.0-or-later
// One card per change, accepted or discarded one at a time (ADR-025 §5). States: pending,
// `✓ aplicada`, `○ descartada · Deshacer` and `✕ no se puede aplicar: motivo`. A paid change shows
// its cost on the button and is never preselected: there is no "accept all" and no autofocus.
// Every button here is secondary (outline or ghost): each screen has one primary action.
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { type Card, type CardAction, type Cost, isPaid } from './assistantModel.ts';

type Copy = Messages['assistant']['card'];

export function formatCost(locale: Locale, cost: Cost): string {
  try {
    return new Intl.NumberFormat(locale, { style: 'currency', currency: cost.currency }).format(
      cost.amount,
    );
  } catch {
    return `${cost.amount} ${cost.currency}`;
  }
}

export function ProposalCard({
  card,
  copy,
  locale,
  busy,
  onAction,
}: {
  card: Card;
  copy: Copy;
  locale: Locale;
  busy: boolean;
  onAction: (action: CardAction) => void;
}) {
  const cost = card.cost ? formatCost(locale, card.cost) : null;
  const paid = isPaid(card);
  const reason = card.reason
    ? (copy.reasons[card.reason as keyof typeof copy.reasons] ?? null)
    : null;

  if (card.state === 'applied') {
    return (
      <li className="border-border text-fg-muted flex items-start gap-2 rounded-md border px-3 py-2 text-xs">
        <span className="text-ok data-mono shrink-0 uppercase tracking-[1.5px]">
          <span aria-hidden="true">✓</span> {copy.applied}
        </span>
        <span className="min-w-0 [overflow-wrap:anywhere]">{card.title}</span>
      </li>
    );
  }

  if (card.state === 'discarded') {
    return (
      <li className="border-border text-fg-muted flex flex-wrap items-center gap-x-2 rounded-md border px-3 py-1.5 text-xs">
        <span className="data-mono shrink-0 uppercase tracking-[1.5px]">
          <span aria-hidden="true">○</span> {copy.discarded}
        </span>
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{card.title}</span>
        <Button type="button" variant="ghost" size="sm" onClick={() => onAction('undo')}>
          {copy.undo}
        </Button>
      </li>
    );
  }

  if (card.state === 'error') {
    return (
      <li className="border-destructive text-destructive rounded-md border px-3 py-2 text-xs">
        <p className="m-0 [overflow-wrap:anywhere]">
          <span aria-hidden="true">✕</span>{' '}
          {reason ? fmt(copy.cannot, { reason }) : copy.cannotNoReason}
        </p>
        <p className="text-fg-muted m-0 mt-1 [overflow-wrap:anywhere]">{card.title}</p>
      </li>
    );
  }

  return (
    <li
      className={cn(
        'border-accent bg-accent-soft/40 rounded-md border border-dashed p-3',
        busy && 'opacity-70',
      )}
    >
      <p className="text-accent data-mono m-0 text-[0.625rem] uppercase tracking-[1.5px]">
        <span aria-hidden="true">◆</span> {copy.label}
        {paid ? <span className="text-warn"> · {copy.paid}</span> : null}
      </p>
      <p className="m-0 mt-1 text-sm font-medium [overflow-wrap:anywhere]">{card.title}</p>
      {card.why ? (
        <p className="text-fg-muted m-0 mt-1 text-xs [overflow-wrap:anywhere]">{card.why}</p>
      ) : null}
      {card.criterion ? (
        <p className="label-mono m-0 mt-2 text-[0.625rem] [overflow-wrap:anywhere]">
          {copy.criterion} · {card.criterion}
        </p>
      ) : null}
      {cost ? (
        <p className="data-mono text-warn m-0 mt-2 text-xs">{fmt(copy.cost, { cost })}</p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() => onAction('accept')}
        >
          {busy ? copy.working : cost ? fmt(copy.acceptPaid, { cost }) : copy.accept}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={busy}
          onClick={() => onAction('discard')}
        >
          {copy.discard}
        </Button>
      </div>
    </li>
  );
}
