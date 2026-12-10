// SPDX-License-Identifier: AGPL-3.0-or-later
// E9 · «New frame version»: a menu with upload and «generate with AI…». Generating only ever
// creates a budget here; approving is an explicit click in the shared budget dialog, and running
// is a second explicit click that stays disabled unless the API says the network is enabled.
import { ChevronDown, ImagePlus, Sparkles } from 'lucide-react';
import { useEffect, useReducer, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ApiError, browserApi } from '../../lib/api.ts';
import {
  activateOnUpload,
  FRAMES_CHANGED,
  frameFileProblem,
  generationPrompt,
  type NewVersionStep,
  nextStep,
  runAllowed,
  toSpendRow,
} from '../../lib/frames.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { formatCost } from '../../lib/spend.ts';
import type { Shot, SpendSummary } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { Label } from '../ui/input.tsx';
import BudgetDialog from './BudgetDialog.tsx';

export type NewFrameVersionCopy = Pick<
  Messages,
  'shot' | 'frames' | 'spend' | 'common' | 'errors'
> & { access?: Pick<Messages['access'], 'blocked'> };

export default function NewFrameVersion({
  slug,
  projectTitle,
  style,
  styleName,
  styleChange,
  shot,
  locale,
  canEdit,
  copy,
}: {
  slug: string;
  projectTitle: string;
  /** What the project's frame style adds to the prompt, resolved by the server (E101). */
  style: string;
  /** The style's name and the link to change it in the project settings (E101e). */
  styleName?: string;
  styleChange?: { href: string; label: string };
  shot: Pick<Shot, 'code' | 'frame_prompt' | 'what'>;
  locale: Locale;
  canEdit: boolean;
  copy: NewFrameVersionCopy;
}) {
  const t = copy.frames;
  const [step, dispatch] = useReducer(nextStep, { kind: 'closed' } as NewVersionStep);
  const [summary, setSummary] = useState<SpendSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{
    tone: 'ok' | 'error';
    text: string;
    spend?: boolean;
  } | null>(null);

  const prompt = generationPrompt(shot, style);
  const money = (value: number | null) => formatCost(locale, value, copy.common.notRecorded);
  const announce = () =>
    window.dispatchEvent(new CustomEvent(FRAMES_CHANGED, { detail: { code: shot.code } }));
  const describe = (error: unknown, fallback: string) => {
    if (error instanceof ApiError) {
      if (error.code === 'spend_owner_only') return copy.spend.ownerOnly;
      if (error.code === 'spend_user_cap') return copy.spend.userCap;
      // The daily cap is a 402 too: its code is checked first, so it is not read as the month cap.
      if (error.status === 402) return copy.spend.overCap;
      return copy.errors[error.kind] ?? fallback;
    }
    return fallback;
  };

  if (!canEdit) return null;

  async function startGenerate() {
    setNotice(null);
    setDialogError(null);
    dispatch({ type: 'choose-generate' });
    if (prompt === '') {
      setNotice({ tone: 'error', text: t.noPrompt });
      dispatch({ type: 'estimate-failed' });
      return;
    }
    try {
      const api = browserApi();
      // The summary first: a failure there must not leave a budget row behind.
      const current = await api.spendSummary();
      const generation = await api.budgetGeneration(slug, {
        kind: 'image',
        provider: 'gemini',
        target: { shot: shot.code },
        params: { prompt, aspect_ratio: '16:9' },
      });
      setSummary(current);
      dispatch({ type: 'budgeted', generation });
    } catch (error) {
      setNotice({ tone: 'error', text: describe(error, t.estimateFailed) });
      dispatch({ type: 'estimate-failed' });
    }
  }

  async function approve() {
    if (step.kind !== 'budget') return;
    setBusy(true);
    setDialogError(null);
    try {
      const generation = step.generation;
      await browserApi().approveGeneration(slug, generation.id);
      dispatch({ type: 'approved', generation: { ...generation, status: 'approved' } });
    } catch (error) {
      setDialogError(describe(error, t.approvedFailed));
    } finally {
      setBusy(false);
    }
  }

  /** Cancel: the estimate stays recorded, but as discarded, so it never lingers as pending. */
  async function cancelBudget() {
    if (step.kind !== 'budget') return;
    const id = step.generation.id;
    dispatch({ type: 'close' });
    try {
      await browserApi().discardGeneration(slug, id);
    } catch {
      // still listed as budgeted on the spend page, where it can be discarded
    }
  }

  async function discardApproved() {
    if (step.kind !== 'approved') return;
    const id = step.generation.id;
    dispatch({ type: 'close' });
    try {
      await browserApi().discardGeneration(slug, id);
      setNotice({ tone: 'ok', text: t.discarded });
    } catch (error) {
      setNotice({ tone: 'error', text: describe(error, copy.spend.failed) });
    }
  }

  async function run() {
    if (step.kind !== 'approved') return;
    const id = step.generation.id;
    dispatch({ type: 'run' });
    try {
      await browserApi().runGeneration(slug, id);
      setNotice({ tone: 'ok', text: t.ran, spend: true });
      announce();
    } catch (error) {
      setNotice({ tone: 'error', text: describe(error, t.runFailed), spend: true });
      announce();
    } finally {
      dispatch({ type: 'run-finished' });
    }
  }

  const generation = step.kind === 'budget' ? step.generation : null;
  const approvedGeneration =
    step.kind === 'approved' || step.kind === 'running' ? step.generation : null;
  const networkEnabled = summary?.network_enabled ?? false;

  return (
    <>
      <DropdownMenu
        open={step.kind === 'menu'}
        onOpenChange={(open) => dispatch({ type: open ? 'open-menu' : 'menu-dismissed' })}
      >
        <DropdownMenuTrigger asChild>
          <Button className="hidden md:inline-flex" disabled={step.kind === 'estimating'}>
            <Sparkles aria-hidden="true" />
            {step.kind === 'estimating' ? t.estimating : copy.shot.newVersion}
            <ChevronDown aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => dispatch({ type: 'choose-upload' })}>
            <ImagePlus aria-hidden="true" />
            {t.upload}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void startGenerate()}>
            <Sparkles aria-hidden="true" />
            {t.generate}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <UploadDialog
        open={step.kind === 'upload'}
        slug={slug}
        code={shot.code}
        copy={copy}
        onClose={() => dispatch({ type: 'close' })}
        onUploaded={(n) => {
          dispatch({ type: 'close' });
          setNotice({ tone: 'ok', text: fmt(t.uploaded, { n }) });
          announce();
        }}
      />

      <BudgetDialog
        row={generation ? toSpendRow(generation, { slug, title: projectTitle }) : null}
        cap={summary?.cap ?? null}
        committed={summary?.committed ?? 0}
        locale={locale}
        copy={copy}
        busy={busy}
        error={dialogError}
        onApprove={() => void approve()}
        onClose={() => void cancelBudget()}
        onRequested={() => {
          // The estimate stays budgeted: the owner approves it from Gasto.
          dispatch({ type: 'close' });
          setNotice({ tone: 'ok', text: copy.access?.blocked.requested ?? '' });
        }}
        extra={
          <div className="mt-4 space-y-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <p className="label-mono">{t.dialogStyle}</p>
                {styleName ? (
                  <span className="bg-accent-soft text-accent rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold">
                    {styleName}
                  </span>
                ) : null}
                {styleChange ? (
                  <a
                    href={styleChange.href}
                    className="text-accent ml-auto text-xs font-medium hover:underline"
                  >
                    {styleChange.label}
                  </a>
                ) : null}
              </div>
              <p className="data-mono mt-1 max-h-24 overflow-y-auto rounded-md border border-border bg-surface-2 p-2 text-xs whitespace-pre-wrap">
                {style.trim() || copy.common.noValue}
              </p>
            </div>
            <div>
              <p className="label-mono">{t.dialogShot}</p>
              <p className="data-mono mt-1 max-h-24 overflow-y-auto rounded-md border border-border bg-surface-2 p-2 text-xs whitespace-pre-wrap">
                {(shot.frame_prompt ?? '').trim() ||
                  (shot.what ?? '').trim() ||
                  copy.common.noValue}
              </p>
            </div>
          </div>
        }
      />

      <Dialog
        open={approvedGeneration !== null}
        onOpenChange={(open) => !open && step.kind === 'approved' && dispatch({ type: 'close' })}
      >
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{t.approvedTitle}</DialogTitle>
          <DialogDescription>
            {fmt(t.approvedBody, { cost: money(approvedGeneration?.estimated_cost ?? null) })}
          </DialogDescription>
          {!networkEnabled ? <p className="mt-3 text-sm text-warn">{t.networkOff}</p> : null}
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button
              variant="ghost"
              disabled={step.kind === 'running'}
              onClick={() => void discardApproved()}
            >
              {t.discard}
            </Button>
            <DialogClose asChild>
              <Button variant="outline" disabled={step.kind === 'running'}>
                {copy.common.close}
              </Button>
            </DialogClose>
            <Button
              disabled={!runAllowed(step, networkEnabled)}
              title={networkEnabled ? undefined : copy.spend.runDisabled}
              onClick={() => void run()}
            >
              {step.kind === 'running'
                ? t.running
                : fmt(t.runNow, { cost: money(approvedGeneration?.estimated_cost ?? null) })}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {notice
        ? createPortal(
            <div
              role="status"
              className={`fixed right-4 bottom-4 z-40 max-w-sm rounded-md border bg-surface p-3 text-sm shadow-[0_20px_60px_rgb(0_0_0/0.5)] ${
                notice.tone === 'error'
                  ? 'border-destructive text-destructive'
                  : 'border-ok text-ok'
              }`}
            >
              <div className="flex items-start gap-3">
                <span>{notice.text}</span>
                {notice.spend ? (
                  <a
                    href={`/p/${encodeURIComponent(slug)}/gasto`}
                    className="shrink-0 text-fg underline"
                  >
                    {t.seeSpend}
                  </a>
                ) : null}
                <button
                  type="button"
                  aria-label={copy.common.close}
                  onClick={() => setNotice(null)}
                  className="shrink-0 text-fg-muted hover:text-fg"
                >
                  ×
                </button>
              </div>
            </div>,
            document.body,
          )
        : null}
    </>
  );
}

