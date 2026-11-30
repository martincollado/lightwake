// SPDX-License-Identifier: AGPL-3.0-or-later
// E40a · Right inspector of the canvas for the chosen shot. It always fetches the shot fresh (a
// shot accepted from a proposal must show), and its «Director» tab only opens the shared assistant
// panel: it does not rebuild it.
import { Expand, ImageUp, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { assetUrl, browserApi } from '../../lib/api.ts';
import {
  type BoardCopy,
  countShotFindings,
  fetchShotDetail,
  formatShotRange,
  frameAssetId,
  type ShotDetail,
  shotFields,
  shotPageHref,
} from '../../lib/board.ts';
import { coverState } from '../../lib/cover.ts';
import { fmt, plural } from '../../lib/i18n/index.ts';
import { photoRows } from '../../lib/photoFields.ts';
import { cn } from '../../lib/utils.ts';
import { assistant } from '../assistant/assistantStore.ts';
import { useAssistant } from '../assistant/useAssistant.ts';
import { useLiveRefresh } from '../live/useLive.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import FrameImage from '../ui/FrameImage.tsx';

export interface ShotInspectorProps {
  slug: string;
  locale: 'es' | 'en';
  copy: BoardCopy;
  /** The chosen shot code, e.g. `2.6`. */
  code: string;
  onClose: () => void;
}

type Load =
  | { state: 'loading' }
  | { state: 'error' }
  | { state: 'missing' }
  | { state: 'ready'; detail: ShotDetail };

type Tab = 'shot' | 'director';

const iconButton =
  'text-fg-muted hover:bg-surface-2 hover:text-fg inline-flex size-8 items-center justify-center rounded-md outline-none focus-visible:ring-2 focus-visible:ring-accent';
const outlineLink =
  'border-control-border hover:bg-surface-2 inline-flex h-10 flex-1 items-center justify-center gap-2 rounded-md border px-4 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-accent';

export function ShotInspector({ slug, locale, copy, code, onClose }: ShotInspectorProps) {
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [tab, setTab] = useState<Tab>('shot');
  const { findings } = useAssistant();
  const warnings = countShotFindings(findings, code);
  const t = copy.inspector;

  // `attempt` re-runs the load when «Reintentar» is pressed; `code` when another shot is chosen.
  // biome-ignore lint/correctness/useExhaustiveDependencies: attempt is the retry trigger
  useEffect(() => {
    let cancelled = false;
    setLoad({ state: 'loading' });
    setTab('shot');
    fetchShotDetail(browserApi(), slug, code)
      .then((detail) => {
        if (!cancelled) setLoad(detail ? { state: 'ready', detail } : { state: 'missing' });
      })
      .catch(() => {
        if (!cancelled) setLoad({ state: 'error' });
      });
    return () => {
      cancelled = true;
    };
  }, [slug, code, attempt]);

  // Another actor changed the shot (or its frames, gear, places…): show it without a loading flash.
  useLiveRefresh(slug, ['shot'], () => {
    fetchShotDetail(browserApi(), slug, code)
      .then((detail) => {
        if (detail) setLoad({ state: 'ready', detail });
      })
      .catch(() => undefined);
  });

  const directorLabel =
    warnings > 0 ? plural(locale, t.tabDirectorCount, warnings, { n: warnings }) : t.tabDirector;

  const tabClass = (active: boolean) =>
    cn(
      'h-9 flex-1 rounded-md px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent',
      active ? 'bg-surface text-fg border-border border' : 'text-fg-muted hover:text-fg',
    );

  return (
    <aside
      aria-label={t.label}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation();
          onClose();
        }
      }}
      className="bg-surface border-border text-fg relative flex max-h-full w-[21.25rem] flex-col overflow-hidden rounded-xl border"
    >
      <div
        role="tablist"
        aria-label={t.tabsLabel}
        className="bg-surface-2 m-3 flex gap-1 rounded-lg p-1"
      >
        <button
          type="button"
          role="tab"
          id="shot-tab-plano"
          aria-selected={tab === 'shot'}
          aria-controls="shot-panel-plano"
          onClick={() => setTab('shot')}
          className={tabClass(tab === 'shot')}
        >
          {t.tabShot}
        </button>
        <button
          type="button"
          role="tab"
          id="shot-tab-director"
          aria-selected={tab === 'director'}
          aria-controls="shot-panel-director"
          onClick={() => {
            setTab('director');
            assistant.setOpen(true);
          }}
          className={tabClass(tab === 'director')}
        >
          {directorLabel}
        </button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto px-4 pb-4">
        {tab === 'director' ? (
          <section
            id="shot-panel-director"
            role="tabpanel"
            aria-labelledby="shot-tab-director"
            className="flex flex-col items-start gap-3 py-2"
          >
            <p className="text-fg-muted text-sm">{t.directorBody}</p>
            <button
              type="button"
              onClick={() => assistant.setOpen(true)}
              className="border-control-border hover:bg-surface-2 h-9 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {t.directorOpen}
            </button>
          </section>
        ) : (
          <section
            id="shot-panel-plano"
            role="tabpanel"
            aria-labelledby="shot-tab-plano"
            className="flex min-h-0 flex-1 flex-col"
          >
            {load.state === 'loading' ? (
              <div role="status" className="py-4">
                <h2 className="text-xl font-medium">{fmt(t.title, { code })}</h2>
                <p className="text-fg-muted mt-2 text-sm">{copy.common.loading}</p>
              </div>
            ) : null}

            {load.state === 'error' ? (
              <div role="alert" className="flex flex-col items-start gap-3 py-4">
                <h2 className="text-xl font-medium">{fmt(t.title, { code })}</h2>
                <p className="text-warn text-sm">{t.loadFailed}</p>
                <button
                  type="button"
                  onClick={() => setAttempt((n) => n + 1)}
                  className="border-control-border hover:bg-surface-2 h-8 rounded-md border px-3 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {copy.common.retry}
                </button>
              </div>
            ) : null}

            {load.state === 'missing' ? (
              <div className="py-4">
                <h2 className="text-xl font-medium">{t.notFoundTitle}</h2>
                <p className="text-fg-muted mt-2 text-sm">{fmt(t.notFoundBody, { code })}</p>
              </div>
            ) : null}

            {load.state === 'ready' ? (
              <ShotBody
                key={`${load.detail.shot.code}`}
                slug={slug}
                copy={copy}
                detail={load.detail}
              />
            ) : null}
          </section>
        )}
      </div>

      <button
        type="button"
        onClick={onClose}
        aria-label={copy.common.close}
        className={cn(iconButton, 'absolute top-[3.75rem] right-3')}
      >
        <X className="size-4" aria-hidden="true" />
      </button>
    </aside>
  );
}

