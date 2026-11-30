// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Shooting guide: options, "Generate guide" (queues the worker job), the list of earlier
// guides (polled while one is pending), download and an inline sandboxed preview.
import {
  Check,
  CircleCheck,
  CircleX,
  Download,
  ExternalLink,
  Eye,
  FileDown,
  Loader,
  Minus,
  Plus,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { assetUrl, browserApi } from '../../lib/api.ts';
import {
  type ContainsLine,
  containsLines,
  type ExportGuideText,
  type GuideContents,
  type GuideTheme,
  phoneScale,
  themeName,
} from '../../lib/exportGuide.ts';
import {
  type ExportRow,
  guideExports,
  isPending,
  latestReadyGuide,
  listExports,
  previewGuide,
  requestGuide,
  shouldPollGuides,
} from '../../lib/exports.ts';
import { formatDate, formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

export type ExportGuideCopy = Pick<Messages, 'exportScreens' | 'common'> & {
  guide: ExportGuideText;
};

const SCREEN_W = 390;
const SCREEN_H = 780;

const POLL_MS = 2500;

const STATUS_TONE: Record<string, string> = {
  pending: 'text-fg-muted',
  running: 'text-info',
  done: 'text-ok',
  failed: 'text-destructive',
};

export default function ExportGuidePanel({
  slug,
  locale,
  initialRows,
  initialShots,
  themes,
  disabled = false,
  copy,
}: {
  slug: string;
  locale: Locale;
  initialRows: ExportRow[];
  initialShots: string[];
  themes: GuideTheme[];
  disabled?: boolean;
  copy: ExportGuideCopy;
}) {
  const t = copy.exportScreens;
  const g = copy.guide;
  const [rows, setRows] = useState(initialRows);
  const [shots, setShots] = useState(initialShots);
  const [dates, setDates] = useState<string[]>([]);
  const [draftDate, setDraftDate] = useState('');
  const [theme, setTheme] = useState<string | null>(themes[0]?.id ?? null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  // The current guide, rendered by the API with the chosen options (no worker needed).
  const [live, setLive] = useState<{ html: string; contents: GuideContents } | null>(null);
  const [liveState, setLiveState] = useState<'loading' | 'ready' | 'error'>('loading');
  // A stored guide chosen from the history. The API serves stored HTML as an attachment with
  // `CSP: sandbox` (it never runs script from our origin), which a frame cannot render, so the
  // HTML is fetched and shown through `srcdoc`. With `sandbox="allow-scripts"` and no
  // `allow-same-origin` the guide's own script runs in an opaque origin: it still cannot reach
  // our cookies or API.
  const [stored, setStored] = useState<{ assetId: string; html: string | null } | null>(null);

  const refresh = useCallback(async () => {
    try {
      setRows(await listExports(browserApi(), slug));
    } catch {
      setMessage({ tone: 'error', text: t.refreshFailed });
    }
  }, [slug, t.refreshFailed]);

  const polling = shouldPollGuides(rows);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [polling, refresh]);

  // Re-render the live preview when an option changes (debounced; the last answer wins).
  useEffect(() => {
    let current = true;
    setLiveState('loading');
    const timer = setTimeout(() => {
      previewGuide(browserApi(), slug, { dates, shots, theme })
        .then((answer) => {
          if (!current) return;
          setLive(answer);
          setLiveState('ready');
        })
        .catch(() => current && setLiveState('error'));
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [slug, dates, shots, theme]);

  async function generate() {
    setBusy(true);
    setMessage(null);
    try {
      await requestGuide(browserApi(), slug, { dates, shots, theme });
      setMessage({ tone: 'ok', text: t.requested });
      await refresh();
    } catch {
      setMessage({ tone: 'error', text: t.requestFailed });
    } finally {
      setBusy(false);
    }
  }

  function addDate() {
    if (draftDate && !dates.includes(draftDate)) setDates([...dates, draftDate].sort());
    setDraftDate('');
  }

  const guides = guideExports(rows);
  const storedRow = previewId ? guides.find((row) => row.id === previewId && row.asset_id) : null;
  const storedAsset = storedRow?.asset_id ?? null;
  useEffect(() => {
    if (!storedAsset) return;
    let alive = true;
    fetch(assetUrl(storedAsset), { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))
      .then((html) => alive && setStored({ assetId: storedAsset, html }))
      .catch(() => alive && setStored({ assetId: storedAsset, html: null }));
    return () => {
      alive = false;
    };
  }, [storedAsset]);

  const lastReady = latestReadyGuide(rows);
  const statusLabel: Record<string, string> = {
    pending: t.statusPending,
    running: t.statusRunning,
    done: t.statusDone,
    failed: t.statusFailed,
  };

  const showingStored = storedRow !== null && storedRow !== undefined;
  const frameHtml = showingStored
    ? stored?.assetId === storedAsset
      ? (stored?.html ?? null)
      : ''
    : (live?.html ?? null);
  const frameFailed = showingStored ? frameHtml === null : liveState === 'error' && !live;
  const frameLoading = showingStored ? frameHtml === '' : liveState === 'loading';
  const lines: ContainsLine[] = live ? containsLines(g, live.contents, locale) : [];

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-x-10 gap-y-6 @3xl:grid-cols-[minmax(0,1fr)_19.5rem]">
      <div className="flex min-w-0 flex-col gap-7">
        <fieldset disabled className="opacity-60">
          <legend className="label-mono pb-2">{t.audio}</legend>
          <div className="grid gap-2 @2xl:grid-cols-3">
            {[
              { label: t.audioEmbedded, note: g.audioEmbeddedNote },
              { label: t.audioSeparate, note: g.audioSeparateNote },
              { label: g.audioNone, note: g.audioNoneNote },
            ].map((option) => (
              <label
                key={option.label}
                className="border-border bg-surface flex items-center gap-3 rounded-lg border px-3 py-2"
              >
                <input type="radio" name="guide-audio" disabled />
                <span className="flex flex-col">
                  <span className="text-sm">{option.label}</span>
                  <span className="text-fg-muted text-xs">{option.note}</span>
                </span>
              </label>
            ))}
          </div>
          <p className="text-fg-muted mt-2 text-xs">{t.audioNote}</p>
        </fieldset>

        {themes.length > 0 ? (
          <fieldset className="flex flex-col gap-2">
            <legend className="label-mono pb-2">{g.themeLabel}</legend>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] gap-3">
              {themes.map((option) => {
                const selected = option.id === theme;
                return (
                  <label
                    key={option.id}
                    className={`has-[:focus-visible]:ring-accent flex cursor-pointer flex-col gap-3 rounded-lg border px-3 py-3 transition-colors has-[:focus-visible]:ring-2 ${
                      selected
                        ? 'border-accent bg-accent-soft border-2'
                        : 'border-border bg-surface hover:bg-surface-2'
                    }`}
                  >
                    <input
                      type="radio"
                      name="guide-theme"
                      className="sr-only"
                      checked={selected}
                      onChange={() => setTheme(option.id)}
                    />
                    <span className="flex gap-1" aria-hidden="true">
                      {(['night', 'paper', 'ink', 'accent'] as const).map((key) => (
                        <span
                          key={key}
                          className="border-control-border/40 h-4 w-7 rounded-sm border"
                          style={{ backgroundColor: option.colors[key] }}
                        />
                      ))}
                    </span>
                    <span className="text-sm">{themeName(g, option, locale)}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>
        ) : null}

        <div className="grid gap-5 @2xl:grid-cols-2">
          <div>
            <Label>{t.shots}</Label>
            {shots.length === 0 ? (
              <p className="text-sm">{t.shotsAll}</p>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-sm">
                  {plural(locale, t.shotsSome, shots.length, { codes: shots.join(', ') })}
                </p>
                <Button variant="ghost" size="sm" onClick={() => setShots([])}>
                  {t.clearShots}
                </Button>
              </div>
            )}
          </div>

          <div>
            <Label htmlFor="guide-date">{t.dates}</Label>
            <div className="flex flex-wrap gap-2">
              <Input
                id="guide-date"
                className="min-w-40 flex-1"
                type="date"
                value={draftDate}
                onChange={(event) => setDraftDate(event.target.value)}
              />
              <Button variant="outline" onClick={addDate} disabled={!draftDate}>
                <Plus aria-hidden="true" />
                {t.addDate}
              </Button>
            </div>
            {dates.length > 0 && (
              <ul className="mt-2 flex flex-wrap gap-2">
                {dates.map((date) => (
                  <li
                    key={date}
                    className="border-control-border flex items-center gap-1 rounded-md border py-0.5 pr-1 pl-2 text-sm"
                  >
                    {formatDate(locale, date)}
                    <button
                      type="button"
                      aria-label={fmt(t.removeDate, { date })}
                      className="text-fg-muted hover:text-fg rounded p-1"
                      onClick={() => setDates(dates.filter((d) => d !== date))}
                    >
                      <X className="size-3.5" aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <p className="text-fg-muted mt-1.5 text-xs">{t.datesNote}</p>
          </div>
        </div>

        <div className="flex flex-col gap-2">
          <p className="label-mono">{g.containsLabel}</p>
          {lines.length === 0 ? (
            <p className="text-fg-muted text-sm">
              {liveState === 'error' ? g.previewError : g.previewLoading}
            </p>
          ) : (
            <ul className="flex flex-col gap-2">
              {lines.map((line) => (
                <li key={line.key} className="flex items-start gap-3 text-sm">
                  {line.included ? (
                    <Check className="text-ok mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  ) : (
                    <Minus className="text-fg-muted mt-0.5 size-4 shrink-0" aria-hidden="true" />
                  )}
                  <span className={line.included ? '' : 'text-fg-muted'}>{line.text}</span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Button onClick={generate} disabled={disabled || busy}>
            {busy ? (
              <Loader className="animate-spin" aria-hidden="true" />
            ) : (
              <FileDown aria-hidden="true" />
            )}
            {busy ? t.generating : t.generate}
          </Button>
          <p className="text-fg-muted text-sm">
            {lastReady
              ? fmt(g.last, { date: formatDateTime(locale, lastReady.created_at) })
              : g.lastNone}
          </p>
          <p aria-live="polite" className="w-full text-sm">
            {message ? (
              <span className={message.tone === 'ok' ? 'text-ok' : 'text-destructive'}>
                {message.text}
              </span>
            ) : null}
          </p>
        </div>
      </div>

      <section
        aria-label={t.previewTitle}
        className="flex flex-col items-center gap-3 @3xl:sticky @3xl:top-4 @3xl:self-start"
      >
        <p className="label-mono">{g.previewLabel}</p>
        <PhoneFrame
          html={frameHtml}
          loading={frameLoading}
          failed={frameFailed}
          frameTitle={t.previewFrame}
          loadingText={g.previewLoading}
          failedText={g.previewError}
        />
        {showingStored && storedRow ? (
          <div className="flex flex-col items-center gap-1 text-center">
            <p className="text-fg-muted text-xs">
              {fmt(g.previewStored, { date: formatDateTime(locale, storedRow.created_at) })}
            </p>
            <Button variant="ghost" size="sm" onClick={() => setPreviewId(null)}>
              {g.previewBack}
            </Button>
          </div>
        ) : null}
      </section>

      <section className="border-border bg-surface rounded-lg border p-5 @3xl:col-span-2">
        <h2 className="font-display text-xl">{t.historyTitle}</h2>
        {guides.length === 0 ? (
          <p className="text-fg-muted mt-2 text-sm">{t.historyEmpty}</p>
        ) : (
          <ul className="divide-border mt-3 divide-y">
            {guides.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center gap-3 py-2.5">
                <span className={`flex items-center gap-1.5 text-sm ${STATUS_TONE[row.status]}`}>
                  {row.status === 'done' ? (
                    <CircleCheck className="size-4" aria-hidden="true" />
                  ) : row.status === 'failed' ? (
                    <CircleX className="size-4" aria-hidden="true" />
                  ) : (
                    <Loader className="size-4 animate-spin" aria-hidden="true" />
                  )}
                  {statusLabel[row.status] ?? row.status}
                </span>
                <span className="text-fg-muted text-sm">
                  {formatDateTime(locale, row.created_at)}
                </span>
                {row.status === 'failed' && row.error ? (
                  <span className="text-destructive text-sm">{row.error}</span>
                ) : null}
                {isPending(row.status) ? (
                  <span className="text-fg-muted text-xs">{t.workerHint}</span>
                ) : null}
                {row.status === 'done' && row.asset_id ? (
                  <span className="ml-auto flex flex-wrap gap-2">
                    <Button variant="ghost" size="sm" onClick={() => setPreviewId(row.id)}>
                      <Eye aria-hidden="true" />
                      {t.preview}
                    </Button>
                    <Button asChild variant="outline" size="sm">
                      <a
                        href={`/p/${encodeURIComponent(slug)}/guia?id=${row.id}`}
                        target="_blank"
                        rel="noopener"
                      >
                        <ExternalLink aria-hidden="true" />
                        {t.openFull}
                      </a>
                    </Button>
                    <Button asChild variant="outline" size="sm">
                      <a href={assetUrl(row.asset_id)} download={`${slug}-guide.html`}>
                        <Download aria-hidden="true" />
                        {t.download}
                      </a>
                    </Button>
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

/** The guide inside a phone: the iframe is always 390 CSS px wide (what the guide is built for) and
 * the whole screen is scaled down when the column is narrower. */
function PhoneFrame({
  html,
  loading,
  failed,
  frameTitle,
  loadingText,
  failedText,
}: {
  html: string | null;
  loading: boolean;
  failed: boolean;
  frameTitle: string;
  loadingText: string;
  failedText: string;
}) {
  const screenRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  useEffect(() => {
    const node = screenRef.current;
    if (!node) return;
    const measure = () => setScale(phoneScale(node.clientWidth, SCREEN_W));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return (
    <div className="border-control-border bg-bg w-full max-w-[19.5rem] rounded-[2.5rem] border-[6px] p-1.5">
      <div
        ref={screenRef}
        className="bg-surface relative overflow-hidden rounded-[2rem]"
        style={{ height: SCREEN_H * scale }}
      >
        {failed ? (
          <p className="text-destructive p-6 text-sm">{failedText}</p>
        ) : html ? (
          <iframe
            title={frameTitle}
            srcDoc={html}
            sandbox="allow-scripts"
            className="border-0 bg-white"
            style={{
              width: SCREEN_W,
              height: SCREEN_H,
              transform: `scale(${scale})`,
              transformOrigin: 'top left',
            }}
          />
        ) : null}
        {loading ? (
          <div
            role="status"
            className="bg-bg/70 absolute inset-0 flex items-center justify-center gap-2 text-sm"
          >
            <Loader className="size-4 animate-spin" aria-hidden="true" />
            {loadingText}
          </div>
        ) : null}
      </div>
    </div>
  );
}
