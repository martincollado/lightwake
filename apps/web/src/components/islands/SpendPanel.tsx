// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · Spend: month selector, estimated vs actual, the cap and what is left, and every
// generation of the month with its actions. Approve opens the E9 budget dialog.
import {
  ArrowUpRight,
  Ban,
  CircleCheck,
  CircleDashed,
  CircleX,
  Layers,
  Loader,
  Minus,
  Play,
  TriangleAlert,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { groupByBatch, type SpendEntry } from '../../lib/batch.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  canApprove,
  canDiscard,
  canEdit,
  canRun,
  effectiveStatus,
  formatCost,
  formatMonth,
  monthKey,
  parseCapInput,
  recentMonths,
} from '../../lib/spend.ts';
import type { Role, SpendRow, SpendStatus, SpendSummary } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Select } from '../ui/input.tsx';
import BudgetDialog from './BudgetDialog.tsx';

export type SpendCopy = Pick<Messages, 'spend' | 'common' | 'errors' | 'batch'> & {
  access?: Pick<Messages['access'], 'blocked'>;
};

const STATUS_VIEW: Record<SpendStatus, { Icon: typeof Loader; tone: string }> = {
  budgeted: { Icon: CircleDashed, tone: 'text-accent' },
  approved: { Icon: CircleCheck, tone: 'text-info' },
  running: { Icon: Loader, tone: 'text-info' },
  completed: { Icon: CircleCheck, tone: 'text-ok' },
  failed: { Icon: CircleX, tone: 'text-destructive' },
  discarded: { Icon: Ban, tone: 'text-fg-muted' },
  external: { Icon: ArrowUpRight, tone: 'text-fg-muted' },
};

