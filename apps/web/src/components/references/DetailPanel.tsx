// SPDX-License-Identifier: AGPL-3.0-or-later
// E91b · Detail of a selected search result: image, who and under which licence, the attribution to
// copy and the saves (to the shot in context, to the library). A column on wide pages and the body
// of a bottom sheet on narrow ones; the API calls are the ones the old drawer made.
import {
  Bookmark,
  CircleCheck,
  Clapperboard,
  Copy,
  ExternalLink,
  TriangleAlert,
  X,
} from 'lucide-react';
import { useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { isRestricted, type RefResult, referencesClient } from '../../lib/references.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Input } from '../ui/input.tsx';
import { SourcePill } from './ReferenceCard.tsx';

type Status = { tone: 'ok' | 'error'; text: string };

const previewOf = (r: RefResult) =>
  r.asset_id ? assetUrl(r.asset_id, 1280) : (r.preview_url ?? r.thumb_url);

export function DetailPanel({
  result,
  copy: t,
  errors,
  canWrite,
  shot,
  project,
  onClose,
  onSaved,
  asSheet = false,
}: {
  result: RefResult;
  copy: Messages['references'];
  errors: Messages['errors'];
  canWrite: boolean;
  shot: string | null;
  project: string | null;
  onClose: () => void;
  onSaved: () => Promise<void>;
  /** Inside a bottom sheet: no frame of its own. */
  asSheet?: boolean;
}) {
  const [asking, setAsking] = useState(false);
  const [code, setCode] = useState('');
  const [working, setWorking] = useState(false);
  const [copied, setCopied] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const preview = previewOf(result);
  const isLibrary = result.provider === 'library';
  const providerName = t.providers[result.provider];
  const title = result.title || t.untitled;
  const licence = result.license.name || t.noLicense;

  async function save(target: string | null) {
    setWorking(true);
    setStatus(null);
    try {
      const out = await referencesClient(browserApi()).save({
        provider: result.provider,
        id: result.id,
        ...(target ? { shot: target } : {}),
        ...(target && project ? { project } : {}),
      });
      await onSaved();
      const base =
        out.stored === 'link'
          ? t.savedLink
          : out.stored === 'existing'
            ? t.savedExisting
            : t.savedCopy;
      setStatus({
        tone: 'ok',
        text: target ? `${base} ${fmt(t.savedShot, { code: target })}` : base,
      });
    } catch (error) {
      const text =
        error instanceof ApiError
          ? error.status === 403
            ? t.noWrite
            : (errors[error.kind] ?? t.saveFailed)
          : t.saveFailed;
      setStatus({ tone: 'error', text: `${t.saveFailed} ${text}` });
    } finally {
      setWorking(false);
    }
  }

  async function copyText() {
    try {
      await navigator.clipboard.writeText(result.attribution);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard blocked: the text is selectable in the field.
    }
  }

  const link = (href: string | null, text: string) =>
    href ? (
      <a href={href} target="_blank" rel="noopener noreferrer" className="underline">
        {text}
      </a>
    ) : (
      text
    );

  const body = (
    <>
      <div className="relative flex h-52 items-center justify-center overflow-hidden">
        <FrameImage
          src={preview || null}
          alt={fmt(t.thumbAlt, { title })}
          label={t.noImage}
          referrerPolicy="no-referrer"
        />
        <SourcePill>{providerName}</SourcePill>
        <button
          type="button"
          aria-label={t.close}
          onClick={onClose}
          className="focus-visible:ring-accent absolute top-2.5 right-2.5 inline-flex size-[1.875rem] items-center justify-center rounded-full bg-[rgb(10_10_10/0.8)] text-white outline-none focus-visible:ring-2"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>
      <div className="flex flex-col gap-4 p-5">
        <h2 className="font-display text-xl leading-snug">{title}</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-2 text-sm">
          <dt className="text-fg-muted">{t.detailSource}</dt>
          <dd>{providerName}</dd>
          <dt className="text-fg-muted">{t.detailAuthor}</dt>
          <dd>{link(result.author_url, result.author || t.unknownAuthor)}</dd>
          <dt className="text-fg-muted">{t.license}</dt>
          <dd>{link(result.license.url, licence)}</dd>
        </dl>
        {isRestricted(result.license.code) ? (
          <p className="text-warn flex items-start gap-2 text-[0.8125rem]">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {t.restricted}
          </p>
        ) : null}
        {result.attribution ? (
          <div>
            <p className="text-fg-muted pb-1.5 text-sm">{t.attribution}</p>
            <div className="flex gap-2">
              <Input
                readOnly
                aria-label={t.attributionField}
                value={result.attribution}
                onFocus={(e) => e.currentTarget.select()}
                className="min-w-0 flex-1 truncate"
              />
              <Button type="button" variant="outline" onClick={() => void copyText()}>
                <Copy aria-hidden="true" />
                {copied ? t.copied : t.copy}
              </Button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-col gap-2">
          {status ? (
            <p
              role="status"
              className={cn(
                'flex items-start gap-2 text-sm',
                status.tone === 'error' ? 'text-destructive' : 'text-ok',
              )}
            >
              {status.tone === 'error' ? (
                <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              ) : (
                <CircleCheck className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              )}
              {status.text}
            </p>
          ) : null}
          {/* One primary: the shot in context when there is one, else the library. */}
          {shot ? (
            <Button disabled={!canWrite || working} onClick={() => void save(shot)}>
              <Clapperboard aria-hidden="true" />
              {working ? t.saving : fmt(t.saveShot, { code: shot })}
            </Button>
          ) : null}
          {!isLibrary ? (
            <Button
              variant={shot ? 'outline' : 'default'}
              disabled={!canWrite || working}
              onClick={() => void save(null)}
            >
              <Bookmark aria-hidden="true" />
              {working ? t.saving : t.saveLibrary}
            </Button>
          ) : null}
          {!shot ? (
            asking ? (
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (code.trim()) void save(code.trim());
                }}
              >
                <Input
                  aria-label={t.shotCodeLabel}
                  placeholder="1.1"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  className="min-w-0 flex-1"
                />
                <Button
                  type="submit"
                  variant="outline"
                  disabled={!canWrite || working || !code.trim()}
                >
                  <Clapperboard aria-hidden="true" />
                  {t.saveShotAsk.replace('…', '')}
                </Button>
              </form>
            ) : (
              <Button
                variant={isLibrary ? 'default' : 'outline'}
                disabled={!canWrite || working}
                onClick={() => setAsking(true)}
              >
                <Clapperboard aria-hidden="true" />
                {t.saveShotAsk}
              </Button>
            )
          ) : null}
          {result.source_url ? (
            <Button asChild variant="ghost">
              <a href={result.source_url} target="_blank" rel="noopener noreferrer">
                {fmt(t.viewIn, { provider: providerName })}
                <ExternalLink aria-hidden="true" />
              </a>
            </Button>
          ) : null}
        </div>
        <p className="text-fg-muted text-xs">{t.saveNote}</p>
      </div>
    </>
  );

  if (asSheet) return <div className="overflow-y-auto">{body}</div>;
  return (
    <aside
      aria-label={t.drawerTitle}
      className="bg-surface border-border sticky top-4 w-full self-start overflow-hidden rounded-[var(--radius)] border"
    >
      {body}
    </aside>
  );
}
