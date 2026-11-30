// SPDX-License-Identifier: AGPL-3.0-or-later
// The budget, approval and progress of an AI spec-sheet search (ADR-031 §6 bis). The approval is a
// separate click from asking (ADR-013) and its button carries the cost (DESIGN.md). The sheet to
// review is not drawn here: when the search finishes the parent shows `GearModelReview`.
import { CircleAlert, CircleCheck, Info, LoaderCircle, TriangleAlert } from 'lucide-react';
import type { FormatLocale } from '../../lib/format.ts';
import {
  buttonWithCost,
  costText,
  type EnrichPhase,
  type EnrichReason,
  type FlowMode,
} from '../../lib/gearEnrich.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';

type Copy = Messages['gear']['enrich'];

/** The sentence that says why the search is off; shown beside the disabled button. */
export const reasonText = (copy: Copy, reason: EnrichReason | null): string =>
  reason ? copy.reason[reason] : copy.unavailableTitle;

function Note({
  tone,
  children,
}: {
  tone: 'warn' | 'error' | 'ok' | 'muted';
  children: React.ReactNode;
}) {
  const Icon =
    tone === 'ok'
      ? CircleCheck
      : tone === 'error'
        ? CircleAlert
        : tone === 'warn'
          ? TriangleAlert
          : Info;
  const color =
    tone === 'ok'
      ? 'text-ok'
      : tone === 'error'
        ? 'text-destructive'
        : tone === 'warn'
          ? 'text-warn'
          : 'text-fg-muted';
  return (
    <p
      role={tone === 'error' ? 'alert' : 'status'}
      className={`flex items-start gap-2 text-sm ${color}`}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}

export default function EnrichBox({
  phase,
  mode,
  copy,
  locale,
  query,
  pollFailed,
  approveFailed,
  elapsedS,
  noValue,
  onApprove,
  onDiscard,
  onReset,
}: {
  phase: EnrichPhase;
  mode: FlowMode;
  copy: Copy;
  locale: FormatLocale;
  /** What is being searched, echoed in the budget box. */
  query: string;
  pollFailed: boolean;
  approveFailed: boolean;
  elapsedS: number;
  /** The catalogue's «no value» dash. */
  noValue: string;
  onApprove: () => void;
  onDiscard: () => void;
  /** Back to the start (after an end state). */
  onReset: () => void;
}) {
  const t = copy;
  const back = (
    <div className="mt-3 flex justify-end">
      <Button type="button" variant="outline" size="sm" onClick={onReset}>
        {t.end.back}
      </Button>
    </div>
  );

  switch (phase.kind) {
    case 'idle':
    case 'review':
      return null;
    case 'budgeting':
      return (
        <p role="status" className="flex items-center gap-2 text-sm text-fg-muted">
          <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
          {t.budgeting}
        </p>
      );
    case 'budgeted':
    case 'approving': {
      const busy = phase.kind === 'approving';
      const gen = phase.generation;
      const estimate = phase.estimate ?? gen.estimated_cost;
      // What was budgeted, not what the field says now.
      const budgeted =
        typeof gen.target.gear_model_query === 'string' ? gen.target.gear_model_query : query;
      return (
        <section
          aria-label={mode === 'firmware' ? t.budget.firmwareTitle : t.budget.title}
          className="rounded-md border border-accent bg-accent-soft p-4 text-sm"
        >
          <h3 className="font-display text-base text-fg">
            {mode === 'firmware' ? t.budget.firmwareTitle : t.budget.title}
          </h3>
          <p className="mt-1 text-fg-muted">
            {mode === 'firmware' ? t.budget.firmwareBody : t.budget.body}
          </p>
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5">
            <dt className="label-mono">{t.budget.provider}</dt>
            <dd className="data-mono min-w-0">
              {gen.provider}
              {gen.model ? (
                <span className="block text-xs text-fg-muted [overflow-wrap:anywhere]">
                  {gen.model}
                </span>
              ) : null}
            </dd>
            <dt className="label-mono">{t.budget.query}</dt>
            <dd className="min-w-0 [overflow-wrap:anywhere]">{budgeted}</dd>
            <dt className="label-mono">{t.budget.estimated}</dt>
            <dd className="data-mono text-base font-medium">
              {costText(locale, estimate) || noValue}
            </dd>
          </dl>
          <p className="mt-2 text-xs text-fg-muted">{t.budget.upperBound}</p>
          {approveFailed ? (
            <p role="alert" className="mt-2 text-sm text-destructive">
              {t.budget.approveFailed}
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onDiscard} disabled={busy}>
              {t.budget.discard}
            </Button>
            <Button type="button" onClick={onApprove} disabled={busy}>
              {busy
                ? t.budget.approving
                : buttonWithCost(t.budget.approve, t.budget.approvePlain, locale, estimate)}
            </Button>
          </div>
        </section>
      );
    }
    case 'running':
      return (
        <section
          className="rounded-md border border-border bg-surface-2 p-4 text-sm"
          aria-live="polite"
        >
          <p className="flex items-center gap-2 font-medium text-fg">
            <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
            {mode === 'firmware' ? t.progress.firmware : t.progress.running}
            <span className="data-mono ml-auto text-xs font-normal text-fg-muted">
              {fmt(t.progress.elapsed, { s: elapsedS })}
            </span>
          </p>
          <p className="mt-2 text-xs text-fg-muted">
            {mode === 'firmware' ? t.progress.firmwareHint : t.progress.hint}
          </p>
          {pollFailed ? (
            <p role="alert" className="mt-2 text-xs text-warn">
              {t.end.pollFailed}
            </p>
          ) : null}
        </section>
      );
    case 'timeout':
      return (
        <div>
          <Note tone="warn">{mode === 'firmware' ? t.end.firmwareTimeout : t.end.timeout}</Note>
          {back}
        </div>
      );
    case 'failed':
      return (
        <div>
          <Note tone="error">{mode === 'firmware' ? t.end.firmwareFailed : t.end.failed}</Note>
          {back}
        </div>
      );
    case 'no_fields':
      return (
        <div>
          <Note tone="warn">{mode === 'firmware' ? t.end.firmwareNoFields : t.end.noFields}</Note>
          {back}
        </div>
      );
    case 'store_failed':
      return (
        <div>
          <Note tone="error">{t.end.storeFailed}</Note>
          {back}
        </div>
      );
    case 'error':
      return (
        <div>
          <Note tone="error">{t.end.error}</Note>
          {back}
        </div>
      );
    case 'discarded':
      return (
        <div>
          <Note tone="muted">{t.end.discarded}</Note>
          {back}
        </div>
      );
    case 'done':
      return (
        <div>
          <Note tone="ok">{t.end.firmwareDone}</Note>
        </div>
      );
    case 'unavailable':
      return (
        <div>
          <Note tone="warn">
            {mode === 'firmware'
              ? reasonText(t, phase.reason)
              : `${reasonText(t, phase.reason)} ${t.manualInstead}`}
          </Note>
          {back}
        </div>
      );
  }
}