function UploadDialog({
  open,
  slug,
  code,
  copy,
  onClose,
  onUploaded,
}: {
  open: boolean;
  slug: string;
  code: string;
  copy: NewFrameVersionCopy;
  onClose: () => void;
  onUploaded: (version: number) => void;
}) {
  const t = copy.frames;
  const [count, setCount] = useState<number | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [activate, setActivate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setFile(null);
    setActivate(false);
    setError(null);
    setCount(null);
    let cancelled = false;
    browserApi()
      .frames(slug, code)
      .then((frames) => !cancelled && setCount(frames.length))
      .catch(() => !cancelled && setError(t.loadFailed));
    return () => {
      cancelled = true;
    };
  }, [open, slug, code, t.loadFailed]);

  const first = count === 0;
  const problem = file ? frameFileProblem(file) : null;
  const problemText =
    problem === 'type'
      ? t.problemType
      : problem === 'size'
        ? t.problemSize
        : problem === 'empty'
          ? t.problemEmpty
          : null;

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    if (!file || problem || count === null) return;
    setBusy(true);
    setError(null);
    try {
      const api = browserApi();
      const asset = await api.uploadAsset(slug, file);
      const frame = await api.addFrame(slug, code, asset.id, activateOnUpload(count > 0, activate));
      onUploaded(frame.version);
    } catch (e) {
      setError(e instanceof ApiError ? copy.errors[e.kind] : t.uploadFailed);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !next && !busy && onClose()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{fmt(t.uploadTitle, { n: (count ?? 0) + 1 })}</DialogTitle>
        <DialogDescription>{t.uploadBody}</DialogDescription>
        <form onSubmit={submit} className="mt-4 space-y-4">
          <div>
            <Label htmlFor="frame-file">{t.file}</Label>
            <input
              ref={input}
              id="frame-file"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              className="block w-full text-sm text-fg file:mr-3 file:h-10 file:rounded-md file:border file:border-control-border file:bg-transparent file:px-4 file:text-sm file:text-fg"
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={first || activate}
              disabled={first || count === null}
              onChange={(event) => setActivate(event.target.checked)}
              className="size-4 accent-[var(--accent)]"
            />
            {t.activate}
          </label>
          {first ? <p className="text-xs text-fg-muted">{t.activateFirst}</p> : null}
          <p aria-live="polite" className="min-h-5 text-sm text-destructive">
            {problemText ?? error}
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" disabled={busy} onClick={onClose}>
              {copy.common.cancel}
            </Button>
            <Button type="submit" disabled={busy || !file || problem !== null || count === null}>
              {busy ? t.uploading : t.uploadAction}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