function ShotBody({ slug, copy, detail }: { slug: string; copy: BoardCopy; detail: ShotDetail }) {
  const { shot, partName, partOrder } = detail;
  const t = copy.inspector;
  const frame = frameAssetId(shot);
  const fields = shotFields(shot);
  const [cover, setCover] = useState(detail.coverAssetId);
  const [coverBusy, setCoverBusy] = useState(false);
  const [coverNote, setCoverNote] = useState<{ ok: boolean; text: string } | null>(null);
  const state = coverState(cover, frame);

  async function makeCover() {
    if (!frame) return;
    setCoverBusy(true);
    setCoverNote(null);
    try {
      await browserApi().setCover(slug, frame);
      setCover(frame);
      setCoverNote({ ok: true, text: t.coverSaved });
    } catch {
      setCoverNote({ ok: false, text: t.coverFailed });
    } finally {
      setCoverBusy(false);
    }
  }
  const labels = { what: t.what, site: t.site, light: t.light, sound: t.sound } as const;
  return (
    <>
      <p className="label-mono">
        {fmt(t.partLine, { part: partOrder, name: partName ?? '' }).replace(/ · $/, '')}
      </p>
      <h2 className="mt-1 pr-8 text-xl font-medium">{fmt(t.title, { code: shot.code })}</h2>

      <div className="border-border mt-3 aspect-video overflow-hidden rounded-lg border">
        <FrameImage
          src={frame ? assetUrl(frame, 1280) : null}
          alt={fmt(t.frameAlt, { code: shot.code })}
          label={t.noFrame}
          code={shot.code}
          loading="lazy"
        />
      </div>

      {state !== 'unavailable' ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {state === 'current' ? (
            <span className="label-mono border-border bg-surface-2 inline-flex h-8 items-center gap-2 rounded-md border px-3">
              <ImageUp className="size-4" aria-hidden="true" />
              {t.isCover}
            </span>
          ) : (
            <button
              type="button"
              disabled={coverBusy}
              onClick={() => void makeCover()}
              className="border-control-border hover:bg-surface-2 inline-flex h-8 items-center gap-2 rounded-md border px-3 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
            >
              <ImageUp className="size-4" aria-hidden="true" />
              {t.useAsCover}
            </button>
          )}
          {coverNote ? (
            <p
              role={coverNote.ok ? 'status' : 'alert'}
              className={cn('text-xs', coverNote.ok ? 'text-fg-muted' : 'text-destructive')}
            >
              {coverNote.text}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <RealityBadge status={shot.reality.status} label={copy.reality[shot.reality.status]} />
        <span className="data-mono text-fg-muted text-xs">
          {formatShotRange(shot.start_s, shot.end_s, (n) => fmt(t.seconds, { n }))}
        </span>
      </div>

      <dl className="mt-4 flex flex-col gap-3">
        {fields.map((field) => (
          <div key={field.key}>
            <dt className="label-mono">{labels[field.key]}</dt>
            <dd className="mt-1 text-sm">{field.value}</dd>
          </div>
        ))}
        {photoRows(shot, {
          orientation: t.orientation,
          takes: t.takes,
          delivery: t.delivery,
          orientations: t.orientations,
          targets: t.targets,
        }).map(([label, value]) => (
          <div key={label}>
            <dt className="label-mono">{label}</dt>
            <dd className="mt-1 text-sm">{value}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-auto flex gap-2 pt-6">
        <a
          href={shotPageHref(slug, shot.code)}
          aria-label={fmt(t.fullSheetLabel, { code: shot.code })}
          className={outlineLink}
        >
          <Expand className="size-4" aria-hidden="true" />
          {t.fullSheet}
        </a>
      </div>
    </>
  );
}
