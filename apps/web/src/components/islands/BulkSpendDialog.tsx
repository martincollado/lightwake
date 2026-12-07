// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · «Aprobar y generar todo»: ONE confirmation for a set of generations. It lists what will
// run (kind, how many, estimated cost), the total and what the month cap says, then approves and
// generates with one click. With the network off it says plainly that it only approves.
import { CircleCheck, Loader, TriangleAlert } from 'lucide-react';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { formatCost, projectCap } from '../../lib/spend.ts';
import { type BulkPlan, providerName } from '../../lib/spendBulk.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';

export type BulkCopy = Pick<Messages, 'spend' | 'common'>;

export default function BulkSpendDialog({
  plan,
  projects,
  cap,
  committed,
  networkEnabled,
  locale,
  copy,
  progress,
  error,
  onConfirm,
  onClose,
}: {
  plan: BulkPlan | null;
  /** How many projects the set spans (one call each). */
  projects: number;
  /** Cap and spend of the CURRENT month: that is the month an approval counts in. */
  cap: number | null;
  committed: number;
  networkEnabled: boolean;
  locale: Locale;
  copy: BulkCopy;
  /** While it works: how many are done of how many (null when idle). */
  progress: { done: number; n: number } | null;
  error: string | null;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const t = copy.spend;
  const b = t.bulk;
  const money = (value: number | null) => formatCost(locale, value, copy.common.notRecorded);
  const working = progress !== null;
  const approveCost = plan?.approveCost ?? 0;
  const projection = projectCap(cap, committed, approveCost);
  const fits = projection.state !== 'exceeded';
  const runOnly = plan !== null && plan.toApprove.length === 0;
  const total = plan?.totalCost ?? 0;
  const confirmLabel = runOnly
    ? fmt(b.confirmRunOnly, { cost: money(total) })
    : networkEnabled
      ? fmt(b.confirm, { cost: money(total) })
      : fmt(b.confirmOffline, { cost: money(approveCost) });
  // Nothing to do: only approved rows and no network to generate them.
  const nothing = plan === null || plan.rows.length === 0 || (runOnly && !networkEnabled);

  return (
    <Dialog open={plan !== null} onOpenChange={(open) => !open && !working && onClose()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>
          {runOnly ? b.dialogTitleRunOnly : networkEnabled ? b.dialogTitle : b.dialogTitleOffline}
        </DialogTitle>
        <DialogDescription>
          {runOnly ? b.dialogBodyRunOnly : networkEnabled ? b.dialogBody : b.dialogBodyOffline}
        </DialogDescription>

        {plan ? (
          <table className="mt-4 w-full text-sm" data-testid="bulk-plan">
            <thead>
              <tr className="label-mono text-left">
                <th className="py-1 font-normal">{b.colKind}</th>
                <th className="py-1 text-right font-normal">{b.colCount}</th>
                <th className="py-1 text-right font-normal">{b.colCost}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {plan.byKind.map((line) => (
                <tr key={line.kind}>
                  <td className="py-1.5">
                    {t.kind[line.kind as keyof typeof t.kind] ?? line.kind}
                  </td>
                  <td className="data-mono py-1.5 text-right">{line.count}</td>
                  <td className="data-mono py-1.5 text-right">{money(line.cost)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t border-border font-medium">
                <td className="py-1.5">{b.total}</td>
                <td className="data-mono py-1.5 text-right">{plan.rows.length}</td>
                <td className="data-mono py-1.5 text-right text-base">{money(total)}</td>
              </tr>
            </tfoot>
          </table>
        ) : null}

        {plan && (plan.alreadyApproved.length > 0 || projects > 1) ? (
          <p className="mt-2 text-xs text-fg-muted">
            {plan.alreadyApproved.length > 0
              ? plural(locale, b.alreadyApproved, plan.alreadyApproved.length, {
                  cost: money(
                    plan.alreadyApproved.reduce((s, r) => s + (r.estimated_cost ?? 0), 0),
                  ),
                })
              : null}
            {plan.alreadyApproved.length > 0 && projects > 1 ? ' ' : null}
            {projects > 1 ? plural(locale, b.projects, projects) : null}
          </p>
        ) : null}

        {plan && plan.blocked.length > 0 ? (
          <p
            data-testid="bulk-blocked"
            className="mt-2 flex items-start gap-2 text-xs text-warn"
            role="status"
          >
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span>
              {plan.blocked
                .map((x) =>
                  plural(locale, b.blocked, x.count, { provider: providerName(x.provider) }),
                )
                .join(' ')}
            </span>
          </p>
        ) : null}

        {!runOnly ? (
          <section
            aria-label={t.dialog.budgetBox}
            className="mt-4 rounded-md border border-accent bg-accent-soft p-3 text-sm"
          >
            <h3 className="label-mono">{t.dialog.budgetBox}</h3>
            <p className="mt-2">{fmt(b.reserves, { cost: money(approveCost) })}</p>
            {cap === null ? (
              <p className="mt-1 text-fg-muted">{t.dialog.noCapNote}</p>
            ) : (
              <>
                <dl className="mt-2 grid grid-cols-[1fr_auto] gap-y-1">
                  <dt>{t.cap}</dt>
                  <dd className="data-mono">{money(cap)}</dd>
                  <dt>{t.dialog.spent}</dt>
                  <dd className="data-mono">{money(committed)}</dd>
                  <dt>{t.dialog.afterApproval}</dt>
                  <dd className="data-mono">{money(projection.remainingAfter)}</dd>
                </dl>
                <p
                  className={`mt-2 flex items-center gap-2 font-medium ${fits ? 'text-ok' : 'text-destructive'}`}
                >
                  {fits ? (
                    <CircleCheck className="size-4" aria-hidden="true" />
                  ) : (
                    <TriangleAlert className="size-4" aria-hidden="true" />
                  )}
                  {fits ? t.dialog.fits : t.overCap}
                </p>
              </>
            )}
          </section>
        ) : null}

        <p aria-live="polite" className="mt-3 min-h-5 text-sm">
          {working ? (
            <span className="flex items-center gap-2 text-fg-muted">
              <Loader className="size-4 animate-spin" aria-hidden="true" />
              {fmt(b.progress, { done: progress.done, n: progress.n })}
            </span>
          ) : error ? (
            <span className="text-destructive">{error}</span>
          ) : null}
        </p>

        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <DialogClose asChild>
            <Button variant="outline" disabled={working}>
              {copy.common.cancel}
            </Button>
          </DialogClose>
          <Button
            data-testid="bulk-confirm"
            disabled={working || nothing || (!runOnly && !fits)}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