export default function SpendPanel({
  slug,
  initialSummary,
  initialRows,
  locale,
  role,
  copy,
}: {
  slug: string;
  initialSummary: SpendSummary;
  initialRows: SpendRow[];
  locale: Locale;
  role: Role | null;
  copy: SpendCopy;
}) {
  const t = copy.spend;
  const tb = copy.batch;
  const none = copy.common.notRecorded;
  const thisMonth = monthKey(new Date());
  const [summary, setSummary] = useState(initialSummary);
  const [rows, setRows] = useState(initialRows);
  // An approval counts in the current month, whichever month is on screen.
  const [current, setCurrent] = useState<SpendSummary | null>(
    initialSummary.month === thisMonth ? initialSummary : null,
  );
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [dialogRow, setDialogRow] = useState<SpendRow | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  // ADR-038 §2: under an owner-only rule an editor asks instead of approving.
  const [canSpend, setCanSpend] = useState<boolean | null>(null);
  useEffect(() => {
    browserApi()
      .settings()
      .then((settings) => setCanSpend(settings.can_spend !== false))
      .catch(() => setCanSpend(true));
  }, []);
  const [capText, setCapText] = useState(
    initialSummary.cap === null ? '' : String(initialSummary.cap).replace('.', ','),
  );

  const money = (value: number | null) => formatCost(locale, value, none);
  const months = recentMonths(new Date());
  if (!months.includes(summary.month)) months.push(summary.month);

  const describe = (error: unknown) => {
    if (error instanceof ApiError) {
      if (error.code === 'spend_owner_only') return t.ownerOnly;
      if (error.code === 'spend_user_cap') return t.userCap;
      // The daily cap is a 402 too: its code is checked first, so it is not read as the month cap.
      if (error.status === 402) return t.overCap;
      return copy.errors[error.kind] ?? t.failed;
    }
    return t.failed;
  };

  async function reload(month: string) {
    setLoading(true);
    try {
      const api = browserApi();
      const [nextSummary, nextRows, nextCurrent] = await Promise.all([
        api.spendSummary(month),
        api.spendGenerations(month),
        month === thisMonth ? null : api.spendSummary(),
      ]);
      setSummary(nextSummary);
      setRows(nextRows);
      setCurrent(nextCurrent ?? nextSummary);
      setCapText(nextSummary.cap === null ? '' : String(nextSummary.cap).replace('.', ','));
    } catch (error) {
      setMessage({ tone: 'error', text: describe(error) });
    } finally {
      setLoading(false);
    }
  }

  async function act(row: SpendRow, run: () => Promise<unknown>, done: string) {
    setBusy(row.id);
    setMessage(null);
    try {
      await run();
      await reload(summary.month);
      setMessage({ tone: 'ok', text: done });
      return true;
    } catch (error) {
      const text = describe(error);
      setMessage({ tone: 'error', text });
      setDialogError(text);
      return false;
    } finally {
      setBusy(null);
    }
  }

  async function approve() {
    if (!dialogRow) return;
    setDialogError(null);
    if (await act(dialogRow, () => browserApi().approveGeneration(slug, dialogRow.id), t.approved))
      setDialogRow(null);
  }

  async function saveCap(event: React.SyntheticEvent) {
    event.preventDefault();
    const cap = parseCapInput(capText);
    if (cap === 'invalid') {
      setMessage({ tone: 'error', text: t.capInvalid });
      return;
    }
    setMessage(null);
    try {
      await browserApi().setMonthlyCap(cap);
      await reload(summary.month);
      setMessage({ tone: 'ok', text: t.capSaved });
    } catch (error) {
      setMessage({ tone: 'error', text: describe(error) });
    }
  }

  function renderRow(row: SpendRow) {
    const status = effectiveStatus(row);
    const view = STATUS_VIEW[status];
    const cost = row.estimated_cost;
    return (
      <li key={row.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
        <div className="min-w-48 flex-1">
          <p className={`flex items-center gap-2 text-sm font-medium ${view.tone}`}>
            <view.Icon className="size-4 shrink-0" aria-hidden="true" />
            {t.status[status]}
          </p>
          <p className="mt-1 text-sm">
            {t.kind[row.kind as keyof typeof t.kind] ?? row.kind}
            <span className="data-mono text-fg-muted">
              {' · '}
              {row.provider}
              {row.model ? ` · ${row.model}` : ''}
            </span>
          </p>
          <p className="data-mono text-xs text-fg-muted">
            {row.target.shot ? fmt(t.shot, { code: row.target.shot }) : t.noTarget}
            {' · '}
            {row.project_title ?? t.noProject}
          </p>
          {row.error ? <p className="mt-1 text-xs text-destructive">{row.error}</p> : null}
        </div>
        <dl className="data-mono grid grid-cols-[auto_auto] gap-x-4 text-sm">
          <dt className="text-fg-muted">{t.colEstimated}</dt>
          <dd className="text-right">{money(cost)}</dd>
          <dt className="text-fg-muted">{t.colActual}</dt>
          <dd className="text-right">{money(row.actual_cost)}</dd>
        </dl>
        <div className="flex gap-2">
          {canApprove(row, role) ? (
            <Button
              size="sm"
              disabled={busy === row.id}
              onClick={() => {
                setDialogError(null);
                setDialogRow(row);
              }}
            >
              {canSpend === false && copy.access
                ? fmt(copy.access.blocked.requestApprovalWithCost, { cost: money(cost) })
                : fmt(t.approveWithCost, { cost: money(cost) })}
            </Button>
          ) : null}
          {row.status === 'approved' && canEdit(role) ? (
            <Button
              size="sm"
              disabled={!canRun(row, role, summary.network_enabled) || busy === row.id}
              title={summary.network_enabled ? undefined : t.runDisabled}
              onClick={() => act(row, () => browserApi().runGeneration(slug, row.id), t.ran)}
            >
              <Play aria-hidden="true" />
              {fmt(t.runWithCost, { cost: money(cost) })}
            </Button>
          ) : null}
          {canDiscard(row, role) ? (
            <Button
              size="sm"
              variant="outline"
              disabled={busy === row.id}
              onClick={() =>
                act(row, () => browserApi().discardGeneration(slug, row.id), t.discarded)
              }
            >
              {t.discard}
            </Button>
          ) : null}
        </div>
      </li>
    );
  }

  function renderGroup(group: Extract<SpendEntry, { kind: 'batch' }>) {
    const g = tb.group;
    const done = group.counts.completed ?? 0;
    const failed = group.counts.failed ?? 0;
    const discarded = group.counts.discarded ?? 0;
    const codes = group.rows
      .map((r) => r.target.shot)
      .filter(Boolean)
      .join(', ');
    return (
      <li key={group.batchId} data-testid="spend-batch" className="bg-surface-2/40">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 border-b border-border px-4 py-3">
          <div className="min-w-48 flex-1">
            <p className="flex items-center gap-2 text-sm font-medium">
              <Layers className="size-4 shrink-0 text-accent" aria-hidden="true" />
              {fmt(g.title, { n: group.size })}
            </p>
            <p className="data-mono mt-1 text-xs text-fg-muted">
              {fmt(g.progress, { done, n: group.size })}
              {failed > 0 ? ` · ${plural(locale, g.failed, failed)}` : ''}
              {discarded > 0 ? ` · ${plural(locale, g.discarded, discarded)}` : ''}
              {codes ? ` · ${fmt(g.shots, { codes })}` : ''}
            </p>
            <progress
              className="mt-2 h-1.5 w-full max-w-xs accent-[var(--accent)]"
              max={group.size}
              value={done}
              aria-label={fmt(g.progress, { done, n: group.size })}
            />
          </div>
          <dl className="data-mono grid grid-cols-[auto_auto] gap-x-4 text-sm">
            <dt className="text-fg-muted">{g.estimated}</dt>
            <dd className="text-right">{money(group.estimated)}</dd>
            <dt className="text-fg-muted">{g.actual}</dt>
            <dd className="text-right">{group.actual > 0 ? money(group.actual) : none}</dd>
          </dl>
        </div>
        <ul className="divide-y divide-border pl-4">{group.rows.map(renderRow)}</ul>
      </li>
    );
  }

  const capState =
    summary.cap === null
      ? { Icon: Minus, tone: 'text-fg-muted', label: t.capNone }
      : summary.within_cap
        ? { Icon: CircleCheck, tone: 'text-ok', label: t.capWithin }
        : { Icon: TriangleAlert, tone: 'text-destructive', label: t.capExceeded };

  return (
    <div>
      <p className="max-w-prose text-sm text-fg-muted">{t.intro}</p>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <label className="label-mono" htmlFor="spend-month">
          {t.month}
        </label>
        <Select
          id="spend-month"
          className="w-56"
          value={summary.month}
          disabled={loading}
          onChange={(event) => reload(event.target.value)}
        >
          {months.map((m) => (
            <option key={m} value={m}>
              {formatMonth(locale, m)}
            </option>
          ))}
        </Select>
      </div>

      <section className="mt-6 grid grid-cols-2 gap-4 @3xl:grid-cols-4" aria-busy={loading}>
        <Figure label={t.totalEstimated} value={money(summary.estimated_total)} />
        <Figure label={t.totalActual} value={money(summary.actual_total)} />
        <Figure label={t.cap} value={summary.cap === null ? t.noCap : money(summary.cap)} />
        <Figure
          label={t.remaining}
          value={summary.remaining === null ? copy.common.noValue : money(summary.remaining)}
          note={
            summary.remaining !== null && summary.remaining < 0
              ? fmt(t.capOver, { amount: money(-summary.remaining) })
              : undefined
          }
        />
      </section>

      <p
        className={`mt-4 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium ${capState.tone}`}
      >
        <capState.Icon className="size-4" aria-hidden="true" />
        {capState.label}
        <span className="data-mono font-normal text-fg-muted">
          · {t.committed}: {money(summary.committed)}
        </span>
      </p>
      <p className="mt-1 text-xs text-fg-muted">
        {t.pending}: <span className="data-mono">{money(summary.pending_estimated)}</span>
        {summary.unrecorded_count > 0
          ? ` · ${plural(locale, t.unrecorded, summary.unrecorded_count)}`
          : ''}
      </p>

      {summary.can_edit_cap ? (
        <form onSubmit={saveCap} className="mt-4 flex flex-wrap items-end gap-2">
          <div>
            <label className="label-mono block" htmlFor="spend-cap">
              {t.capLabel}
            </label>
            <Input
              id="spend-cap"
              className="mt-1 w-40 data-mono"
              inputMode="decimal"
              value={capText}
              onChange={(event) => setCapText(event.target.value)}
              aria-describedby="spend-cap-hint"
            />
          </div>
          <Button type="submit" variant="outline">
            {t.capSave}
          </Button>
          <p id="spend-cap-hint" className="basis-full text-xs text-fg-muted">
            {t.capHint}
          </p>
        </form>
      ) : null}

      <p
        aria-live="polite"
        className={`mt-3 min-h-5 text-sm ${message?.tone === 'error' ? 'text-destructive' : 'text-ok'}`}
      >
        {message?.text}
      </p>

      {summary.by_provider.length > 0 || summary.history.some((h) => h.committed > 0) ? (
        <div className="mt-2 grid gap-4 @3xl:grid-cols-2">
          <section className="rounded-lg border border-border bg-surface p-4">
            <h2 className="label-mono">{t.byProvider}</h2>
            <ul className="mt-2 divide-y divide-border text-sm">
              {summary.by_provider.map((p) => (
                <li key={p.provider} className="flex justify-between gap-3 py-2">
                  <span className="data-mono">{p.provider}</span>
                  <span className="data-mono text-fg-muted">
                    {money(p.estimated)} · {money(p.actual)}
                  </span>
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-lg border border-border bg-surface p-4">
            <h2 className="label-mono">{t.history}</h2>
            <ul className="mt-2 divide-y divide-border text-sm">
              {[...summary.history].reverse().map((h) => (
                <li key={h.month} className="flex justify-between gap-3 py-2">
                  <span>{formatMonth(locale, h.month)}</span>
                  <span className="data-mono">{money(h.committed)}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      ) : null}

      <h2 className="label-mono mt-8">{t.list}</h2>
      {rows.length === 0 ? (
        <p className="mt-3 rounded-lg border border-dashed border-control-border p-8 text-center text-sm text-fg-muted">
          {t.empty}
        </p>
      ) : (
        <ul className="mt-3 divide-y divide-border rounded-lg border border-border bg-surface">
          {groupByBatch(rows).map((entry) =>
            entry.kind === 'row' ? renderRow(entry.row) : renderGroup(entry),
          )}
        </ul>
      )}
      {!summary.network_enabled && rows.some((r) => r.status === 'approved') ? (
        <p className="mt-2 text-xs text-fg-muted">{t.runDisabled}</p>
      ) : null}

      <BudgetDialog
        row={dialogRow}
        cap={current?.cap ?? null}
        committed={current?.committed ?? 0}
        locale={locale}
        copy={copy}
        busy={busy !== null}
        error={dialogError}
        onApprove={approve}
        onClose={() => setDialogRow(null)}
      />
    </div>
  );
}

function Figure({
  label,
  value,
  note,
}: {
  label: string;
  value: string;
  note?: string | undefined;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <p className="label-mono">{label}</p>
      <p className="data-mono mt-2 text-2xl">{value}</p>
      {note ? <p className="mt-1 text-xs text-destructive">{note}</p> : null}
    </div>
  );
}
