// SPDX-License-Identifier: AGPL-3.0-or-later
// E52 · Takes of the selected cue, newest first: waveform, measurements, what the director asked
// for before the take and what they noted after, badges (estimated latency, clipping, lossy,
// needs review), choose, recolocar con la regla and keep here. Listening plays the take's asset.
import {
  CircleCheck,
  CircleDot,
  Clock,
  CornerDownRight,
  OctagonAlert,
  Pause,
  Play,
  RotateCcw,
  Scissors,
  StickyNote,
  TriangleAlert,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { formatDateTime, formatNumber } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import {
  type FlatCue,
  formatClip,
  formatTc,
  nextTakeNumber,
  punchOverlaps,
  type StudioBlock,
  type StudioTake,
  type StudioView,
  shotAt,
  takesNewestFirst,
  timedShots,
} from '../../lib/studio-api.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Select, Textarea } from '../ui/input.tsx';
import {
  StudioHeader,
  StudioSidebar,
  StudioTabs,
  studioHref,
  TakeHeader,
  Waveform,
} from './StudioParts.tsx';
import { BlockWarnings, MiniTimeline, Stage } from './StudioStage.tsx';
import {
  ignoreKey,
  type StudioCopy,
  useFileDuration,
  useSelectedCue,
  useStudioView,
  useTakePlayer,
} from './StudioState.ts';

const db = (locale: Locale, v: number | undefined) =>
  v === undefined || !Number.isFinite(v) ? null : formatNumber(locale, v, 1);

/** Peak, LUFS and noise of a take, or "unmeasured" while the worker has not finished. */
export function TakeMeasures({
  take,
  locale,
  copy,
}: {
  take: StudioTake;
  locale: Locale;
  copy: StudioCopy;
}) {
  const t = copy.studio.takes;
  const m = take.measurements;
  if (!m || m.peak_dbfs === undefined) return <p className="label-mono">{t.unmeasured}</p>;
  const parts = [
    db(locale, m.peak_dbfs) !== null ? fmt(t.peak, { v: db(locale, m.peak_dbfs) ?? '' }) : null,
    db(locale, m.lufs) !== null ? fmt(t.lufs, { v: db(locale, m.lufs) ?? '' }) : null,
    db(locale, m.noise_floor_dbfs) !== null
      ? fmt(t.noise, { v: db(locale, m.noise_floor_dbfs) ?? '' })
      : null,
  ].filter(Boolean);
  return <p className="label-mono">{parts.join(' · ')}</p>;
}

/** The hole of the block now, against the one the take was recorded with. */
export function holeDelta(take: StudioTake, block: StudioBlock): number | null {
  const was = take.capture?.hole_duration_s;
  if (was === undefined || !block.hole) return null;
  return block.hole.end_s - block.hole.start_s - was;
}

export function TakeBadges({
  take,
  block,
  locale,
  copy,
}: {
  take: StudioTake;
  block: StudioBlock;
  locale: Locale;
  copy: StudioCopy;
}) {
  const t = copy.studio.badges;
  const clipped = take.measurements?.clipped_samples ?? 0;
  const delta = holeDelta(take, block);
  return (
    <>
      {clipped > 0 ? (
        <span className="label-mono border-destructive text-destructive flex items-center gap-1 rounded-full border px-2 py-0.5">
          <OctagonAlert className="size-3" aria-hidden="true" />
          {fmt(t.clipped, { n: clipped })}
        </span>
      ) : null}
      {take.latency_estimated ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <TriangleAlert className="size-3" aria-hidden="true" />
          {t.latencyEstimated}
        </span>
      ) : null}
      {take.lossy ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <TriangleAlert className="size-3" aria-hidden="true" />
          {t.lossy}
        </span>
      ) : null}
      {take.stale ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <Clock className="size-3" aria-hidden="true" />
          {take.stale === 'recorded_before_split' ? t.staleSplit : t.staleMerge}
        </span>
      ) : null}
      {take.needs_review ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <Clock className="size-3" aria-hidden="true" />
          {delta === null
            ? t.review
            : fmt(t.reviewDelta, { s: `${delta > 0 ? '+' : ''}${formatNumber(locale, delta, 1)}` })}
        </span>
      ) : null}
    </>
  );
}

