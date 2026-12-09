// SPDX-License-Identifier: AGPL-3.0-or-later
// E18 · Spend: month selector, estimated vs actual, the cap and what is left, and every
// generation of the month with its actions. Approve opens the E9 budget dialog. «Aprobar y generar
// todo» (per project, per batch, or over a selection) is ONE confirmation that approves the set and
// queues it for the worker (BulkSpendDialog); the page then polls the rows' run state (E2E-08),
// with «7/23» per run and «Reintentar» on what failed without a charge.
import {
  ArrowUpRight,
  AudioLines,
  Ban,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CircleDashed,
  CircleX,
  Image as ImageIcon,
  ImageOff,
  Layers,
  Loader,
  Minus,
  Pause,
  Play,
  RotateCcw,
  TriangleAlert,
  X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { formatDateTime, formatDuration } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  canApprove,
  canConfirmApproval,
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
  approvesAndRuns,
  type BulkPlan,
  bulkPlan,
  chunks,
  classifyFailure,
  idsByProject,
  isBulkable,
  lacksProvider,
  providerName,
  pruneSelection,
  type Ready,
  readyFrom,
  SET_MAX,
  toggle,
} from '../../lib/spendBulk.ts';
import {
  batchById,
  canRetry,
  type Filters,
  type Group,
  groupRows,
  KINDS,
  type KindKey,
  kindCounts,
  NO_FILTERS,
  redoneBy,
  redoneIds,
  retryCost,
  retryPlans,
  segments,
  TABS,
  tabCounts,
  visibleIds,
} from '../../lib/spendList.ts';
import {
  anyActive,
  canRetry as canRequeue,
  POLL_MS,
  type QueuedOut,
  RUNNABLE_KINDS,
  retryClock,
  runProgress,
  runView,
} from '../../lib/spendRun.ts';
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

/** The bar's colour for each status it shows (tokens only). */
const SEGMENT_TONE: Record<string, string> = {
  completed: 'bg-ok',
  failed: 'bg-destructive',
  running: 'bg-info',
  approved: 'bg-info/50',
  budgeted: 'bg-accent/50',
};

const TAB_TONE: Record<string, string> = {
  all: 'text-fg',
  pending: 'text-accent',
  running: 'text-info',
  done: 'text-ok',
  failed: 'text-destructive',
};

const KIND_ICON: Record<KindKey, typeof Loader> = {
  image: ImageIcon,
  voice: AudioLines,
  music: AudioLines,
  sfx: AudioLines,
  other: Layers,
};

