// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · Spend: month selector, estimated vs actual, the cap and what is left, and every
// generation of the month with its actions. Approve opens the E9 budget dialog. «Aprobar y generar
// todo» (per project, per batch, or over a selection) is ONE confirmation that approves the set and
// generates it straight away, one at a time (BulkSpendDialog).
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
  X,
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
import {
  type BulkPlan,
  bulkPlan,
  chunks,
  idsByProject,
  isBulkable,
  pruneSelection,
  RUN_CHUNK,
  toggle,
} from '../../lib/spendBulk.ts';
import type { Role, SpendRow, SpendStatus, SpendSummary } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Select } from '../ui/input.tsx';
import BudgetDialog from './BudgetDialog.tsx';
import BulkSpendDialog from './BulkSpendDialog.tsx';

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
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulk, setBulk] = useState<BulkPlan | null>(null);
  const [bulkProgress, setBulkProgress] = useState<{ done: number; n: number } | null>(null);
  const [bulkError, setBulkError] = useState<string | null>(null);
  // Outcomes of the grouped actions, shown next to the bar that started them (not at the top).
  const [bulkNote, setBulkNote] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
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

  /** Reloads the month; returns the fresh rows (null when it failed and said so). */
  async function reload(month: string): Promise<SpendRow[] | null> {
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
      setSelected((prev) => pruneSelection(prev, nextRows));
      setCurrent(nextCurrent ?? nextSummary);
      setCapText(nextSummary.cap === null ? '' : String(nextSummary.cap).replace('.', ','));
      return nextRows;
    } catch (error) {
      setMessage({ tone: 'error', text: describe(error) });
      return null;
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

  const tk = t.bulk;
  const editor = canEdit(role);
  const selectedRows = rows.filter((r) => selected.has(r.id) && isBulkable(r));
  const selectedPlan = bulkPlan(selectedRows);

  /** The label of a «todo» button: what one click does and costs, from the set's state. */
  function bulkButton(plan: BulkPlan, selection: boolean) {
    if (plan.toApprove.length === 0) return fmt(tk.generateAll, { cost: money(plan.totalCost) });
    if (!summary.network_enabled)
      return fmt(selection ? tk.approveSelectedOffline : tk.approveAllOffline, {
        cost: money(plan.approveCost),
      });
    return fmt(selection ? tk.approveSelected : tk.approveAll, { cost: money(plan.totalCost) });
  }

  /** Approving needs the right to spend; generating what is approved does not. */
  const bulkAllowed = (plan: BulkPlan) =>
    plan.rows.length > 0 &&
    (plan.toApprove.length > 0 ? canSpend !== false : summary.network_enabled);

  function openBulk(plan: BulkPlan) {
    if (plan.rows.length === 0) return;
    setBulkError(null);
    setBulk(plan);
  }

  /** After a stop or an error the dialog stays open on what is still left of the same set, so
   * a second click goes on from there instead of re-sending ids that are no longer budgeted. */
  async function keepOpen(plan: BulkPlan, text: string) {
    const ids = new Set(plan.rows.map((r) => r.id));
    const fresh = await reload(summary.month);
    const left = fresh ? bulkPlan(fresh.filter((r) => ids.has(r.id))) : plan;
    if (left.rows.length === 0) {
      setBulk(null);
      setBulkNote({ tone: 'error', text });
      return;
    }
    setBulk(left);
    setBulkError(text);
  }

  /** ONE yes for the set (one call per project), then the run, one at a time with progress,
   * stopping at the first failure. Whatever happens, the list is reloaded to show what is true. */
  async function confirmBulk() {
    if (!bulk) return;
    const api = browserApi();
    const plan = bulk;
    setBulkError(null);
    setBulkNote(null);
    setBulkProgress({ done: 0, n: plan.rows.length });
    let done = 0;
    try {
      for (const [project, ids] of idsByProject(plan.toApprove)) await api.approveSet(project, ids);
      if (!summary.network_enabled) {
        await reload(summary.month);
        setBulk(null);
        setSelected(new Set());
        setBulkNote({ tone: 'ok', text: plural(locale, tk.approvedOnly, plan.toApprove.length) });
        return;
      }
      for (const [project, ids] of idsByProject(plan.rows)) {
        for (const part of chunks(ids, RUN_CHUNK)) {
          const result = await api.runSet(project, part);
          done += result.ran.filter((r) => r.status === 'completed').length;
          setBulkProgress({ done, n: plan.rows.length });
          const failed = result.ran.find((r) => r.status !== 'completed');
          if (failed) {
            const why = failed.error ? fmt(tk.reason, { error: failed.error }) : null;
            await keepOpen(
              plan,
              [plural(locale, tk.done, done), tk.stopped, why].filter(Boolean).join(' '),
            );
            return;
          }
        }
      }
      await reload(summary.month);
      setBulk(null);
      setSelected(new Set());
      setBulkNote({ tone: 'ok', text: plural(locale, tk.done, done) });
    } catch (error) {
      // an approval may have gone through even if the run did not
      await keepOpen(plan, describe(error));
    } finally {
      setBulkProgress(null);
    }
  }

  async function discardSelected() {
    if (selectedRows.length === 0) return;
    setBusy('bulk');
    setBulkNote(null);
    let n = 0;
    try {
      for (const [project, ids] of idsByProject(selectedRows)) {
        n += (await browserApi().discardSet(project, ids)).discarded?.length ?? 0;
      }
      setSelected(new Set());
      setBulkNote({ tone: 'ok', text: plural(locale, tk.discardedN, n) });
    } catch (error) {
      setBulkNote({ tone: 'error', text: describe(error) });
    } finally {
      await reload(summary.month);
      setBusy(null);
    }
  }

  function selectBox(ids: string[], label: string) {
    const all = ids.length > 0 && ids.every((id) => selected.has(id));
    return (
      // the label widens the target: a 16 px box is easy to miss on a long list
      <label className="-m-2 flex cursor-pointer p-2">
        <input
          type="checkbox"
          className="size-4 shrink-0 cursor-pointer accent-[var(--accent)]"
          aria-label={label}
          checked={all}
          disabled={busy !== null || bulkProgress !== null}
          onChange={() =>
            setSelected((prev) => {
              if (ids.length === 1) return toggle(prev, ids[0] as string);
              const next = new Set(prev);
              for (const id of ids) {
                if (all) next.delete(id);
                else next.add(id);
              }
              return next;
            })
          }
        />
      </label>
    );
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
        {editor ? (
          <span className="flex w-4 self-start pt-0.5">
            {isBulkable(row) ? selectBox([row.id], tk.selectRow) : null}
          </span>
        ) : null}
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
    const plan = bulkPlan(group.rows);
    return (
      <li key={group.batchId} data-testid="spend-batch" className="bg-surface-2/40">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 border-b border-border px-4 py-3">
          {editor ? (
            <span className="flex w-4 self-start pt-0.5">
              {plan.rows.length > 0
                ? selectBox(
                    plan.rows.map((r) => r.id),
                    tk.selectGroup,
                  )
                : null}
            </span>
          ) : null}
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
          {editor && bulkAllowed(plan) ? (
            <Button
              size="sm"
              data-testid="bulk-group"
              disabled={busy !== null || bulkProgress !== null}
              onClick={() => openBulk(plan)}
            >
              <Play aria-hidden="true" />
              {bulkButton(plan, false)}
            </Button>
          ) : null}
        </div>
        <ul className="divide-y divide-border pl-4">{group.rows.map(renderRow)}</ul>
      </li>
    );
  }

  function renderBulkBar() {
    const own = bulkPlan(rows.filter((r) => r.project_slug === slug));
    const title = rows.find((r) => r.project_slug === slug)?.project_title;
    const ownerOnly =
      canSpend === false && (own.toApprove.length > 0 || selectedPlan.toApprove.length > 0);
    if (own.rows.length === 0 && selected.size === 0) return null;
    return (
      <div
        data-testid="spend-bulk-bar"
        className="mt-3 flex min-h-16 flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-accent bg-accent-soft px-4 py-3"
      >
        {selectedRows.length > 0 ? (
          <>
            <p className="data-mono text-sm font-medium">
              {plural(locale, tk.selected, selectedRows.length)}
            </p>
            <div className="ml-auto flex flex-wrap gap-2">
              {bulkAllowed(selectedPlan) ? (
                <Button
                  size="sm"
                  data-testid="bulk-selected"
                  disabled={busy !== null || bulkProgress !== null}
                  onClick={() => openBulk(selectedPlan)}
                >
                  <Play aria-hidden="true" />
                  {bulkButton(selectedPlan, true)}
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="outline"
                data-testid="bulk-discard"
                disabled={busy !== null || bulkProgress !== null}
                onClick={discardSelected}
              >
                {tk.discardSelected}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null || bulkProgress !== null}
                onClick={() => setSelected(new Set())}
              >
                <X aria-hidden="true" />
                {tk.clearSelection}
              </Button>
            </div>
          </>
        ) : (
          <>
            <div className="min-w-48 flex-1">
              <p className="label-mono">
                {fmt(tk.projectLabel, { month: formatMonth(locale, summary.month) })}
              </p>
              <p className="mt-1 text-sm">
                {title ? `${title} · ` : ''}
                <span className="data-mono text-fg-muted">
                  {own.byKind
                    .map((l) => `${l.count} × ${t.kind[l.kind as keyof typeof t.kind] ?? l.kind}`)
                    .join(' · ')}
                </span>
              </p>
            </div>
            {bulkAllowed(own) ? (
              <Button
                data-testid="bulk-project"
                disabled={busy !== null || bulkProgress !== null}
                onClick={() => openBulk(own)}
              >
                <Play aria-hidden="true" />
                {bulkButton(own, false)}
              </Button>
            ) : null}
          </>
        )}
        {ownerOnly ? <p className="basis-full text-xs text-fg-muted">{tk.ownerOnlyHint}</p> : null}
      </div>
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
      {editor ? renderBulkBar() : null}
      {bulkNote ? (
        <p
          aria-live="polite"
          data-testid="bulk-note"
          className={`mt-2 text-sm ${bulkNote.tone === 'error' ? 'text-destructive' : 'text-ok'}`}
        >
          {bulkNote.text}
        </p>
      ) : null}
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

      <BulkSpendDialog
        plan={bulk}
        projects={bulk ? idsByProject(bulk.rows).size : 0}
        cap={current?.cap ?? null}
        committed={current?.committed ?? 0}
        networkEnabled={summary.network_enabled}
        locale={locale}
        copy={copy}
        progress={bulkProgress}
        error={bulkError}
        onConfirm={confirmBulk}
        onClose={() => setBulk(null)}
      />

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