function TakeCard({
  take,
  flat,
  index,
  selected,
  playing,
  position,
  onPlay,
  onSelect,
  canEdit,
  busy,
  locale,
  copy,
  onChoose,
  onPlacement,
  onKeepHere,
  onNote,
  onRetake,
  onPlayRange,
  slug,
}: {
  slug: string;
  onPlayRange: (fromS: number, toS: number) => void;
  take: StudioTake;
  flat: FlatCue;
  index: number;
  selected: boolean;
  playing: boolean;
  position: number;
  onPlay: () => void;
  onSelect: () => void;
  canEdit: boolean;
  busy: boolean;
  locale: Locale;
  copy: StudioCopy;
  onChoose: () => void;
  onPlacement: (placement: 'rule' | 'measured') => void;
  onKeepHere: () => void;
  onNote: (note: string) => void;
  onRetake: (text: string) => Promise<boolean>;
}) {
  const t = copy.studio.takes;
  const d = copy.studio.direction;
  const [retaking, setRetaking] = useState(false);
  const [retakeText, setRetakeText] = useState('');
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(take.note ?? '');
  const n = take.number ?? index + 1;
  const recorded = take.source === 'recorded';
  const fileS = useFileDuration(take.asset_id);
  const [range, setRange] = useState<[number, number] | null>(null);
  const progress =
    playing && fileS
      ? position / fileS
      : playing && take.duration_s > 0
        ? position / (take.duration_s + 6)
        : undefined;
  const canPunch = canEdit && recorded && take.number !== null && fileS !== null;
  const overlaps = range ? punchOverlaps(take, range[0], range[1]) : false;
  const punchHref = range
    ? `${studioHref(slug, 'reader', flat.cue.code)}&punch=${encodeURIComponent(take.id)}&in=${range[0]}&out=${range[1]}`
    : '#';
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the play button is the keyboard route
    <li
      onClick={onSelect}
      className={cn(
        'rounded-lg border p-4',
        take.active
          ? 'border-accent bg-accent-soft'
          : selected
            ? 'border-control-border bg-surface'
            : 'border-border bg-surface',
      )}
    >
      <div className="grid items-center gap-4 md:grid-cols-[auto_minmax(9.375rem,12.5rem)_minmax(0,1fr)_auto]">
        <button
          type="button"
          onClick={onPlay}
          disabled={!take.asset_id}
          aria-label={fmt(playing ? t.pauseTake : t.playTake, { n })}
          className="border-control-border hover:bg-surface-2 flex size-10 items-center justify-center rounded-full border outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {playing ? (
            <Pause className="size-4" aria-hidden="true" />
          ) : (
            <Play className="size-4" aria-hidden="true" />
          )}
        </button>
        <div>
          <h3 className="text-lg">{fmt(t.name, { n })}</h3>
          <p className="label-mono mt-1">
            {formatDateTime(locale, take.created_at)} ·{' '}
            {fmt(t.voice, { d: formatClip(take.duration_s, locale) })}
          </p>
          <p className={cn('label-mono mt-1', take.direction_given && 'text-info')}>
            {take.direction_given
              ? fmt(t.asked, { text: take.direction_given })
              : index === 0 && take.number === 1
                ? t.noRequestFirst
                : t.noRequest}
          </p>
        </div>
        <div className="min-w-0">
          <Waveform
            assetId={take.asset_id}
            progress={progress}
            selection={range && fileS ? [range[0] / fileS, range[1] / fileS] : null}
            label={canPunch ? t.punchSelect : undefined}
            onSelect={
              canPunch && fileS
                ? (a, b) => {
                    const from = Math.round(a * fileS * 10) / 10;
                    const to = Math.round(b * fileS * 10) / 10;
                    setRange(to - from >= 0.3 ? [from, to] : null);
                  }
                : undefined
            }
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <TakeMeasures take={take} locale={locale} copy={copy} />
            <TakeBadges take={take} block={flat.block} locale={locale} copy={copy} />
          </div>
        </div>
        <div className="flex flex-col items-end gap-2">
          {take.active ? (
            <span className="label-mono border-ok text-ok flex items-center gap-1 rounded-full border px-3 py-1.5">
              <CircleCheck className="size-3.5" aria-hidden="true" />
              {t.chosen}
            </span>
          ) : canEdit ? (
            <Button variant="outline" disabled={busy} onClick={onChoose} aria-keyshortcuts="Enter">
              <CircleCheck aria-hidden="true" />
              {t.choose}
            </Button>
          ) : null}
          {canEdit && !retaking ? (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                setRetaking(true);
              }}
              className="text-fg-muted hover:text-fg flex items-center gap-1 text-[0.8125rem]"
            >
              <RotateCcw className="size-3.5" aria-hidden="true" />
              {d.askAnother}
            </button>
          ) : null}
          {canEdit && recorded && take.placement === 'measured' ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => onPlacement('rule')}
              className="text-fg-muted hover:text-fg text-[0.8125rem] underline-offset-2 hover:underline"
            >
              {t.recolocate}
            </button>
          ) : null}
          {canEdit && take.placement === 'rule' ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => onPlacement('measured')}
              className="text-fg-muted hover:text-fg text-[0.8125rem] underline-offset-2 hover:underline"
            >
              {t.backToSaid}
            </button>
          ) : null}
        </div>
      </div>
      {take.needs_review && canEdit ? (
        <div className="border-warn mt-3 flex flex-wrap items-center gap-3 rounded-md border px-3 py-2 text-sm">
          <Clock className="text-warn size-4" aria-hidden="true" />
          <span className="flex-1">{t.reviewBody}</span>
          <Button variant="outline" size="sm" disabled={busy} onClick={onKeepHere}>
            {t.keepHere}
          </Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => onPlacement('rule')}>
            {t.recolocate}
          </Button>
        </div>
      ) : null}
      {retaking ? (
        <div className="border-border mt-3 flex flex-wrap items-start gap-3 border-t pt-3">
          {/* biome-ignore lint/a11y/noLabelWithoutControl: wraps the Textarea component */}
          <label className="border-accent min-w-60 flex-1 rounded-md border px-3 py-2">
            <span className="label-mono text-info block">
              {fmt(d.retakeFor, { n: nextTakeNumber(flat.cue) })}
            </span>
            <Textarea
              value={retakeText}
              onChange={(e) => setRetakeText(e.target.value)}
              rows={2}
              className="mt-1 border-0 bg-transparent px-0"
              autoFocus
            />
          </label>
          <Button variant="ghost" onClick={() => setRetaking(false)}>
            {copy.common.cancel}
          </Button>
          <Button
            disabled={busy || retakeText.trim() === ''}
            onClick={async () => {
              if (await onRetake(retakeText.trim())) {
                setRetakeText('');
                setRetaking(false);
              }
            }}
          >
            <RotateCcw aria-hidden="true" />
            {d.askAnotherTake}
          </Button>
        </div>
      ) : null}
      {range ? (
        <div className="border-border mt-3 flex flex-wrap items-center gap-3 border-t pt-3">
          <CornerDownRight className="text-accent size-3.5" aria-hidden="true" />
          <span className={cn('label-mono min-w-0 flex-1', overlaps ? 'text-warn' : 'text-accent')}>
            {overlaps
              ? t.punchOverlap
              : fmt(t.punchRange, {
                  n,
                  k: take.children.length + 1,
                  from: formatClip(range[0], locale),
                  to: formatClip(range[1], locale),
                })}
          </span>
          <Button
            variant="outline"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              onPlayRange(Math.max(0, range[0] - 1), range[1] + 1);
            }}
          >
            <Play aria-hidden="true" />
            {t.punchListen}
          </Button>
          {overlaps ? null : (
            <a
              href={punchHref}
              onClick={(e) => e.stopPropagation()}
              className="border-control-border hover:bg-surface-2 inline-flex h-8 items-center gap-2 rounded-md border px-3 text-[0.8125rem]"
            >
              <Scissors className="size-3.5" aria-hidden="true" />
              {t.punchRecord}
            </a>
          )}
          <Button
            variant="ghost"
            size="sm"
            onClick={(e) => {
              e.stopPropagation();
              setRange(null);
            }}
          >
            {copy.common.cancel}
          </Button>
        </div>
      ) : null}
      {take.children.length > 0 ? (
        <ul className="border-border mt-3 space-y-1 border-t pt-3">
          {take.children.map((child, i) => (
            <li key={child.id} className="label-mono flex items-center gap-3">
              <CornerDownRight className="size-3" aria-hidden="true" />
              <span>
                {fmt(t.punchChild, {
                  n,
                  k: i + 1,
                  from: formatClip(child.punch_in_s ?? 0, locale),
                  to: formatClip(child.punch_out_s ?? 0, locale),
                })}
              </span>
            </li>
          ))}
          <li className="text-fg-muted text-[0.8125rem]">{t.punchComposed}</li>
        </ul>
      ) : canPunch && !range && selected ? (
        <p className="text-fg-muted mt-2 text-[0.75rem]">{t.punchHint}</p>
      ) : null}
      <div className="mt-3 flex flex-wrap items-start gap-3">
        {editing ? (
          <div className="flex w-full flex-col gap-2">
            <Textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              aria-label={t.noteLabel}
              rows={2}
            />
            <div className="flex gap-2">
              <Button
                size="sm"
                disabled={busy}
                onClick={() => {
                  onNote(draft);
                  setEditing(false);
                }}
              >
                {copy.common.save}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                {copy.common.cancel}
              </Button>
            </div>
          </div>
        ) : (
          <>
            {take.note ? (
              <p className="text-fg-muted text-[0.8125rem] italic">
                {fmt(t.noteShown, { text: take.note })}
              </p>
            ) : null}
            {take.director_note ? (
              <p className="text-fg-muted text-[0.8125rem] italic">
                {fmt(t.directorNote, { text: take.director_note })}
              </p>
            ) : null}
            {canEdit ? (
              <button
                type="button"
                onClick={() => {
                  setDraft(take.note ?? '');
                  setEditing(true);
                }}
                className="text-fg-muted hover:text-fg flex items-center gap-1 text-[0.8125rem]"
              >
                <StickyNote className="size-3.5" aria-hidden="true" />
                {take.note ? t.editNote : t.addNote}
              </button>
            ) : null}
          </>
        )}
      </div>
    </li>
  );
}

