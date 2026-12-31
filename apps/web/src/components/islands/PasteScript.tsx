// SPDX-License-Identifier: AGPL-3.0-or-later
// Paste the whole script: a preview deals the paragraphs out to the voice blocks without text, and
// one guarded write puts them there (only `code` and `text`, so takes and settings stay put).
import { ClipboardPaste, Info } from 'lucide-react';
import { type CSSProperties, useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  type PlanRow,
  planScript,
  type ScriptBlock,
  samePlan,
  scriptWrites,
} from '../../lib/pasteScript.ts';
import { createStudioApi, type StudioTake, type StudioView } from '../../lib/studio-api.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';

export type PasteScriptCopy = Pick<Messages, 'pasteScript' | 'common'>;

type Notice = 'changed' | 'stale' | 'failed' | 'forbidden';

const doneKey = (slug: string) => `lw:paste-script:${slug}`;

/** Seconds of the chosen audio of each block (per cue, else the whole-block take). */
function takeSeconds(view: StudioView): Record<string, number> {
  const out: Record<string, number> = {};
  const sum = (takes: StudioTake[]) =>
    takes.reduce((total, take) => total + (take.active ? Number(take.duration_s) : 0), 0);
  for (const block of view.blocks) {
    const total = sum(block.cues.flatMap((cue) => cue.takes)) || sum(block.block_takes);
    if (total > 0) out[block.code] = total;
  }
  return out;
}

/** On a phone, keeps the dialog inside what the on-screen keyboard leaves visible. */
function useVisibleViewport(open: boolean): CSSProperties | undefined {
  const [style, setStyle] = useState<CSSProperties>();
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!open || !viewport) return;
    const phone = window.matchMedia('(max-width: 767.98px)');
    const measure = () =>
      setStyle(phone.matches ? { top: viewport.offsetTop, height: viewport.height } : undefined);
    measure();
    viewport.addEventListener('resize', measure);
    viewport.addEventListener('scroll', measure);
    return () => {
      viewport.removeEventListener('resize', measure);
      viewport.removeEventListener('scroll', measure);
    };
  }, [open]);
  return style;
}

