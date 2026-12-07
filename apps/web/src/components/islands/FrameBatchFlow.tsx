// SPDX-License-Identifier: AGPL-3.0-or-later
// E24 · «Generar N viñetas» from the canvas selection. Two steps, both explicit:
//   1. pick the style references from the library (optional) → «Calcular el coste» makes the
//      batch budget. That estimates only: nothing is sent and nothing is spent.
//   2. the budget dialog (the shared BudgetDialog) with per-image price, N, total and what is
//      left of the cap, and two separate buttons: «Probar con 1» (approves and generates just
//      the first) and «Generar las N». Cancelling discards what has not run.
// Nothing here runs by itself: every paid call is behind one of those clicks. The run goes to the
// worker's queue (E2E-08): the dialog polls the batch until it is done, and closing it while the
// queue works leaves the queue alone (the rest shows in Gasto).
import { useEffect, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import {
  type BatchOut,
  batchStep,
  MAX_STYLE_REFERENCES,
  openImageIds,
  toggleReference,
} from '../../lib/batch.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { type LibraryReference, referencesClient } from '../../lib/references.ts';
import { canConfirmApproval, formatCost } from '../../lib/spend.ts';
import { anyActive, POLL_MS } from '../../lib/spendRun.ts';
import type { SpendRow, SpendSummary } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import BudgetDialog from './BudgetDialog.tsx';

export type FrameBatchCopy = Pick<Messages, 'batch' | 'spend' | 'common' | 'errors'> & {
  access?: Pick<Messages['access'], 'blocked'>;
};

export default function FrameBatchFlow({
  slug,
  codes,
  locale,
  copy,
  onClose,
}: {
  slug: string;
  /** The selected shots; null keeps the flow closed. */
  codes: string[] | null;
  locale: Locale;
  copy: FrameBatchCopy;
  /** `reload` is true when frames were generated, so the canvas should show them. */
  onClose: (reload: boolean) => void;
}) {
  const t = copy.batch;
  const [library, setLibrary] = useState<LibraryReference[] | null>(null);
  const [libraryError, setLibraryError] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [batch, setBatch] = useState<BatchOut | null>(null);
  const [summary, setSummary] = useState<SpendSummary | null>(null);
  const [busy, setBusy] = useState<'estimate' | 'trial' | 'all' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [trialAsset, setTrialAsset] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<string | null>(null);
  // The run is in the queue: progress shows, and closing no longer discards anything.
  const [waiting, setWaiting] = useState<{ done: number; n: number } | null>(null);
  // Each run and each close or reopen takes a new token: a poll whose token is stale stops and
  // touches nothing, so a reopened flow never gets the state of an earlier one.
  const token = useRef(0);
  useEffect(
    () => () => {
      token.current += 1;
    },
    [],
  );

  const open = codes !== null && codes.length > 0;
  const money = (value: number | null) => formatCost(locale, value, copy.common.notRecorded);

  // Fresh state every time the flow opens, and the library only then.
  useEffect(() => {
    if (!open) return;
    setPicked([]);
    setBatch(null);
    setError(null);
    setTrialAsset(null);
    setOutcome(null);
    setWaiting(null);
    token.current += 1;
    setLibrary(null);
    setLibraryError(false);
    let cancelled = false;
    referencesClient(browserApi())
      .library()
      .then((refs) => !cancelled && setLibrary(refs))
      .catch(() => !cancelled && setLibraryError(true));
    return () => {
      cancelled = true;
    };
  }, [open]);

  const describe = (e: unknown, fallback: string) => {
    if (e instanceof ApiError) {
      if (e.code === 'spend_owner_only') return copy.spend.ownerOnly;
      if (e.code === 'spend_user_cap') return copy.spend.userCap;
      // The daily cap is a 402 too: its code is checked first, so it is not read as the month cap.
      if (e.status === 402) return copy.spend.overCap;
      return copy.errors[e.kind] ?? fallback;
    }
    return fallback;
  };

  async function estimate() {
    if (!codes) return;
    setBusy('estimate');
    setError(null);
    try {
      const api = browserApi();
      // The summary first: a failure there must not leave a budget behind.
      const current = await api.spendSummary();
      const assets = (library ?? []).filter((r) => picked.includes(r.id)).map((r) => r.asset);
      setBatch(await api.budgetBatch(slug, { shots: codes, reference_asset_ids: assets }));
      setSummary(current);
    } catch (e) {
      setError(describe(e, t.estimateFailed));
    } finally {
      setBusy(null);
    }
  }

  /** `first` approves and runs only the first image (the test); otherwise all that is left. */
  async function go(first: boolean) {
    if (!batch) return;
    const api = browserApi();
    const mine = ++token.current;
    const stale = () => token.current !== mine;
    const before = batchStep(batch);
    setBusy(first ? 'trial' : 'all');
    setError(null);
    setOutcome(null);
    try {
      let current = batch;
      if (first || before.budgeted.length > 0) {
        current = await api.approveBatch(slug, batch.batch_id, first);
        setBatch(current);
        setSummary(await api.spendSummary());
      }
      if (!summary?.network_enabled) {
        setOutcome(t.approvedOnly);
        return;
      }
      // queued: the worker generates at the provider's pace; follow the batch until it is done
      current = (await api.runBatch(slug, batch.batch_id)).batch;
      setBatch(current);
      const count = (b: BatchOut) => b.items.filter((i) => i.status === 'completed').length;
      setWaiting({ done: count(current), n: current.count });
      while (anyActive(current.items) && !stale()) {
        await new Promise((resolve) => window.setTimeout(resolve, POLL_MS));
        if (stale()) return;
        try {
          current = await api.batch(slug, batch.batch_id);
        } catch {
          continue; // a missed poll: ask again
        }
        setBatch(current);
        setWaiting({ done: count(current), n: current.count });
      }
      if (stale()) return;
      setSummary(await api.spendSummary());
      if (first) setTrialAsset(current.items[0]?.run?.asset_id ?? null);
      const stopped = current.items.some(
        (i) => i.status === 'failed' || (i.status === 'approved' && i.run?.state === 'stopped'),
      );
      setOutcome(
        [fmt(t.done, { done: count(current), n: current.count }), stopped ? t.stopped : null]
          .filter(Boolean)
          .join(' '),
      );
    } catch (e) {
      setError(describe(e, t.runFailed));
      // the approval may have gone through even if the run did not: show what is true now
      try {
        setBatch(await api.batch(slug, batch.batch_id));
        setSummary(await api.spendSummary());
      } catch {
        // keep what is on screen
      }
    } finally {
      if (!stale()) {
        setBusy(null);
        setWaiting(null);
      }
    }
  }

  /** Close: what never went to the queue is discarded, so no estimate lingers as pending. While
   * the queue is working nothing is discarded, and an image a run stopped (a refused key) stays
   * approved, to generate or retry from Gasto as the outcome says. */
  async function close() {
    if (waiting !== null) {
      token.current += 1;
      onClose(true);
      return;
    }
    if (busy !== null) return;
    const generated = batch?.items.some((i) => i.status === 'completed') ?? false;
    const open = batch ? openImageIds(batch) : [];
    if (open.length > 0) {
      try {
        await browserApi().discardSet(slug, open);
      } catch {
        setError(t.discardFailed);
      }
    }
    onClose(generated);
  }

  if (!open) return null;

  const step = batch ? batchStep(batch) : null;
  const cap = summary?.cap ?? null;
  const committed = summary?.committed ?? 0;
  const networkEnabled = summary?.network_enabled ?? false;
  const nothingLeft = step !== null && step.generateCount === 0;
  const row: SpendRow | null =
    batch && step
      ? {
          id: batch.batch_id,
          project_id: null,
          project_slug: slug,
          project_title: null,
          provider: batch.provider,
          model: batch.model,
          kind: 'image',
          target: {},
          status: 'budgeted',
          external: false,
          estimated_cost: step.approveCost,
          actual_cost: null,
          cost_unit: batch.unit,
          created_at: null,
          approved_at: null,
          error: null,
        }
      : null;
  const tryOk = step?.trialCost != null && canConfirmApproval(step.trialCost, cap, committed);
  const allOk =
    step !== null &&
    (step.approveCost === 0 || canConfirmApproval(step.approveCost, cap, committed)) &&
    (step.budgeted.length > 0 || networkEnabled);

  return (
    <>
      <Dialog
        open={batch === null}
        onOpenChange={(next) => !next && busy === null && onClose(false)}
      >
        <DialogContent closeLabel={copy.common.close} className="max-w-xl">
          <DialogTitle>{fmt(t.pickTitle, { n: codes?.length ?? 0 })}</DialogTitle>
          <DialogDescription>{t.pickBody}</DialogDescription>
          <p className="label-mono mt-4">{t.refsHeading}</p>
          <p className="mt-1 text-xs text-fg-muted">
            {fmt(t.refsHint, { max: MAX_STYLE_REFERENCES })}
          </p>
          {libraryError ? (
            <p role="alert" className="mt-3 text-sm text-destructive">
              {t.refsLoadFailed}
            </p>
          ) : library === null ? (
            <p className="mt-3 text-sm text-fg-muted">{t.refsLoading}</p>
          ) : library.length === 0 ? (
            <p className="mt-3 text-sm text-fg-muted">
              {t.refsEmpty}{' '}
              <a className="underline" href="/referencias">
                {t.refsOpenLibrary}
              </a>
            </p>
          ) : (
            <ul className="mt-3 grid max-h-64 grid-cols-3 gap-2 overflow-y-auto sm:grid-cols-4">
              {library.map((ref) => {
                const on = picked.includes(ref.id);
                const full = !on && picked.length >= MAX_STYLE_REFERENCES;
                return (
                  <li key={ref.id}>
                    <button
                      type="button"
                      aria-pressed={on}
                      disabled={full}
                      title={full ? t.refsFull : ref.title}
                      onClick={() => setPicked((cur) => toggleReference(cur, ref.id))}
                      className={`block w-full overflow-hidden rounded-md border text-left disabled:opacity-40 ${
                        on ? 'border-accent ring-2 ring-accent' : 'border-border'
                      }`}
                    >
                      <FrameImage
                        src={assetUrl(ref.asset)}
                        alt={ref.title}
                        loading="lazy"
                        boxClassName="aspect-video h-auto w-full"
                      />
                      <span className="block truncate px-1.5 py-1 text-xs">
                        {ref.title || copy.common.noValue}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="mt-2 text-xs text-fg-muted" aria-live="polite">
            {picked.length === 0 ? t.refsNone : plural(locale, t.refsCount, picked.length)}
          </p>
          <p aria-live="polite" className="mt-2 min-h-5 text-sm text-destructive">
            {error}
          </p>
          <div className="mt-3 flex justify-end gap-2">
            <DialogClose asChild>
              <Button variant="ghost" disabled={busy !== null}>
                {copy.common.cancel}
              </Button>
            </DialogClose>
            <Button disabled={busy !== null || library === null} onClick={() => void estimate()}>
              {busy === 'estimate' ? t.estimating : t.estimate}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <BudgetDialog
        row={row}
        cap={cap}
        committed={committed}
        locale={locale}
        copy={copy}
        busy={busy !== null}
        error={error}
        onApprove={() => undefined}
        onClose={() => void close()}
        onRequested={() => onClose(false)}
        title={t.dialogTitle}
        body={fmt(t.dialogBody, { n: batch?.count ?? 0 })}
        targetText={plural(locale, t.shots, batch?.count ?? 0)}
        perImage={
          batch && step
            ? { label: t.perImage, price: batch.per_image, quantity: step.generateCount }
            : undefined
        }
        totalLabel={t.total}
        extra={
          batch && step ? (
            <div className="mt-4 space-y-3 text-sm">
              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5">
                <dt className="label-mono">{t.shotsLine}</dt>
                <dd className="data-mono">{batch.items.map((i) => i.target.shot).join(' · ')}</dd>
                <dt className="label-mono">{t.style}</dt>
                <dd>
                  {batch.references.length > 0
                    ? plural(locale, t.styleValueRefs, batch.references.length)
                    : t.styleValue}
                </dd>
                <dt className="label-mono">{t.format}</dt>
                <dd className="data-mono">16:9</dd>
              </dl>
              <p className="text-xs text-fg-muted">{t.note}</p>
              {trialAsset ? (
                <figure>
                  <FrameImage
                    src={assetUrl(trialAsset)}
                    alt={t.trialResult}
                    boxClassName="aspect-video h-auto w-full rounded-md border border-border"
                  />
                  <figcaption className="mt-1 text-xs text-fg-muted">{t.trialDone}</figcaption>
                </figure>
              ) : null}
              {!networkEnabled && !nothingLeft ? <p className="text-warn">{t.networkOff}</p> : null}
              {waiting ? (
                <p role="status" className="text-fg-muted" data-testid="batch-waiting">
                  {fmt(t.progress, waiting)} {t.queuedHint}
                </p>
              ) : null}
              {outcome ? (
                <p role="status" className="text-ok">
                  {outcome}
                </p>
              ) : null}
            </div>
          ) : null
        }
        actions={
          step === null ? undefined : nothingLeft ? (
            <Button
              onClick={() => onClose(batch?.items.some((i) => i.status === 'completed') ?? false)}
            >
              {t.closeAndReload}
            </Button>
          ) : (
            <>
              {step.trialAvailable ? (
                <Button
                  variant="outline"
                  title={t.tryOneHint}
                  disabled={busy !== null || !tryOk}
                  onClick={() => void go(true)}
                >
                  {busy === 'trial' ? t.generating : fmt(t.tryOne, { cost: money(step.trialCost) })}
                </Button>
              ) : null}
              <Button disabled={busy !== null || !allOk} onClick={() => void go(false)}>
                {busy === 'all'
                  ? t.generating
                  : fmt(step.remainingLabel ? t.generateRest : t.generateAll, {
                      n: step.generateCount,
                      cost: money(step.approveCost),
                    })}
              </Button>
            </>
          )
        }
      />
    </>
  );
}
