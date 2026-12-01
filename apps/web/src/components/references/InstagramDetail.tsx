// SPDX-License-Identifier: AGPL-3.0-or-later
// E100c/d/e · Detail of an Instagram reference. Nothing from Instagram is requested until the person
// presses «Cargar publicación de Instagram»: only then an iframe of Instagram's own embed page is
// created (sandboxed, without referrer), and it is removed again on «Ocultar publicación» and when
// the panel closes. A post that never answers (private, removed) ends in the warn state, which the
// browser remembers per reference (see `lib/instagram.ts`).
import {
  Bookmark,
  CircleCheck,
  Clapperboard,
  CloudDownload,
  ExternalLink,
  EyeOff,
  Folder,
  RefreshCw,
  ShieldCheck,
  Trash2,
  TriangleAlert,
  X,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import {
  authorLabel,
  EMBED_FALLBACK_HEIGHT,
  EMBED_TIMEOUT_MS,
  type EmbedState,
  embedSignal,
  embedUrl,
  type InstagramInfo,
  nextEmbedState,
} from '../../lib/instagram.ts';
import {
  type LibraryReference,
  type ProjectRef,
  referenceChips,
  tagLabel,
  userTags,
} from '../../lib/references.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { InstagramIcon } from '../ui/InstagramIcon.tsx';
import { Chip, type RefCopy } from './ReferenceCard.tsx';

const eyebrow = 'data-mono text-[0.6875rem] tracking-[0.18em] uppercase';

export function InstagramDetail({
  reference,
  info,
  projects,
  copy: t,
  locale,
  unavailableAt,
  canWrite,
  onMark,
  onClear,
  onRemove,
  onClose,
}: {
  reference: LibraryReference;
  info: InstagramInfo;
  projects: ProjectRef[];
  copy: RefCopy;
  locale: Locale;
  /** ISO time of the last check that found the post unavailable; null when it was not. */
  unavailableAt: string | null;
  canWrite: boolean;
  onMark: (id: string) => void;
  onClear: (id: string) => void;
  onRemove: (reference: LibraryReference) => Promise<string | null>;
  onClose: () => void;
}) {
  const c = t.instagram;
  const [state, setState] = useState<EmbedState>(unavailableAt ? 'unavailable' : 'idle');
  const [height, setHeight] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [silent, setSilent] = useState(false);
  const frame = useRef<HTMLIFrameElement>(null);
  const author = authorLabel(info);
  const title = reference.title || t.untitled;
  const chips = referenceChips(reference, projects);
  const tags = userTags(reference.tags);

  // While the frame loads: wait for its own answer (a post that exists sends MEASURE/MOUNTED, one
  // that does not stays silent after LOADING) and give up after a while.
  useEffect(() => {
    if (state !== 'loading') return;
    let sawLoading = false;
    const onMessage = (event: MessageEvent) => {
      if (!frame.current || event.source !== frame.current.contentWindow) return;
      const signal = embedSignal(event.origin, event.data);
      if (signal.type === 'loading') sawLoading = true;
      if (signal.type !== 'ready') return;
      if (signal.height) setHeight(signal.height);
      setState((s) => nextEmbedState(s, 'ready'));
      onClear(reference.id);
    };
    // A post that is not there still answers LOADING; a frame that never spoke was blocked or
    // offline, which says nothing about the post and so is not remembered.
    const timer = window.setTimeout(() => {
      if (sawLoading) {
        setState((s) => nextEmbedState(s, 'timeout'));
        onMark(reference.id);
      } else {
        setSilent(true);
        setState((s) => nextEmbedState(s, 'silent'));
      }
    }, EMBED_TIMEOUT_MS);
    window.addEventListener('message', onMessage);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('message', onMessage);
    };
  }, [state, reference.id, onClear, onMark]);

  // Heights keep arriving while the post renders (comments, video): follow them once loaded.
  useEffect(() => {
    if (state !== 'loaded') return;
    const onMessage = (event: MessageEvent) => {
      if (!frame.current || event.source !== frame.current.contentWindow) return;
      const signal = embedSignal(event.origin, event.data);
      if (signal.type === 'ready' && signal.height) setHeight(signal.height);
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [state]);

  const load = () => {
    setHeight(0);
    setSilent(false);
    setState((s) => (s === 'unavailable' ? nextEmbedState(s, 'retry') : nextEmbedState(s, 'load')));
  };
  const checked = unavailableAt
    ? new Intl.DateTimeFormat(locale, { dateStyle: 'short', timeStyle: 'short' }).format(
        new Date(unavailableAt),
      )
    : null;
  const shown = state === 'unavailable';

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-6">
        <div className="flex items-start justify-between gap-4">
          <p className={cn(eyebrow, shown ? 'text-warn' : 'text-fg-muted')}>
            {shown ? c.eyebrowUnavailable : c.eyebrow}
          </p>
          <button
            type="button"
            aria-label={t.close}
            onClick={onClose}
            className="text-fg-muted hover:text-fg focus-visible:ring-accent -m-1 rounded-md p-1 outline-none focus-visible:ring-2"
          >
            <X className="size-5" aria-hidden="true" />
          </button>
        </div>
        <h2 className="font-display text-2xl leading-snug">{title}</h2>
        <div className="flex items-center justify-between gap-3">
          <p className="flex min-w-0 items-center gap-2 text-sm">
            <InstagramIcon className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
            <span className="truncate">{author}</span>
          </p>
          <Button variant="outline" size="sm" asChild>
            <a href={info.url} target="_blank" rel="noopener noreferrer">
              <ExternalLink aria-hidden="true" />
              {c.openInstagram}
            </a>
          </Button>
        </div>

        {state === 'idle' ? (
          <>
            <div className="bg-surface-2 border-border flex flex-col items-center gap-2 rounded-[var(--radius)] border px-6 py-12 text-center">
              <InstagramIcon className="text-fg-muted mb-2 size-8" aria-hidden="true" />
              <p className="font-medium">{c.notLoadedTitle}</p>
              <p className="text-fg-muted max-w-xs text-sm">{c.notLoadedBody}</p>
              <Button className="mt-3" onClick={load}>
                <CloudDownload aria-hidden="true" />
                {c.load}
              </Button>
            </div>
            {silent ? (
              <p role="alert" className="text-warn text-sm">
                {c.noAnswer}
              </p>
            ) : null}
            <p className="text-fg-muted flex items-center gap-2 text-xs">
              <ShieldCheck className="size-3.5 shrink-0" aria-hidden="true" />
              {c.privacyNotice}
            </p>
          </>
        ) : null}

        {shown ? (
          <div
            role="alert"
            className="border-warn bg-surface flex flex-col items-center gap-2 rounded-[var(--radius)] border px-6 py-8 text-center"
          >
            <TriangleAlert className="text-warn size-7" aria-hidden="true" />
            <p className="font-medium">{c.errorTitle}</p>
            <p className="text-fg-muted max-w-sm text-sm">{c.errorBody}</p>
            <Button variant="outline" size="sm" className="mt-2" onClick={load}>
              <RefreshCw aria-hidden="true" />
              {c.retry}
            </Button>
            {checked ? (
              <p className="data-mono text-fg-muted mt-1 text-[0.6875rem] tracking-[0.12em]">
                {fmt(c.checkedAt, { when: checked })}
              </p>
            ) : null}
          </div>
        ) : null}

        {state === 'loading' || state === 'loaded' ? (
          <>
            {state === 'loading' ? (
              <p role="status" className="text-fg-muted py-10 text-center text-sm">
                {c.loading}
              </p>
            ) : null}
            <iframe
              ref={frame}
              src={embedUrl(info)}
              title={fmt(c.embedTitle, { author })}
              sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox"
              referrerPolicy="no-referrer"
              className="w-full rounded-[var(--radius)] border-0"
              style={{ height: state === 'loaded' ? height || EMBED_FALLBACK_HEIGHT : 0 }}
            />
            {state === 'loaded' ? (
              <div className="flex items-center justify-between gap-3">
                <p className="data-mono text-fg-muted flex items-center gap-2 text-[0.6875rem] tracking-[0.12em]">
                  <CircleCheck className="text-ok size-3.5" aria-hidden="true" />
                  {c.loadedStatus}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setState((s) => nextEmbedState(s, 'hide'))}
                >
                  <EyeOff aria-hidden="true" />
                  {c.hide}
                </Button>
              </div>
            ) : null}
          </>
        ) : null}

        {tags.length > 0 || info.collections.length > 0 ? (
          <section className="flex flex-col gap-2" aria-label={c.tags}>
            <h3 className={cn(eyebrow, 'text-fg-muted')}>{c.tags}</h3>
            <div className="flex flex-wrap gap-1.5">
              {tags.map((tag) => (
                <Chip key={tag} icon={null}>
                  #{tagLabel(tag).toLowerCase()}
                </Chip>
              ))}
              {info.collections.map((name) => (
                <Chip
                  key={name}
                  icon={<Bookmark className="size-3.5 shrink-0" aria-hidden="true" />}
                >
                  {fmt(c.collectionChip, { name: tagLabel(name) })}
                </Chip>
              ))}
            </div>
          </section>
        ) : null}

        {chips.project || chips.shot ? (
          <section className="flex flex-col gap-2" aria-label={c.projectAndShot}>
            <h3 className={cn(eyebrow, 'text-fg-muted')}>{c.projectAndShot}</h3>
            <div className="flex flex-wrap gap-1.5">
              {chips.project ? (
                <Chip icon={<Folder className="size-3.5 shrink-0" aria-hidden="true" />}>
                  {chips.project.title}
                </Chip>
              ) : null}
              {chips.shot ? (
                <Chip icon={<Clapperboard className="size-3.5 shrink-0" aria-hidden="true" />}>
                  {fmt(t.shotChip, { code: chips.shot.code })}
                </Chip>
              ) : null}
            </div>
          </section>
        ) : null}

        {reference.note ? (
          <section className="flex flex-col gap-2" aria-label={c.notes}>
            <h3 className={cn(eyebrow, 'text-fg-muted')}>{c.notes}</h3>
            <p className="text-sm leading-relaxed whitespace-pre-wrap">{reference.note}</p>
          </section>
        ) : null}
      </div>

      {canWrite ? (
        <div className="border-border flex flex-col gap-2 border-t p-4">
          {failure ? (
            <p role="alert" className="text-destructive text-xs">
              {failure}
            </p>
          ) : null}
          {confirming ? (
            <div role="alert" className="flex flex-col gap-2.5">
              <p className="text-destructive text-sm">{fmt(t.confirmRemove, { title })}</p>
              <div className="flex justify-end gap-2">
                <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
                  {t.cancel}
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={removing}
                  onClick={async () => {
                    setRemoving(true);
                    const error = await onRemove(reference);
                    setRemoving(false);
                    if (error) setFailure(c.removeFailed);
                    else onClose();
                  }}
                >
                  <Trash2 aria-hidden="true" />
                  {t.confirmRemoveYes}
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex justify-end">
              <Button variant="destructive" onClick={() => setConfirming(true)}>
                <Trash2 aria-hidden="true" />
                {c.remove}
              </Button>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
