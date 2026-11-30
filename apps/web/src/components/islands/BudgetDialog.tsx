// SPDX-License-Identifier: AGPL-3.0-or-later
// E9 · Budget and approval dialog: estimated cost, what the month cap says, Approve (with its
// cost in the button) or Cancel. It approves only; generating is a separate, later step.
import { CircleCheck, Info, Send, TriangleAlert } from 'lucide-react';
import { type ReactNode, useEffect, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { approveButtonLabel, canConfirmApproval, formatCost, projectCap } from '../../lib/spend.ts';
import type { SpendRow } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';

export type BudgetCopy = Pick<Messages, 'spend' | 'common'> & {
  access?: Pick<Messages['access'], 'blocked'>;
};

export default function BudgetDialog({
  row,
  cap,
  committed,
  locale,
  copy,
  busy,
  error,
  onApprove,
  onClose,
  extra,
  title,
  body,
  targetText,
  perImage,
  totalLabel,
  actions,
  onRequested,
}: {
  row: SpendRow | null;
  /** Cap and spend of the CURRENT month: that is the month an approval counts in. */
  cap: number | null;
  committed: number;
  locale: Locale;
  copy: BudgetCopy;
  busy: boolean;
  error: string | null;
  onApprove: () => void;
  onClose: () => void;
  /** Read-only context shown under the summary (the shot sheet shows the prompts here). */
  extra?: ReactNode;
  /** A batch (E24) overrides the heading and the intro. */
  title?: string;
  body?: string;
  /** Replaces «Plano 1.1» when the budget covers several shots. */
  targetText?: string;
  /** Price per image and number of images, shown above the total when given (a batch). */
  perImage?: { label: string; price: number | null; quantity: number };
  /** Replaces the «Estimado» label of the amount (a batch shows «Coste estimado del lote»). */
  totalLabel?: string;
  /** Replaces the single approve button: a batch has two explicit actions (try with 1, all). */
  actions?: ReactNode;
  /** Someone who may not spend asks the owner instead: close WITHOUT discarding the budget. */
  onRequested?: () => void;
}) {
  const t = copy.spend;
  const none = copy.common.notRecorded;
  const estimate = row?.estimated_cost ?? null;
  const projection = projectCap(cap, committed, estimate);
  const allowed = canConfirmApproval(estimate, cap, committed);
  const money = (value: number | null) => formatCost(locale, value, none);

  // ADR-038 §2: under an owner-only rule a non-owner cannot approve; they ask for it. The page does
  // not know, so the dialog reads `can_spend` when it opens (null until then: nothing is clickable).
  const [canSpend, setCanSpend] = useState<boolean | null>(null);
  const [requested, setRequested] = useState(false);
  const [asking_, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const budgeted = row?.status === 'budgeted';
  const closed = row === null;
  useEffect(() => {
    if (closed) {
      setRequested(false);
      return;
    }
    let cancelled = false;
    browserApi()
      .settings()
      .then((settings) => !cancelled && setCanSpend(settings.can_spend !== false))
      .catch(() => !cancelled && setCanSpend(true)); // the API still refuses an approval
    return () => {
      cancelled = true;
    };
  }, [closed]);
  const blocked = copy.access?.blocked;
  // The daily cap refuses an approval just like the owner-only rule: both end in asking the owner.
  const capReached = error === t.userCap;
  // Under the owner-only rule the owner-only text wins; the cap text is for a capped editor.
  const capOnly = capReached && canSpend !== false;
  const asking = (canSpend === false || capReached) && budgeted && blocked !== undefined;

  return (
    <Dialog open={row !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{title ?? t.dialog.title}</DialogTitle>
        <DialogDescription>{body ?? t.dialog.body}</DialogDescription>

        {row ? (
          <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm">
            <dt className="label-mono">{t.dialog.provider}</dt>
            <dd className="data-mono">
              {row.provider}
              {row.model ? ` · ${row.model}` : ''}
            </dd>
            <dt className="label-mono">{t.dialog.kind}</dt>
            <dd>{t.kind[row.kind as keyof typeof t.kind] ?? row.kind}</dd>
            <dt className="label-mono">{t.dialog.target}</dt>
            <dd className="data-mono">
              {targetText ??
                (row.target.shot ? fmt(t.shot, { code: row.target.shot }) : t.noTarget)}
              {row.project_title ? ` · ${row.project_title}` : ''}
            </dd>
            {perImage ? (
              <>
                <dt className="label-mono">{perImage.label}</dt>
                <dd className="data-mono">
                  {money(perImage.price)} × {perImage.quantity}
                </dd>
              </>
            ) : null}
            <dt className="label-mono">{totalLabel ?? t.dialog.estimated}</dt>
            <dd className="data-mono text-base font-medium">{money(estimate)}</dd>
          </dl>
        ) : null}

        {extra}

        <section
          aria-label={t.dialog.budgetBox}
          className="mt-4 rounded-md border border-accent bg-accent-soft p-3 text-sm"
        >
          <h3 className="label-mono">{t.dialog.budgetBox}</h3>
          {cap === null ? (
            <p className="mt-2 text-fg-muted">{t.dialog.noCapNote}</p>
          ) : (
            <dl className="mt-2 grid grid-cols-[1fr_auto] gap-y-1">
              <dt>{t.cap}</dt>
              <dd className="data-mono">{money(cap)}</dd>
              <dt>{t.dialog.spent}</dt>
              <dd className="data-mono">{money(committed)}</dd>
              <dt>{t.dialog.afterApproval}</dt>
              <dd className="data-mono">{money(projection.remainingAfter)}</dd>
            </dl>
          )}
          {estimate === null ? (
            <p className="mt-2 flex items-center gap-2 text-warn">
              <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
              {t.dialog.noEstimate}
            </p>
          ) : projection.state === 'exceeded' ? (
            <p className="mt-2 flex items-center gap-2 text-destructive">
              <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
              {t.dialog.overBy}
            </p>
          ) : projection.state === 'within' ? (
            <p className="mt-2 flex items-center gap-2 text-ok">
              <CircleCheck className="size-4 shrink-0" aria-hidden="true" />
              {t.dialog.fits}
            </p>
          ) : null}
        </section>

        {asking && blocked ? (
          <section
            aria-label={blocked.ownerOnlyTitle}
            className="mt-3 flex gap-3 rounded-md border border-border bg-surface-2 p-3 text-sm"
          >
            <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden="true" />
            <div>
              <h3 className="font-medium">
                {capOnly ? blocked.userCapTitle : blocked.ownerOnlyTitle}
              </h3>
              <p className="mt-1 text-fg-muted">
                {requested
                  ? blocked.requested
                  : capOnly
                    ? blocked.userCapBody
                    : blocked.ownerOnlyBody}
              </p>
            </div>
          </section>
        ) : null}

        <p aria-live="polite" className="mt-3 min-h-5 text-sm text-destructive">
          {error ?? askError}
        </p>

        <div className="mt-3 flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="ghost">{copy.common.cancel}</Button>
          </DialogClose>
          {asking && blocked ? (
            requested ? (
              <Button onClick={onRequested ?? onClose}>{copy.common.close}</Button>
            ) : (
              <Button
                onClick={() => {
                  // the request is real: the owner finds it in their bell (ADR-038 v2); asking twice
                  // returns the same request, so a retry after a failure is safe
                  if (!row?.project_slug) return setRequested(true);
                  setAsking(true);
                  setAskError(null);
                  browserApi()
                    .requestApproval(row.project_slug, row.id)
                    .then(() => setRequested(true))
                    .catch(() => setAskError(t.requestFailed))
                    .finally(() => setAsking(false));
                }}
                disabled={estimate === null || asking_}
              >
                <Send aria-hidden="true" />
                {estimate === null
                  ? blocked.requestApproval
                  : fmt(blocked.requestApprovalWithCost, { cost: money(estimate) })}
              </Button>
            )
          ) : (
            (actions ?? (
              <Button onClick={onApprove} disabled={busy || !allowed || canSpend === null}>
                {approveButtonLabel(t.approveWithCost, t.approve, locale, estimate, none)}
              </Button>
            ))
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
