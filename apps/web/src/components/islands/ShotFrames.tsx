// SPDX-License-Identifier: AGPL-3.0-or-later
// E8/E9 · Frame area of the shot sheet: the active (or chosen) version big, the versions strip,
// activation, a side-by-side comparison and the prompt each version was made with.
import { Check, Columns2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { formatDateTime } from '../../lib/format.ts';
import {
  defaultComparison,
  FRAMES_CHANGED,
  type FrameVersion,
  fullPrompt,
  newestFirst,
  previewed,
  validComparison,
} from '../../lib/frames.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Select } from '../ui/input.tsx';

export type ShotFramesCopy = Pick<Messages, 'shot' | 'frames' | 'common' | 'errors'>;

// Thumbnails ask the API for a 320 px rendition (`?w=`); they are lazy, decoded off the main
// thread and sized by CSS.
function Thumb({
  asset,
  className,
  label,
  code,
}: {
  asset: string;
  className?: string;
  label: string;
  code: string;
}) {
  return (
    <FrameImage
      src={assetUrl(asset, 320)}
      loading="lazy"
      decoding="async"
      label={label}
      code={code}
      boxClassName={className}
    />
  );
}

export default function ShotFrames({
  slug,
  code,
  alt,
  locale,
  canEdit,
  initial,
  copy,
}: {
  slug: string;
  code: string;
  alt: string;
  locale: Locale;
  canEdit: boolean;
  initial: FrameVersion[];
  copy: ShotFramesCopy;
}) {
  const t = copy.frames;
  const [versions, setVersions] = useState(initial);
  const [chosen, setChosen] = useState<number | null>(null);
  const [comparing, setComparing] = useState<[number, number] | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);

  const reload = useCallback(async () => {
    try {
      const next = await browserApi().frames(slug, code);
      setVersions(next);
      setComparing((pair) => validComparison(next, pair));
    } catch {
      setMessage({ tone: 'error', text: t.loadFailed });
    }
  }, [slug, code, t.loadFailed]);

  useEffect(() => {
    const onChanged = (event: Event) => {
      const detail = (event as CustomEvent<{ code?: string }>).detail;
      if (!detail?.code || detail.code === code) void reload();
    };
    window.addEventListener(FRAMES_CHANGED, onChanged);
    return () => window.removeEventListener(FRAMES_CHANGED, onChanged);
  }, [code, reload]);

  const shown = previewed(versions, chosen);
  const strip = newestFirst(versions);
  const byNumber = (n: number) => versions.find((v) => v.version === n) ?? null;
  const date = (v: FrameVersion) => formatDateTime(locale, v.created_at);
  const originLabel = (v: FrameVersion) => t.origin[v.origin] ?? v.origin;

  async function activate(version: number) {
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().activateFrame(slug, code, version);
      setChosen(null);
      await reload();
      setMessage({ tone: 'ok', text: fmt(t.activated, { n: version }) });
    } catch (error) {
      setMessage({
        tone: 'error',
        text: error instanceof ApiError ? copy.errors[error.kind] : t.activateFailed,
      });
    } finally {
      setBusy(false);
    }
  }

  function toggleCompare() {
    setComparing((pair) => (pair ? null : defaultComparison(versions)));
  }

  const pair = comparing ? [byNumber(comparing[0]), byNumber(comparing[1])] : null;

  return (
    <div>
      {pair?.[0] && pair[1] ? (
        <div className="grid gap-3 sm:grid-cols-2" data-testid="frame-compare">
          {([0, 1] as const).map((side) => {
            const v = pair[side] as FrameVersion;
            return (
              <figure key={side} className="min-w-0">
                <div className="aspect-video overflow-hidden rounded-lg border border-border">
                  <FrameImage
                    src={assetUrl(v.asset, 1280)}
                    alt={fmt(copy.shot.versionActive, { n: v.version })}
                    decoding="async"
                    label={copy.shot.noFrame}
                    code={code}
                  />
                </div>
                <figcaption className="mt-2 flex items-center gap-2">
                  <Select
                    aria-label={side === 0 ? t.compareLeft : t.compareRight}
                    value={v.version}
                    onChange={(event) => {
                      const n = Number(event.target.value);
                      setComparing((current) =>
                        current ? (side === 0 ? [n, current[1]] : [current[0], n]) : current,
                      );
                    }}
                    className="h-8 w-auto min-w-28 text-[0.8125rem]"
                  >
                    {strip.map((s) => (
                      <option key={s.version} value={s.version}>
                        {fmt(t.versionLine, { n: s.version, origin: originLabel(s) })}
                        {s.active ? ' ✓' : ''}
                      </option>
                    ))}
                  </Select>
                  {v.active ? (
                    <span className="data-mono text-[0.625rem] text-accent uppercase">
                      {fmt(copy.shot.versionActive, { n: v.version })}
                    </span>
                  ) : canEdit ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => activate(v.version)}
                    >
                      {t.activateThis}
                    </Button>
                  ) : null}
                </figcaption>
              </figure>
            );
          })}
        </div>
      ) : (
        <div className="aspect-video overflow-hidden rounded-lg border border-border">
          <FrameImage
            src={shown ? assetUrl(shown.asset, 1280) : null}
            alt={alt}
            decoding="async"
            label={copy.shot.noFrame}
            code={code}
          />
        </div>
      )}

      {versions.length > 0 ? (
        <div className="mt-4 flex items-start gap-4">
          <span className="label-mono pt-2">{copy.shot.versions}</span>
          <ul aria-label={t.stripLabel} className="flex min-w-0 flex-1 gap-3 overflow-x-auto pb-1">
            {strip.map((v) => {
              const selected = !comparing && shown?.version === v.version;
              return (
                <li key={v.version} className="shrink-0">
                  <button
                    type="button"
                    aria-pressed={selected}
                    aria-label={fmt(t.versionLine, { n: v.version, origin: originLabel(v) })}
                    onClick={() => {
                      setComparing(null);
                      setChosen(v.version);
                    }}
                    className={cn(
                      'relative block h-16 w-28 overflow-hidden rounded-md border outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      selected ? 'border-2 border-accent' : 'border-border hover:border-fg-muted',
                    )}
                  >
                    <Thumb asset={v.asset} label={copy.shot.noFrame} code={`V${v.version}`} />
                    {v.active ? (
                      <span className="absolute top-1 right-1 inline-flex size-5 items-center justify-center rounded-full bg-accent text-primary-fg">
                        <Check className="size-3" aria-hidden="true" />
                      </span>
                    ) : null}
                  </button>
                  <p
                    className={cn(
                      'data-mono mt-1 text-[0.625rem] uppercase',
                      v.active ? 'text-accent' : 'text-fg-muted',
                    )}
                  >
                    {v.active
                      ? fmt(copy.shot.versionActive, { n: v.version })
                      : fmt(t.versionLine, { n: v.version, origin: originLabel(v) })}
                  </p>
                  {v.active ? (
                    <p className="data-mono text-[0.625rem] text-fg-muted uppercase">
                      {originLabel(v)}
                    </p>
                  ) : null}
                  <p className="data-mono text-[0.625rem] text-fg-muted">{date(v)}</p>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {versions.length >= 2 ? (
          <Button
            size="sm"
            variant="outline"
            aria-pressed={comparing !== null}
            onClick={toggleCompare}
          >
            <Columns2 aria-hidden="true" />
            {comparing ? t.stopCompare : t.compare}
          </Button>
        ) : versions.length === 1 ? (
          <span className="text-xs text-fg-muted">{t.compareNeedTwo}</span>
        ) : null}
        {!comparing && shown && !shown.active && canEdit ? (
          <>
            <span className="data-mono text-xs text-fg-muted">
              {fmt(t.viewing, { n: shown.version })}
            </span>
            <Button size="sm" disabled={busy} onClick={() => activate(shown.version)}>
              {busy ? t.activating : t.activateThis}
            </Button>
          </>
        ) : null}
        <p
          aria-live="polite"
          className={cn(
            'min-h-5 text-xs',
            message?.tone === 'error' ? 'text-destructive' : 'text-ok',
          )}
        >
          {message?.text}
        </p>
      </div>

      {shown && !comparing ? <PromptBlock version={shown} copy={copy} /> : null}
    </div>
  );
}

/** The prompt a version was made with: the shot's own part, then the project style. */
function PromptBlock({ version, copy }: { version: FrameVersion; copy: ShotFramesCopy }) {
  const t = copy.frames;
  const text = fullPrompt(version);
  return (
    <section aria-label={t.promptTitle} className="mt-4 rounded-lg border border-border p-4">
      <h2 className="label-mono">{t.promptTitle}</h2>
      {text === '' ? (
        <p className="mt-2 text-xs text-fg-muted">{t.promptNone}</p>
      ) : (
        <div className="mt-2 space-y-2">
          {version.shot_prompt.trim() ? (
            <div>
              <p className="label-mono text-[0.625rem]">{t.promptShot}</p>
              <p className="data-mono text-xs leading-relaxed whitespace-pre-wrap">
                {version.shot_prompt}
              </p>
            </div>
          ) : null}
          {version.style_prompt.trim() ? (
            <div>
              <p className="label-mono text-[0.625rem]">{t.promptStyle}</p>
              <p className="data-mono text-xs leading-relaxed whitespace-pre-wrap text-fg-muted">
                {version.style_prompt}
              </p>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