export default function PasteScript({
  slug,
  locale,
  copy,
}: {
  slug: string;
  locale: Locale;
  copy: PasteScriptCopy;
}) {
  const t = copy.pasteScript;
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  /** Set once the script is written: the reload that follows must not ask. */
  const applied = useRef(false);
  const [open, setOpen] = useState(false);
  const [script, setScript] = useState('');
  const [blocks, setBlocks] = useState<ScriptBlock[] | null>(null);
  const [seconds, setSeconds] = useState<Record<string, number>>({});
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [done, setDone] = useState('');
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);
  const viewport = useVisibleViewport(open);

  const plan = useMemo(() => planScript(script, blocks ?? []), [script, blocks]);
  const writable = blocks ? scriptWrites(plan, blocks).length : 0;
  const dirty = script.trim() !== '';

  // The list is rendered by the server: after writing, the page reloads and says what happened.
  useEffect(() => {
    const message = window.sessionStorage.getItem(doneKey(slug));
    if (!message) return;
    window.sessionStorage.removeItem(doneKey(slug));
    // A live region only announces what changes after it is on the page.
    const show = window.setTimeout(() => setDone(message), 200);
    const hide = window.setTimeout(() => setDone(''), 8000);
    return () => {
      window.clearTimeout(show);
      window.clearTimeout(hide);
    };
  }, [slug]);

  useEffect(() => {
    if (!open || !dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      if (!applied.current) event.preventDefault();
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [open, dirty]);

  async function load(): Promise<ScriptBlock[] | null> {
    try {
      const fresh = (await browserApi().project(slug)).voice_blocks;
      setBlocks(fresh);
      setLoadFailed(false);
      return fresh;
    } catch {
      setLoadFailed(true);
      return null;
    }
  }

  function start() {
    setOpen(true);
    setBlocks(null);
    setLoadFailed(false);
    setNotice(null);
    setConfirming(false);
    void load();
    // The seconds are an extra: without them the preview still works.
    createStudioApi(browserApi())
      .view(slug)
      .then((view) => setSeconds(takeSeconds(view)))
      .catch(() => setSeconds({}));
  }

  function close() {
    setOpen(false);
    setScript('');
    setConfirming(false);
  }

  function requestOpen(next: boolean) {
    if (next || busy) return;
    if (dirty) setConfirming(true);
    else close();
  }

  async function apply() {
    if (!blocks) return;
    setBusy(true);
    setNotice(null);
    // Read again just before writing: a new block has no revision to guard it, and a block that
    // got text meanwhile must be skipped, not overwritten.
    const fresh = await load();
    if (!fresh) {
      setLoadFailed(false);
      setNotice('failed');
      setBusy(false);
      return;
    }
    const next = planScript(script, fresh);
    if (!samePlan(plan, next)) {
      setNotice('changed');
      setBusy(false);
      return;
    }
    const writes = scriptWrites(next, fresh);
    try {
      await browserApi().putVoiceBlocks(slug, writes);
    } catch (failure) {
      const status = failure instanceof ApiError ? failure.status : 0;
      if (failure instanceof ApiError && failure.code === 'stale') {
        await load();
        setNotice('stale');
      } else setNotice(status === 403 ? 'forbidden' : 'failed');
      setBusy(false);
      return;
    }
    window.sessionStorage.setItem(doneKey(slug), plural(locale, t.done, writes.length));
    applied.current = true;
    close();
    window.location.reload();
  }

  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const locked =
    plan.locked.length === 0
      ? ''
      : plan.locked.length > 4
        ? plural(locale, t.lockedMany, plan.locked.length)
        : plural(locale, t.locked, plan.locked.length, {
            codes: new Intl.ListFormat(locale).format(plan.locked),
          });

  function row({ code, kind, text, reason }: PlanRow, index: number) {
    return (
      <li
        key={`${code}-${index}`}
        data-kind={kind}
        className={cn(
          'flex flex-col gap-1 rounded-md border bg-bg p-3 @md:flex-row @md:gap-4',
          kind === 'new' && 'border-dashed border-control-border',
        )}
      >
        <div className="shrink-0 @md:w-28">
          <p className="data-mono text-info text-sm">{code}</p>
          {seconds[code] && kind !== 'skipped' ? (
            <p className="text-fg-muted text-xs">
              {fmt(t.seconds, { n: number.format(seconds[code]) })}
            </p>
          ) : null}
          {kind === 'new' ? <p className="text-accent text-xs font-medium">{t.isNew}</p> : null}
        </div>
        <div className="min-w-0 flex-1 text-sm">
          {kind === 'skipped' ? (
            <p className="text-warn text-xs font-medium">
              {reason === 'repeated' ? t.skippedRepeated : t.skippedHasText}
            </p>
          ) : null}
          <p
            className={cn(
              'break-words whitespace-pre-wrap',
              kind === 'skipped' && 'text-fg-muted line-through',
            )}
          >
            {text}
          </p>
        </div>
      </li>
    );
  }

  return (
    <>
      <Button ref={trigger} variant="outline" onClick={start} title={t.open}>
        <ClipboardPaste aria-hidden="true" />
        {/* Icon only in a narrow top bar, like the other actions there. */}
        <span className="tb-label-narrow">{t.open}</span>
      </Button>
      {/* Outside the top bar, which is a closed popover on a phone. */}
      {mounted &&
        createPortal(
          <p
            role="status"
            className={cn(
              'fixed inset-x-4 bottom-4 z-40 mx-auto w-fit rounded-md border bg-surface px-4 py-2 text-sm shadow-lg',
              !done && 'sr-only',
            )}
          >
            {done}
          </p>,
          document.body,
        )}
      <Dialog open={open} onOpenChange={requestOpen}>
        <DialogContent
          closeLabel={copy.common.close}
          style={viewport}
          className="flex h-[min(40rem,calc(100dvh-2rem))] max-w-5xl flex-col p-0 max-md:top-0 max-md:left-0 max-md:h-dvh max-md:w-full max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-none max-md:border-0"
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            textarea.current?.focus();
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            // On a phone the trigger sits in the closed «more» menu: focus goes to its button.
            const button = trigger.current;
            if (button && getComputedStyle(button).visibility !== 'hidden') button.focus();
            else document.querySelector<HTMLElement>('[popovertarget="topbar-menu"]')?.focus();
          }}
        >
          <div className="shrink-0 border-b px-4 py-3 pr-12 md:px-6 md:py-4">
            <DialogTitle>{t.title}</DialogTitle>
            <DialogDescription className="sr-only">{t.help}</DialogDescription>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto md:grid md:grid-cols-[2fr_3fr] md:grid-rows-1 md:overflow-hidden">
            <div className="flex flex-col gap-2 p-4 md:min-h-0 md:px-6">
              <label htmlFor={`${id}-script`} className="text-sm font-medium">
                {t.script}
              </label>
              <textarea
                ref={textarea}
                id={`${id}-script`}
                aria-describedby={`${id}-help`}
                value={script}
                readOnly={busy}
                onChange={(event) => {
                  setScript(event.target.value);
                  setNotice(null);
                  setConfirming(false);
                }}
                className="h-40 w-full resize-none rounded-md border border-control-border bg-bg p-3 text-base outline-none focus-visible:ring-2 focus-visible:ring-accent md:h-auto md:min-h-0 md:flex-1 md:text-sm"
              />
              <p id={`${id}-help`} className="text-fg-muted text-xs">
                {t.help}
              </p>
            </div>
            <section
              aria-labelledby={`${id}-preview`}
              className="@container flex flex-col gap-2 p-4 md:min-h-0 md:overflow-y-auto md:px-6"
            >
              <h3 id={`${id}-preview`} className="text-sm font-medium">
                {t.preview}
              </h3>
              {loadFailed ? (
                <div className="flex flex-col items-start gap-2">
                  <p role="alert" className="text-destructive text-sm">
                    {t.loadFailed}
                  </p>
                  <Button variant="outline" onClick={() => void load()}>
                    {t.retry}
                  </Button>
                </div>
              ) : !blocks ? (
                <p className="text-fg-muted text-sm">{t.loading}</p>
              ) : !dirty ? (
                <p className="text-fg-muted text-sm">{t.previewEmpty}</p>
              ) : (
                <>
                  <ol className="flex flex-col gap-2">{plan.rows.map(row)}</ol>
                  {plan.empty.length > 0 ? (
                    <p className="text-fg-muted text-xs">
                      {t.stillEmpty}: <span className="data-mono">{plan.empty.join(', ')}</span>
                    </p>
                  ) : null}
                </>
              )}
            </section>
          </div>
          <div className="flex shrink-0 flex-col gap-2 border-t px-4 py-3 md:px-6">
            {notice ? (
              <p role="alert" className="text-destructive text-sm">
                {t[notice]}
              </p>
            ) : null}
            {confirming ? (
              <div
                role="alertdialog"
                aria-labelledby={`${id}-discard`}
                className="flex flex-wrap items-center justify-between gap-2"
              >
                <p id={`${id}-discard`} className="text-sm font-medium">
                  {t.discardTitle}
                </p>
                <div className="ml-auto flex gap-2">
                  <Button
                    autoFocus
                    variant="ghost"
                    onClick={() => {
                      setConfirming(false);
                      textarea.current?.focus();
                    }}
                  >
                    {t.keep}
                  </Button>
                  <Button variant="destructive" onClick={close}>
                    {t.discard}
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-fg-muted flex min-w-0 flex-1 basis-56 items-start gap-2 text-xs">
                  <Info className="size-4 shrink-0" aria-hidden="true" />
                  <span>
                    {locked} {t.audioSafe}
                  </span>
                </p>
                <Button
                  className="ml-auto max-sm:w-full"
                  disabled={busy || writable === 0}
                  onClick={() => void apply()}
                >
                  {busy ? t.applying : plural(locale, t.apply, writable)}
                </Button>
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