export default function StudioTakes({
  slug,
  initial,
  copy,
  locale,
  canEdit,
}: {
  slug: string;
  initial: StudioView;
  copy: StudioCopy;
  locale: Locale;
  canEdit: boolean;
}) {
  const t = copy.studio;
  const d = t.direction;
  const { api, view, busy, notice, run } = useStudioView(slug, initial, copy);
  const { flat, select } = useSelectedCue(view);
  const player = useTakePlayer();
  const [selected, setSelected] = useState<string | null>(null);

  const shots = useMemo(() => timedShots(view), [view]);
  const cue = flat?.cue ?? null;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (ignoreKey(event) || !cue) return;
      if (/^[1-9]$/.test(event.key)) {
        const take = cue.takes.find((x) => x.number === Number(event.key));
        if (take) {
          setSelected(take.id);
          player.play(take);
        }
      } else if (event.key === ' ') {
        event.preventDefault();
        if (player.playingId) player.stop();
        else {
          const take = cue.takes.find((x) => x.id === selected) ?? cue.takes.find((x) => x.active);
          if (take) player.play(take);
        }
      } else if (event.key === 'Enter' && canEdit && selected) {
        const take = cue.takes.find((x) => x.id === selected);
        if (take && !take.active)
          void run(() => api.choose(slug, cue.code, take.id), t.takes.chosenDone);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [cue, selected, canEdit, player, run, api, slug, t.takes.chosenDone]);

  if (!flat || !cue) {
    return <p className="text-fg-muted p-8">{t.empty}</p>;
  }
  const takes = takesNewestFirst(cue);
  const chosen =
    (selected ? takes.find((x) => x.id === selected) : null) ?? takes.find((x) => x.active) ?? null;
  // A phrase with no take of its own sounds with the block's take: show it, not an empty list.
  const blockTakes = flat.block.block_takes;
  const blockTake =
    takes.length === 0 ? (blockTakes.find((x) => x.active) ?? blockTakes[0] ?? null) : null;
  const blockPlaying = blockTake !== null && player.playingId === blockTake.id;
  const playing = takes.find((x) => x.id === player.playingId) ?? (blockPlaying ? blockTake : null);
  const tcIn = cue.tc_in_s ?? 0;
  const playhead = playing ? (playing.file_start_s ?? tcIn) + player.position : tcIn;

  return (
    <div className="flex min-h-[calc(100dvh-4rem)] flex-col">
      <StudioHeader
        slug={slug}
        view={view}
        title={fmt(t.takes.screenTitle, { code: cue.code })}
        kicker={t.kicker}
      >
        <div className="xl:hidden">
          <Select
            aria-label={t.pautado.label}
            value={cue.code}
            onChange={(e) => select(e.target.value)}
            className="w-auto"
          >
            {view.blocks
              .flatMap((b) => b.cues)
              .map((c) => (
                <option key={c.id} value={c.code}>
                  {c.code}
                </option>
              ))}
          </Select>
        </div>
        <StudioTabs
          slug={slug}
          active="takes"
          take={cue.code}
          takeCount={cue.takes.length}
          copy={copy}
        />
        {canEdit ? (
          <a
            href={studioHref(slug, 'reader', cue.code)}
            className="bg-primary text-primary-fg inline-flex h-10 items-center gap-2 rounded-md px-4 text-sm font-medium hover:opacity-90"
          >
            <CircleDot className="size-4" aria-hidden="true" />
            {fmt(t.record.button, { code: cue.code, n: nextTakeNumber(cue) })}
          </a>
        ) : null}
      </StudioHeader>
      <div className="grid flex-1 xl:grid-cols-[15rem_minmax(0,1fr)]">
        <StudioSidebar
          locale={locale}
          view={view}
          current={cue.code}
          onSelect={select}
          copy={copy}
          className="border-border hidden border-r py-4 xl:flex"
        />
        <section className="min-w-0 space-y-4 p-6">
          <div className="border-border bg-surface grid gap-4 rounded-lg border p-4 lg:grid-cols-[minmax(0,23.75rem)_minmax(0,1fr)]">
            <div className="min-w-0 space-y-3">
              <Stage shot={shotAt(shots, playhead)} time={playhead} copy={copy} locale={locale} />
              <TakeHeader flat={flat} locale={locale} copy={copy} />
            </div>
            <div className="min-w-0 space-y-3">
              <div className="flex items-center gap-3">
                <span
                  className="border-control-border flex size-10 shrink-0 items-center justify-center rounded-full border"
                  aria-hidden="true"
                >
                  {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
                </span>
                <div className="min-w-0">
                  <p className="text-[0.9375rem]" aria-live="polite">
                    {blockPlaying
                      ? t.takes.listeningBlock
                      : playing
                        ? fmt(
                            playing.children.length > 0
                              ? t.takes.listeningPunched
                              : t.takes.listeningAlone,
                            { n: playing.number ?? 0 },
                          )
                        : t.takes.pickToListen}
                  </p>
                  <p className="label-mono">
                    {playing
                      ? `${formatTc(player.position, locale)} / ${formatTc(player.duration || playing.duration_s, locale)}`
                      : t.takes.keysHint}
                  </p>
                </div>
              </div>
              <MiniTimeline
                view={view}
                cue={cue}
                take={playing ?? chosen ?? blockTake}
                clipLabel={blockTake && !chosen ? t.takes.blockCurrent : undefined}
                playhead={playhead}
                copy={copy}
                locale={locale}
              />
              {playing ? (
                <p className="text-fg-muted text-[0.8125rem]">{t.takes.aloneNote}</p>
              ) : null}
            </div>
          </div>
          <BlockWarnings warnings={flat.block.warnings} copy={copy} />
          <div className="flex items-baseline justify-between gap-4">
            <p className="label-mono">
              {fmt(t.takes.listTitle, { code: cue.code, n: takes.length })}
            </p>
          </div>
          {notice ? (
            <p
              role={notice.tone === 'error' ? 'alert' : 'status'}
              className={cn(
                'text-sm',
                notice.tone === 'error' ? 'text-destructive' : 'text-fg-muted',
              )}
            >
              {notice.text}
            </p>
          ) : null}
          {takes.length === 0 ? (
            blockTake ? (
              <div className="border-border bg-surface flex flex-wrap items-center gap-4 rounded-lg border p-4">
                <button
                  type="button"
                  onClick={() => player.toggle(blockTake)}
                  aria-label={t.takes.blockListen}
                  className="border-control-border hover:bg-surface-2 flex size-10 shrink-0 items-center justify-center rounded-full border"
                >
                  {blockPlaying ? (
                    <Pause className="size-4" aria-hidden="true" />
                  ) : (
                    <Play className="size-4" aria-hidden="true" />
                  )}
                </button>
                <div className="min-w-0 flex-1 basis-60">
                  <p className="text-[0.9375rem] font-medium">{t.takes.blockCurrent}</p>
                  <p className="text-fg-muted mt-1 text-sm">{t.takes.blockHint}</p>
                </div>
              </div>
            ) : (
              <div className="border-border text-fg-muted rounded-lg border border-dashed p-8 text-center text-sm">
                {t.takes.none}
              </div>
            )
          ) : (
            <ul className="space-y-3">
              {takes.map((take, index) => (
                <TakeCard
                  key={take.id}
                  take={take}
                  flat={flat}
                  index={index}
                  selected={selected === take.id}
                  playing={player.playingId === take.id}
                  position={player.position}
                  onPlay={() => {
                    setSelected(take.id);
                    player.toggle(take);
                  }}
                  onSelect={() => setSelected(take.id)}
                  canEdit={canEdit}
                  busy={busy}
                  locale={locale}
                  copy={copy}
                  onChoose={() =>
                    void run(() => api.choose(slug, cue.code, take.id), t.takes.chosenDone)
                  }
                  onPlacement={(placement) =>
                    void run(() => api.patchTake(slug, take.id, { placement }))
                  }
                  onKeepHere={() => void run(() => api.keepHere(slug, take.id), t.takes.keptDone)}
                  onNote={(note) =>
                    void run(() => api.patchTake(slug, take.id, { note: note || null }))
                  }
                  onRetake={(text) =>
                    run(() => api.requestRetake(slug, cue.code, take.id, text), d.retakeDone)
                  }
                  slug={slug}
                  onPlayRange={(fromS, toS) => {
                    setSelected(take.id);
                    player.play({ ...take, children: [] }, fromS, toS);
                  }}
                />
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