/** How many rows an open group shows before «Mostrar N más». */
const GROUP_PAGE = 8;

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
  // Who can run now (no key, or switched off, means no «Generar»); null while unknown.
  const [ready, setReady] = useState<Ready>(null);
  // Settings have answered (or failed): bulk approval waits for this, not for `ready` itself, so a
  // failed call never hides the button (the server still checks the key when it runs).
  const [settled, setSettled] = useState(false);
  useEffect(() => {
    browserApi()
      .settings()
      .then((settings) => {
        setCanSpend(settings.can_spend !== false);
        setReady(readyFrom(settings));
      })
      .catch(() => setCanSpend(true))
      .finally(() => setSettled(true));
  }, []);
  // The row being generated, so it says so while the call lasts.
  // Why an action on a row failed, shown on that row (not at the top of a long page).
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [selected, setSelected] = useState<Set<string>>(new Set());
  // The list's filters, and the rows that were on screen before the last reload: a row whose
  // status changed stays where it was until the filters change (nothing moves under the mouse).
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [keep, setKeep] = useState<Set<string>>(new Set());
  // Groups opened or closed by hand (otherwise: open while something in them waits or failed),
  // and the open groups showing all their rows.
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  const [showAll, setShowAll] = useState<Set<string>>(new Set());
  // a redo link to a batch the filters hide: clear them, then scroll once it is on screen
  const [jump, setJump] = useState<string | null>(null);
  const reloadSeq = useRef(0);
  const retrying = useRef(false);
  useEffect(() => {
    if (!jump) return;
    document.getElementById(`lote-${jump}`)?.scrollIntoView({ block: 'start' });
    setJump(null);
  }, [jump]);
  const [bulk, setBulk] = useState<BulkPlan | null>(null);
  const [bulkProgress, setBulkProgress] = useState<{ done: number; n: number } | null>(null);
  const [bulkError, setBulkError] = useState<string | null>(null);
  // Outcomes of the grouped actions, shown next to the bar that started them (not at the top).
  // `queue`: the «N en cola» note, which goes once the queue has nothing left of this list.
  const [bulkNote, setBulkNote] = useState<{
    tone: 'ok' | 'error';
    text: string;
    queue?: boolean;
  } | null>(null);
  const [capText, setCapText] = useState(
    initialSummary.cap === null ? '' : String(initialSummary.cap).replace('.', ','),
  );

  // Opened on a past month: the cap an approval counts against is this month's, so load it.
  useEffect(() => {
    if (current !== null) return;
    browserApi()
      .spendSummary()
      .then(setCurrent)
      .catch(() => undefined);
  }, [current]);

  const money = (value: number | null) => formatCost(locale, value, none);

  /** A failure in words a person can act on (the stored reason carries the HTTP status). */
  function failureText(raw: string, provider: string): string {
    const f = classifyFailure(raw);
    const name = providerName(provider);
    switch (f.kind) {
      case 'noKey':
        return fmt(t.failure.noKey, { provider: name });
      case 'switchedOff':
        return fmt(t.failure.switchedOff, { provider: name });
      case 'rateLimited':
        return fmt(t.failure.rateLimited, { provider: name });
      case 'providerDown':
        return fmt(t.failure.providerDown, { provider: name, status: f.status });
      case 'refused':
        return fmt(t.failure.refused, { provider: name, status: f.status });
      case 'interrupted':
        return t.failure.interrupted;
      case 'noImage':
        return fmt(t.failure.noImage, { provider: name });
      case 'unreachable':
        return fmt(t.failure.unreachable, { provider: name });
      default:
        return f.text;
    }
  }

  /** The missing-key line with where to fix it: the owner gets the link, others who to ask. */
  function keyHint(provider: string, text?: string) {
    return (
      <p className="mt-1 flex items-start gap-2 text-xs text-warn" role="status">
        <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
        <span>
          {text ?? fmt(t.failure.noKey, { provider: providerName(provider) })}{' '}
          {summary.can_edit_cap ? (
            <a href="/ajustes?s=keys" className="underline">
              {t.failure.keysLink}
            </a>
          ) : (
            <span className="text-fg-muted">{t.failure.askOwner}</span>
          )}
        </span>
      </p>
    );
  }

  const tv = t.view;

  /** What the row is for, as the project names it: the shot, the voice cue and who says it, the
   * sound cue, the music piece. Rows from an older API fall back on the raw target. */
  function targetText(row: SpendRow): string {
    const label = row.label;
    if (label?.type === 'shot') return fmt(t.shot, { code: label.code });
    if (label?.type === 'voice') {
      const head = label.speaker
        ? fmt(tv.voice, { code: label.code, speaker: label.speaker })
        : label.code;
      return label.take ? `${head} · ${fmt(tv.take, { n: label.take })}` : head;
    }
    if (label?.type === 'sound_cue') return fmt(tv.soundCue, { name: label.name });
    if (label?.type === 'music')
      return label.name ? fmt(tv.music, { name: label.name }) : tv.musicUnnamed;
    if (row.target.shot) return fmt(t.shot, { code: String(row.target.shot) });
    if (row.target.block) return fmt(t.targetBlock, { code: String(row.target.block) });
    if (row.target.cue_id) return t.targetCue;
    // nothing to point at (a loose voice or effect): name what it is rather than «no target»
    return t.kind[row.kind as keyof typeof t.kind] ?? t.noTarget;
  }
  const months = recentMonths(new Date());
  if (!months.includes(summary.month)) months.push(summary.month);

  const describe = (error: unknown) => {
    if (error instanceof ApiError) {
      if (error.code === 'spend_owner_only') return t.ownerOnly;
      if (error.code === 'spend_user_cap') return t.userCap;
      // The daily cap is a 402 too: its code is checked first, so it is not read as the month cap.
      if (error.status === 402) return t.overCap;
      if (error.title && classifyFailure(error.title).kind !== 'other')
        return failureText(error.title, error.context.provider ?? '');
      return copy.errors[error.kind] ?? t.failed;
    }
    return t.failed;
  };

  /** Reloads the month; returns the fresh rows (null when it failed and said so). */
  async function reload(month: string, quiet = false): Promise<SpendRow[] | null> {
    // a poll takes no turn of its own: it never drops the owner's reload, only yields to a newer one
    const seq = quiet ? reloadSeq.current : ++reloadSeq.current;
    if (!quiet) setLoading(true);
    try {
      const api = browserApi();
      const [nextSummary, nextRows, nextCurrent] = await Promise.all([
        api.spendSummary(month),
        api.spendGenerations(month),
        month === thisMonth ? null : api.spendSummary(),
      ]);
      // a newer reload started meanwhile: its answer is fresher, this one is dropped
      if (seq !== reloadSeq.current) return null;
      setSummary(nextSummary);
      // what is on screen now stays on screen after the reload, whatever its new status
      // a poll leaves what stays on screen alone: its closure may hold an older tab or filter
      if (!quiet) setKeep(visibleIds(rows, filters, keep));
      setRows(nextRows);
      setSelected((prev) => pruneSelection(prev, nextRows, ready));
      setRowErrors((prev) => {
        const open = new Set(
          nextRows
            .filter((r) => r.status === 'approved' || r.status === 'budgeted')
            .map((r) => r.id),
        );
        return Object.fromEntries(Object.entries(prev).filter(([id]) => open.has(id)));
      });
      setCurrent(nextCurrent ?? nextSummary);
      // a poll must not overwrite what the owner is typing in the cap field
      if (!quiet)
        setCapText(nextSummary.cap === null ? '' : String(nextSummary.cap).replace('.', ','));
      return nextRows;
    } catch (error) {
      // a missed poll is not news: the next one tries again
      if (!quiet && seq === reloadSeq.current) setMessage({ tone: 'error', text: describe(error) });
      return null;
    } finally {
      if (!quiet && seq === reloadSeq.current) setLoading(false);
    }
  }

  // While the worker has rows of this list, ask again every few seconds (skipped while the tab is
  // hidden). A new list (each answer) schedules the next ask; nothing queued, no polling.
  const polling = anyActive(rows);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `rows` re-arms the timer after each answer
  useEffect(() => {
    if (!polling) return;
    const timer = window.setTimeout(() => {
      if (document.hidden) setRows((prev) => [...prev]);
      else void reload(summary.month, true);
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [polling, rows, summary.month]);

  async function act(row: SpendRow, run: () => Promise<unknown>, done: string) {
    setBusy(row.id);
    setMessage(null);
    setRowErrors(({ [row.id]: _, ...rest }) => rest);
    try {
      await run();
      await reload(summary.month);
      setMessage({ tone: 'ok', text: done });
      return true;
    } catch (error) {
      const text = describe(error);
      setRowErrors((prev) => ({ ...prev, [row.id]: text }));
      setDialogError(text);
      return false;
    } finally {
      setBusy(null);
    }
  }

  /** Unticks only what a confirmation acted on: a row's own button leaves the rest ticked. */
  const dropIds = (prev: ReadonlySet<string>, done: readonly SpendRow[]) => {
    const gone = new Set(done.map((r) => r.id));
    return new Set([...prev].filter((id) => !gone.has(id)));
  };

  /** «Generar» on an approved row: into the worker's queue as a set of one, with the same note
   * under the bar as a batch («1 en cola») and the row's progress as the page polls. */
  async function queueOne(row: SpendRow, project: string) {
    setBusy(row.id);
    setMessage(null);
    setBulkNote(null);
    setRowErrors(({ [row.id]: _, ...rest }) => rest);
    try {
      const out = await browserApi().runSet(project, [row.id]);
      await reload(summary.month);
      setBulkNote({ tone: 'ok', text: queuedText(out), queue: true });
    } catch (error) {
      setRowErrors((prev) => ({ ...prev, [row.id]: describe(error) }));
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
  const groups = groupRows(rows);
  const visible = visibleIds(rows, filters, keep);
  const redone = redoneIds(rows);
  // a button never acts on a row a filter hides: the selection counts only what is on screen
  const selectedRows = rows.filter(
    (r) => selected.has(r.id) && visible.has(r.id) && isBulkable(r, ready),
  );
  const selectedPlan = bulkPlan(selectedRows, ready);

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
    (plan.toApprove.length > 0
      ? canSpend !== false && settled // approve only once we know which providers can run
      : summary.network_enabled);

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
    const left = fresh
      ? bulkPlan(
          fresh.filter((r) => ids.has(r.id)),
          ready,
        )
      : plan;
    if (left.rows.length === 0) {
      setBulk(null);
      setBulkNote({ tone: 'error', text });
      return;
    }
    setBulk(left);
    setBulkError(text);
  }

  /** What a queue answer says, for the note under the bar: how many went in, and any that were
   * already waiting (asked twice). */
  function queuedText(out: Pick<QueuedOut, 'queued' | 'already'>) {
    const parts = [plural(locale, t.queue.queuedN, out.queued.length)];
    if (out.already.length > 0) parts.push(plural(locale, t.queue.alreadyN, out.already.length));
    return parts.join(' ');
  }

  /** ONE yes for the set (one call per project), then the set goes to the worker's queue and the
   * dialog closes: the rows show their progress as the page polls. Whatever happens, the list is
   * reloaded to show what is true. */
  async function confirmBulk() {
    if (!bulk) return;
    const api = browserApi();
    const plan = bulk;
    setBulkError(null);
    setBulkNote(null);
    setBulkProgress({ done: 0, n: plan.rows.length });
    const out = { queued: [] as string[], already: [] as string[] };
    let approved = 0;
    let approving = true;
    try {
      for (const [project, ids] of idsByProject(plan.toApprove))
        for (const part of chunks(ids, SET_MAX))
          approved += (await api.approveSet(project, part)).approved?.length ?? 0;
      approving = false;
      if (!summary.network_enabled) {
        await reload(summary.month);
        setBulk(null);
        setSelected((prev) => dropIds(prev, plan.rows));
        setBulkNote({ tone: 'ok', text: plural(locale, tk.approvedOnly, plan.toApprove.length) });
        return;
      }
      for (const [project, ids] of idsByProject(plan.rows)) {
        for (const part of chunks(ids, SET_MAX)) {
          const result = await api.runSet(project, part);
          out.queued.push(...result.queued);
          out.already.push(...result.already);
          setBulkProgress({ done: out.queued.length + out.already.length, n: plan.rows.length });
        }
      }
      await reload(summary.month);
      setBulk(null);
      setSelected((prev) => dropIds(prev, plan.rows));
      setBulkNote({ tone: 'ok', text: queuedText(out), queue: true });
    } catch (error) {
      // an approval may have gone through even if the run did not: say how many before the error
      const partly = approving && approved > 0 ? plural(locale, tk.partlyApproved, approved) : null;
      await keepOpen(plan, [partly, describe(error)].filter(Boolean).join(' '));
    } finally {
      setBulkProgress(null);
    }
  }

  // «Reintentar»: the failed rows the next yes is for (one row, or a batch's failed ones).
  const [retryRows, setRetryRows] = useState<SpendRow[] | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);
  // a row whose provider is not set up says so instead of offering a yes that would only fail
  const mayRetry = (r: SpendRow) =>
    canRequeue(r, role, summary.network_enabled, canSpend) &&
    !lacksProvider(r, ready) &&
    !redone.has(r.id); // a failure already budgeted again is not retried twice
  const requeueable = (list: readonly SpendRow[]) => list.filter(mayRetry);
  const costOf = (list: readonly SpendRow[]) =>
    Math.round(list.reduce((sum, r) => sum + (r.estimated_cost ?? 0), 0) * 10_000) / 10_000;

  function openRetry(list: SpendRow[]) {
    if (list.length === 0) return;
    setRetryError(null);
    setRetryRows(list);
  }

  /** The yes again for what failed: same cap and metering as an approval, then queued. */
  async function confirmRetry() {
    if (!retryRows) return;
    const api = browserApi();
    setBusy('retry');
    setRetryError(null);
    const out = { queued: [] as string[], already: [] as string[] };
    try {
      for (const [project, ids] of idsByProject(retryRows))
        for (const part of chunks(ids, SET_MAX)) {
          const result = await api.retrySet(project, part);
          out.queued.push(...result.queued);
          out.already.push(...result.already);
        }
      setRetryRows(null);
      setBulkNote({ tone: 'ok', text: queuedText(out), queue: true });
    } catch (error) {
      setRetryError(describe(error));
    } finally {
      await reload(summary.month);
      setBusy(null);
    }
  }

  async function discardSelected() {
    if (selectedRows.length === 0) return;
    setBusy('bulk');
    setBulkNote(null);
    let n = 0;
    try {
      for (const [project, ids] of idsByProject(selectedRows))
        for (const part of chunks(ids, SET_MAX))
          n += (await browserApi().discardSet(project, part)).discarded?.length ?? 0;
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

  /** New filters start from what they show (no kept rows), and the selection keeps only what is
   * still on screen. */
  function changeFilters(next: Partial<Filters>) {
    const merged = { ...filters, ...next };
    const shown = visibleIds(rows, merged);
    setFilters(merged);
    setKeep(new Set());
    setSelected((prev) => new Set([...prev].filter((id) => shown.has(id))));
  }

  const when = (iso: string | null) => (iso ? formatDateTime(locale, iso) : none);

  /** Opens the linked batch; when the tab or a filter hides it, shows everything first. */
  function jumpToBatch(event: { preventDefault(): void }, batchId: string | null) {
    const target = batchById(groups, batchId);
    if (!target || !batchId) return;
    setOpened((prev) => ({ ...prev, [target.key]: true }));
    if (document.getElementById(`lote-${batchId}`)) return;
    event.preventDefault();
    changeFilters(NO_FILTERS);
    setJump(batchId);
  }

  /** Budgets again the failed shots (as they were made: provider, ratio, references), then opens
   * the one-yes dialog on the new rows. Budgeting spends nothing; the yes is still Martin's. */
  async function retry(failed: SpendRow[], key: string) {
    const plans = retryPlans(failed);
    // a second click lands before the button is disabled: one retry at a time
    if (plans.length === 0 || retrying.current) return;
    retrying.current = true;
    setBusy(key);
    setBulkNote(null);
    const made = new Set<string>();
    try {
      for (const plan of plans) {
        const out = await browserApi().budgetBatch(plan.project, {
          shots: plan.shots,
          provider: plan.provider,
          aspect_ratio: plan.aspect_ratio,
          reference_asset_ids: plan.reference_asset_ids,
        });
        for (const item of out.items) made.add(item.id);
      }
      // new rows belong to this month, whatever month is on screen
      const fresh = await reload(thisMonth);
      const shots = plans.reduce((n, p) => n + p.shots.length, 0);
      setBulkNote({ tone: 'ok', text: plural(locale, tv.retried, shots) });
      const plan = fresh
        ? bulkPlan(
            fresh.filter((r) => made.has(r.id)),
            ready,
          )
        : null;
      if (plan && bulkAllowed(plan)) openBulk(plan);
    } catch (error) {
      setBulkNote({ tone: 'error', text: describe(error) });
      if (made.size > 0) await reload(thisMonth);
    } finally {
      retrying.current = false;
      setBusy(null);
    }
  }

  function renderMedia(row: SpendRow) {
    const asset = row.asset;
    const code = row.label?.type === 'shot' ? row.label.code : String(row.target.shot ?? '');
    const box =
      'flex h-10 w-[72px] shrink-0 items-center justify-center overflow-hidden rounded-sm border border-border bg-surface-2';
    if (asset?.mime.startsWith('image/'))
      return (
        <img
          src={assetUrl(asset.id, 160)}
          alt={fmt(tv.thumbnail, { code })}
          loading="lazy"
          className={`${box} object-cover`}
        />
      );
    if (asset?.mime.startsWith('audio/'))
      return (
        <AudioChip
          src={assetUrl(asset.id)}
          seconds={asset.duration_s}
          label={`${tv.listen} · ${targetText(row)}`}
          className={box}
        />
      );
    const generating = row.status === 'running';
    const Icon = generating
      ? Loader
      : row.status === 'failed'
        ? row.kind === 'image'
          ? ImageOff
          : CircleX
        : (KIND_ICON[row.kind as KindKey] ?? Layers);
    const tone = generating
      ? 'text-info animate-spin'
      : row.status === 'failed'
        ? 'text-destructive'
        : 'text-fg-muted';
    return (
      <span className={box} aria-hidden="true">
        <Icon className={`size-4 ${tone}`} />
      </span>
    );
  }

  function renderRow(row: SpendRow) {
    const status = effectiveStatus(row);
    const queue = runView(row);
    const generating = row.status === 'running' || queue === 'generating';
    // queued or waiting after a rate limit: the worker has it, so no «Generar» of its own
    const waiting = queue === 'queued' || queue === 'retrying';
    const view = generating ? STATUS_VIEW.running : STATUS_VIEW[status];
    const cost = row.estimated_cost;
    const missing = lacksProvider(row, ready);
    const noKeyText = fmt(t.failure.noKey, { provider: providerName(row.provider) });
    // a failure stored on the row, else the one this screen just got for it
    const rowError = (row.status === 'failed' ? row.error : null) ?? rowErrors[row.id] ?? null;
    const rowErrorText =
      rowError && row.status === 'failed' ? failureText(rowError, row.provider) : rowError;
    const project = row.project_slug ? encodeURIComponent(row.project_slug) : null;
    const shot = row.label?.type === 'shot' ? row.label.code : null;
    const href =
      project && shot
        ? `/p/${project}/planos/${encodeURIComponent(shot)}`
        : project && row.kind !== 'image' && row.kind !== 'gear_specs'
          ? `/p/${project}/sonido`
          : null;
    const title = targetText(row);
    const voiceLine = row.label?.type === 'voice' ? row.label.text : null;
    // «Reintentar» budgets the shot again only where the queue's one yes does not apply
    const retryable = editor && canRetry(row, redone) && !mayRetry(row);
    // «Aprobar y generar» in one go when the queue can run it; a plain «Aprobar» stays only where
    // it cannot (no key for the provider yet, a kind the queue does not run, no right to spend)
    const oneYes = canApprove(row, role) && approvesAndRuns(row, ready, canSpend);
    return (
      <li
        key={row.id}
        data-testid="spend-row"
        className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-2.5 sm:gap-x-4"
      >
        {editor ? (
          <span className="flex w-4">
            {isBulkable(row, ready) ? selectBox([row.id], tk.selectRow) : null}
          </span>
        ) : null}
        {renderMedia(row)}
        <div className="min-w-36 flex-1 sm:min-w-48">
          <p className="text-sm font-medium">
            {href ? (
              <a href={href} className="inline-flex items-center gap-1 text-accent hover:underline">
                {title}
                <ArrowUpRight className="size-3.5" aria-hidden="true" />
              </a>
            ) : (
              title
            )}
          </p>
          <p className="data-mono mt-0.5 text-xs text-fg-muted">
            {voiceLine ? `«${voiceLine}» · ` : ''}
            {t.kind[row.kind as keyof typeof t.kind] ?? row.kind} · {row.provider}
            {row.model ? ` · ${row.model}` : ''}
            {row.project_slug !== slug ? ` · ${row.project_title ?? t.noProject}` : ''}
          </p>
          {rowError ? (
            classifyFailure(rowError).kind === 'noKey' || rowError === noKeyText ? (
              keyHint(row.provider, rowErrorText ?? undefined)
            ) : (
              <p className="mt-1 text-xs text-destructive" role="alert">
                {rowErrorText}
                {row.status === 'failed' && row.actual_cost === null
                  ? // a provider's raw message may end without a stop: keep the two sentences apart
                    `${/[.!?…]$/.test(rowErrorText?.trim() ?? '') ? '' : '.'} ${t.failure.notCharged}`
                  : ''}
                {redone.has(row.id) ? (
                  <span className="text-fg-muted"> · {tv.redoneRow}</span>
                ) : null}
              </p>
            )
          ) : missing ? (
            keyHint(row.provider)
          ) : null}
          {queue === 'retrying' ? (
            <p className="mt-1 text-xs text-warn" role="status" data-testid="row-retrying">
              {(() => {
                const time = retryClock(row.run?.retry_at ?? null, locale);
                const provider = providerName(row.provider);
                return time
                  ? fmt(t.queue.retrying, { provider, time })
                  : fmt(t.queue.retryingSoon, { provider });
              })()}
            </p>
          ) : null}
          {queue === 'stopped' && row.run?.error ? (
            <p className="mt-1 text-xs text-destructive" role="alert" data-testid="row-stopped">
              {fmt(t.queue.stopped, { reason: failureText(row.run.error, row.provider) })}
            </p>
          ) : null}
        </div>
        {waiting ? (
          <span
            className="inline-flex items-center gap-1 rounded-full border border-current px-2 py-0.5 text-xs font-medium text-info"
            data-testid="row-queued"
          >
            <CircleDashed className="size-3" aria-hidden="true" />
            {t.queue.queued}
          </span>
        ) : (
          <span
            className={`inline-flex items-center gap-1 rounded-full border border-current px-2 py-0.5 text-xs font-medium ${view.tone}`}
            data-testid={generating ? 'row-generating' : undefined}
          >
            <view.Icon
              className={`size-3 ${generating ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            {generating ? t.generating : t.status[status]}
          </span>
        )}
        <span
          className="data-mono w-20 text-right text-sm"
          title={`${t.colEstimated} ${money(cost)} · ${t.colActual} ${money(row.actual_cost)}`}
        >
          {money(row.actual_cost ?? cost)}
        </span>
        <div className="flex min-h-8 flex-wrap justify-end gap-2 @3xl:w-64">
          {mayRetry(row) ? (
            <Button
              size="sm"
              data-testid="row-retry"
              disabled={busy !== null || bulkProgress !== null}
              onClick={() => openRetry([row])}
            >
              <RotateCcw aria-hidden="true" />
              {fmt(t.queue.retry, { cost: money(cost) })}
            </Button>
          ) : null}
          {!generating && oneYes ? (
            // one button, one path: the same yes and the same queue as the bar below
            <Button
              size="sm"
              data-testid="row-approve-run"
              disabled={!settled || busy !== null || bulkProgress !== null}
              onClick={() => openBulk(bulkPlan([row], ready))}
            >
              <Play aria-hidden="true" />
              {fmt(summary.network_enabled ? tk.confirm : tk.confirmOffline, {
                cost: money(cost),
              })}
            </Button>
          ) : !generating && canApprove(row, role) ? (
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
          {!generating && !waiting && !missing && row.status === 'approved' && canEdit(role) ? (
            <Button
              size="sm"
              disabled={!canRun(row, role, summary.network_enabled) || busy === row.id}
              title={summary.network_enabled ? undefined : t.runDisabled}
              onClick={() =>
                // a kind the queue runs goes through it too (paced and retried like a batch);
                // anything else (a gear sheet, a row with no project) keeps its own runner
                row.project_slug !== null && RUNNABLE_KINDS.includes(row.kind)
                  ? queueOne(row, row.project_slug)
                  : act(row, () => browserApi().runGeneration(slug, row.id), t.ran)
              }
            >
              <Play aria-hidden="true" />
              {fmt(t.runWithCost, { cost: money(cost) })}
            </Button>
          ) : null}
          {!generating && canDiscard(row, role) ? (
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
          {retryable ? (
            <Button
              size="sm"
              variant="outline"
              data-testid="retry-row"
              disabled={busy !== null || bulkProgress !== null}
              onClick={() => retry([row], row.id)}
            >
              <RotateCcw aria-hidden="true" />
              {fmt(tv.retryOne, { cost: money(retryCost([row])) })}
            </Button>
          ) : null}
        </div>
      </li>
    );
  }

  /** Open while something in it waits, runs or can be retried; closed when it is all settled. */
  const isOpen = (g: Group) =>
    opened[g.key] ??
    (g.retryable.length > 0 ||
      requeueable(g.rows).length > 0 ||
      (g.counts.budgeted ?? 0) + (g.counts.approved ?? 0) + (g.counts.running ?? 0) > 0);

  function groupTitle(g: Group) {
    if (g.type === 'batch') return plural(locale, tv.batchTitle, g.size);
    return tv.loose[g.family ?? 'other'];
  }

  function renderGroup(g: Group, shown: SpendRow[]) {
    const open = isOpen(g);
    const done = g.counts.completed ?? 0;
    // one «Reintentar» per group: the queue's one yes again, else budgeting the shots again
    const requeue = requeueable(g.rows);
    const rebudget = g.retryable.filter((r) => !mayRetry(r));
    const plan = bulkPlan(
      shown.filter((r) => isBulkable(r, ready)),
      ready,
    );
    const parts = (
      [
        ['failed', (g.counts.failed ?? 0) - g.redone],
        ['redone', g.redone],
        ['running', g.counts.running ?? 0],
        ['approved', g.counts.approved ?? 0],
        ['budgeted', g.counts.budgeted ?? 0],
      ] as const
    )
      .filter(([, n]) => n > 0)
      .map(([k, n]) => plural(locale, tv.parts[k], n));
    const later = redoneBy(groups, g.batchId);
    const page = showAll.has(g.key) ? shown : shown.slice(0, GROUP_PAGE);
    const Icon = g.type === 'batch' ? Layers : g.family === 'audio' ? AudioLines : ImageIcon;
    const anchor = (id: string | null) => (id ? `lote-${id}` : undefined);
    return (
      <li
        key={g.key}
        id={anchor(g.batchId)}
        data-testid="spend-batch"
        className="overflow-hidden rounded-lg border border-border bg-surface"
      >
        <div
          className={`flex flex-wrap items-center gap-x-3 gap-y-2 bg-surface-2 px-4 py-3 sm:gap-x-4 ${open ? 'border-b border-border' : ''}`}
        >
          <button
            type="button"
            className="-m-1 rounded-sm p-1 text-fg-muted hover:text-fg"
            aria-expanded={open}
            aria-label={open ? tv.collapse : tv.expand}
            onClick={() => setOpened((prev) => ({ ...prev, [g.key]: !open }))}
          >
            {open ? (
              <ChevronDown className="size-4" aria-hidden="true" />
            ) : (
              <ChevronRight className="size-4" aria-hidden="true" />
            )}
          </button>
          {editor ? (
            <span className="flex w-4">
              {plan.rows.length > 0
                ? selectBox(
                    plan.rows.map((r) => r.id),
                    tk.selectGroup,
                  )
                : null}
            </span>
          ) : null}
          <div className="min-w-40 flex-1 sm:min-w-56">
            <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm font-medium">
              <Icon className="size-4 shrink-0 text-accent" aria-hidden="true" />
              {groupTitle(g)}
              <span className="data-mono text-xs font-normal text-fg-muted">
                {g.type === 'batch' ? when(g.createdAt) : tv.looseNote}
                {g.rows[0]?.project_slug !== slug && g.rows[0]?.project_title
                  ? ` · ${g.rows[0].project_title}`
                  : ''}
              </span>
            </p>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <span
                className="flex h-1.5 w-48 overflow-hidden rounded-full bg-border"
                role="img"
                aria-label={`${done}/${g.size}`}
              >
                {segments(g).map((seg) => (
                  <span
                    key={seg.status}
                    className={SEGMENT_TONE[seg.status]}
                    style={{ width: `${(seg.n / g.size) * 100}%` }}
                  />
                ))}
              </span>
              <span className="data-mono text-sm">
                {done}/{g.size}
              </span>
              {parts.length > 0 ? (
                <span className="data-mono text-xs text-fg-muted">{parts.join(' · ')}</span>
              ) : null}
            </div>
            {g.redoes.length > 0 || later.length > 0 ? (
              <p className="mt-1.5 flex flex-wrap gap-1.5">
                {g.redoes.map((r) => (
                  <a
                    key={r.batchId ?? r.createdAt ?? ''}
                    href={r.batchId ? `#${anchor(r.batchId)}` : undefined}
                    onClick={(event) => jumpToBatch(event, r.batchId)}
                    className="inline-flex items-center gap-1 rounded-full bg-accent-soft px-2 py-0.5 text-xs text-accent hover:underline"
                  >
                    <RotateCcw className="size-3" aria-hidden="true" />
                    {fmt(r.batchId ? tv.redoes : tv.redoesLoose, { when: when(r.createdAt) })}
                  </a>
                ))}
                {later.map((l) => (
                  <a
                    key={l.key}
                    href={`#${anchor(l.batchId)}`}
                    onClick={(event) => jumpToBatch(event, l.batchId)}
                    className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs text-fg-muted hover:underline"
                  >
                    {fmt(tv.redoneBy, { when: when(l.createdAt) })}
                  </a>
                ))}
              </p>
            ) : null}
          </div>
          <span
            className="data-mono text-sm"
            title={`${tb.group.estimated} ${money(g.estimated)} · ${tb.group.actual} ${g.actual > 0 ? money(g.actual) : none}`}
          >
            {money(g.actual > 0 ? g.actual : g.estimated)}
          </span>
          <div className="flex flex-wrap gap-2">
            {requeue.length > 1 ? (
              <Button
                size="sm"
                variant="outline"
                data-testid="retry-group"
                disabled={busy !== null || bulkProgress !== null}
                onClick={() => openRetry(requeue)}
              >
                <RotateCcw aria-hidden="true" />
                {fmt(t.queue.retryGroup, { cost: money(costOf(requeue)) })}
              </Button>
            ) : editor && rebudget.length > 0 ? (
              <Button
                size="sm"
                variant="outline"
                data-testid="retry-group"
                disabled={busy !== null || bulkProgress !== null}
                onClick={() => retry(rebudget, g.key)}
              >
                <RotateCcw aria-hidden="true" />
                {fmt(tv.retryAll, { cost: money(retryCost(rebudget)) })}
              </Button>
            ) : null}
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
        </div>
        {open ? (
          <>
            <ul className="divide-y divide-border">{page.map(renderRow)}</ul>
            {shown.length > GROUP_PAGE ? (
              <button
                type="button"
                className="w-full border-t border-border px-4 py-2 text-xs text-fg-muted hover:text-fg"
                onClick={() =>
                  setShowAll((prev) => {
                    const next = new Set(prev);
                    if (next.has(g.key)) next.delete(g.key);
                    else next.add(g.key);
                    return next;
                  })
                }
              >
                {showAll.has(g.key)
                  ? tv.showLess
                  : fmt(tv.showMore, { n: shown.length - GROUP_PAGE })}
              </button>
            ) : null}
          </>
        ) : null}
      </li>
    );
  }

  function renderFilters() {
    const counts = tabCounts(rows, filters);
    const kinds = kindCounts(rows);
    const batches = groups.filter((g) => g.type === 'batch');
    return (
      <div className="mt-3 flex flex-col gap-3">
        <div
          role="tablist"
          aria-label={tv.tabsLabel}
          className="flex gap-1 overflow-x-auto border-b border-border"
        >
          {TABS.map((tab) => {
            const active = filters.tab === tab;
            return (
              <button
                key={tab}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`tab-${tab}`}
                onClick={() => changeFilters({ tab })}
                className={`-mb-px flex shrink-0 items-center gap-2 border-b-2 px-3 pt-2 pb-2.5 text-sm ${active ? 'border-fg font-medium text-fg' : 'border-transparent text-fg-muted hover:text-fg'}`}
              >
                {tv.tabs[tab]}
                <span
                  className={`data-mono rounded-full bg-surface-2 px-1.5 text-xs ${TAB_TONE[tab]}`}
                >
                  {counts[tab]}
                </span>
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="label-mono">{tv.kindLabel}</span>
          {KINDS.filter((k) => kinds[k] > 0).map((k) => {
            const on = !filters.hiddenKinds.has(k);
            const Icon = KIND_ICON[k];
            return (
              <button
                key={k}
                type="button"
                aria-pressed={on}
                data-testid={`kind-${k}`}
                onClick={() => {
                  const next = new Set(filters.hiddenKinds);
                  if (on) next.add(k);
                  else next.delete(k);
                  changeFilters({ hiddenKinds: next });
                }}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-sm ${on ? 'border-accent bg-accent-soft text-fg' : 'border-control-border text-fg-muted'}`}
              >
                <Icon className={`size-3.5 ${on ? 'text-accent' : ''}`} aria-hidden="true" />
                {t.kind[k as keyof typeof t.kind] ?? k}
                <span className="data-mono text-xs text-fg-muted">{kinds[k]}</span>
              </button>
            );
          })}
          {batches.length > 0 ? (
            <div className="ml-auto flex items-center gap-2">
              <label className="label-mono" htmlFor="spend-batch-filter">
                {tv.batchLabel}
              </label>
              <Select
                id="spend-batch-filter"
                className="w-64"
                data-testid="batch-filter"
                value={filters.batch ?? ''}
                onChange={(event) => changeFilters({ batch: event.target.value || null })}
              >
                <option value="">{fmt(tv.allBatches, { n: batches.length })}</option>
                {batches.map((g) => (
                  <option key={g.key} value={g.batchId ?? ''}>
                    {fmt(tv.batchOption, { n: g.size, when: when(g.createdAt) })}
                  </option>
                ))}
              </Select>
            </div>
          ) : null}
        </div>
      </div>
    );
  }

  function renderList() {
    const shownGroups = groups
      .map((g) => ({ g, shown: g.rows.filter((r) => visible.has(r.id)) }))
      .filter(({ shown }) => shown.length > 0);
    if (shownGroups.length === 0)
      return (
        <div className="mt-3 rounded-lg border border-dashed border-control-border p-8 text-center text-sm text-fg-muted">
          <p>{tv.noMatches}</p>
          <Button
            className="mt-3"
            size="sm"
            variant="outline"
            onClick={() => changeFilters(NO_FILTERS)}
          >
            {tv.clearFilters}
          </Button>
        </div>
      );
    return (
      <ul className="mt-3 flex flex-col gap-3">
        {shownGroups.map(({ g, shown }) => renderGroup(g, shown))}
      </ul>
    );
  }

  function renderBulkBar() {
    const own = bulkPlan(
      rows.filter((r) => r.project_slug === slug),
      ready,
    );
    const title = rows.find((r) => r.project_slug === slug)?.project_title;
    const ownerOnly =
      canSpend === false && (own.toApprove.length > 0 || selectedPlan.toApprove.length > 0);
    if (own.rows.length === 0 && own.blocked.length === 0 && selected.size === 0) return null;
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
            <div className="min-w-36 flex-1 sm:min-w-48">
              <p className="label-mono">
                {fmt(tk.projectLabel, { month: formatMonth(locale, summary.month) })}
              </p>
              <p className="mt-1 text-sm">
                {title ? `${title}${own.byKind.length > 0 ? ' · ' : ''}` : ''}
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
        {selectedRows.length === 0 && own.blocked.length > 0 ? (
          <div className="basis-full">
            {own.blocked.map((x) => (
              <div key={x.provider}>
                {keyHint(
                  x.provider,
                  plural(locale, tk.blocked, x.count, { provider: providerName(x.provider) }),
                )}
              </div>
            ))}
          </div>
        ) : null}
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
      {runProgress(rows).map((p) => (
        <p
          key={p.runId}
          role="status"
          data-testid="run-progress"
          className="mt-2 flex items-center gap-2 text-sm text-fg-muted"
        >
          <Loader className="size-4 animate-spin" aria-hidden="true" />
          <span className="data-mono">
            {fmt(t.queue.progress, { done: p.done, n: p.size })}
            {p.failed > 0 ? ` · ${plural(locale, t.queue.progressFailed, p.failed)}` : ''}
          </span>
        </p>
      ))}
      {bulkNote && !(bulkNote.queue && !polling) ? (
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
        <>
          {renderFilters()}
          {renderList()}
        </>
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
        row={
          retryRows
            ? {
                ...(retryRows[0] as SpendRow),
                id: 'retry',
                status: 'failed',
                estimated_cost: costOf(retryRows),
                error: null,
              }
            : null
        }
        cap={current?.cap ?? null}
        committed={current?.committed ?? 0}
        locale={locale}
        copy={copy}
        busy={busy !== null}
        error={retryError}
        title={t.queue.retryTitle}
        body={t.queue.retryBody}
        targetText={
          retryRows && retryRows.length > 1
            ? plural(locale, t.queue.retryTarget, retryRows.length)
            : undefined
        }
        onApprove={confirmRetry}
        onClose={() => setRetryRows(null)}
        actions={
          retryRows ? (
            <Button
              data-testid="retry-confirm"
              // the same rule as an approval: not past the month cap (the API refuses it too)
              disabled={
                busy !== null ||
                !canConfirmApproval(
                  costOf(retryRows),
                  current?.cap ?? null,
                  current?.committed ?? 0,
                )
              }
              onClick={confirmRetry}
            >
              <RotateCcw aria-hidden="true" />
              {fmt(t.queue.retry, { cost: money(costOf(retryRows)) })}
            </Button>
          ) : undefined
        }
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
        targetText={dialogRow ? targetText(dialogRow) : undefined}
        extra={
          dialogRow && lacksProvider(dialogRow, ready)
            ? keyHint(
                dialogRow.provider,
                fmt(t.noKeyBeforeApprove, { provider: providerName(dialogRow.provider) }),
              )
            : undefined
        }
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

/** A compact player: play and pause with the length, no seek bar (the list is not a mixer). */
function AudioChip({
  src,
  seconds,
  label,
  className,
}: {
  src: string;
  seconds: number | null;
  label: string;
  className: string;
}) {
  const ref = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  useEffect(() => () => ref.current?.pause(), []);
  return (
    <button
      type="button"
      className={`${className} gap-1.5 text-fg hover:bg-surface`}
      aria-pressed={playing}
      aria-label={label}
      onClick={() => {
        if (!ref.current) {
          ref.current = new Audio(src);
          ref.current.onended = () => setPlaying(false);
        }
        if (playing) ref.current.pause();
        else void ref.current.play().catch(() => setPlaying(false));
        setPlaying(!playing);
      }}
    >
      {playing ? (
        <Pause className="size-4" aria-hidden="true" />
      ) : (
        <Play className="size-4" aria-hidden="true" />
      )}
      {seconds ? <span className="data-mono text-xs">{formatDuration(seconds)}</span> : null}
    </button>
  );
}
