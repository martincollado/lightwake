// SPDX-License-Identifier: AGPL-3.0-or-later
// E53 · Voice direction: the vision of the voice, the selected take (TCR, speaker, pautado with
// cuts between words, the indication), its takes with the director's notes, retake with a text
// and choose, the pautado status and the history. Whoever can edit directs (spec §5.1).
import {
  CircleCheck,
  Eye,
  History,
  MessageSquareQuote,
  Pause,
  Play,
  RotateCcw,
  Scissors,
  User,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { formatDate, formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import { guarded, patchKeeping, type StaleInfo, threeWayDiff } from '../../lib/stale.ts';
import {
  type CueMark,
  type CuePatch,
  type FlatCue,
  formatClip,
  formatTc,
  type HistoryEntry,
  type MarkKind,
  nextTakeNumber,
  parseTc,
  type StudioCue,
  type StudioTake,
  type StudioView,
  shotAt,
  takesNewestFirst,
  timedShots,
  toggleMark,
  wordGaps,
} from '../../lib/studio-api.ts';
import { cn } from '../../lib/utils.ts';
import StaleBanner from '../live/StaleBanner.tsx';
import { useEditingPresence, useLive } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { Input, Select, Textarea } from '../ui/input.tsx';
import NarratorPicker from './NarratorPicker.tsx';
import { StateLine, StudioSidebar, Waveform } from './StudioParts.tsx';
import { Stage } from './StudioStage.tsx';
import {
  ignoreKey,
  type StudioCopy,
  useSelectedCue,
  useStudioView,
  useTakePlayer,
} from './StudioState.ts';
import { TakeBadges, TakeMeasures } from './StudioTakeBadges.tsx';

const MARK_GLYPH: Record<MarkKind, string> = { pause: '/', long_pause: '//', breath: '’' };

/** A cue's words with a thin button in every gap: click one to cut or mark there. */
function CueText({
  cue,
  gap,
  onGap,
  canEdit,
  copy,
  muted,
}: {
  cue: StudioCue;
  gap: number | null;
  onGap: (pos: number) => void;
  canEdit: boolean;
  copy: StudioCopy;
  muted: boolean;
}) {
  const t = copy.studio.direction;
  const words = wordGaps(cue.text, cue.text_start);
  return (
    <p className={cn('text-[0.9375rem] leading-relaxed', muted && 'text-fg-muted')}>
      {words.map((w, i) => {
        const start = w.endPos - w.word.length;
        const nextStart = words[i + 1]
          ? (words[i + 1] as { endPos: number; word: string }).endPos -
            (words[i + 1] as { word: string }).word.length
          : Number.POSITIVE_INFINITY;
        const marks = cue.marks.filter((m) => m.pos >= w.endPos && m.pos < nextStart);
        void start;
        return (
          <span key={w.endPos}>
            {w.word}
            {marks.map((m) => (
              <span
                role="img"
                key={`${m.pos}-${m.kind}`}
                className="text-info ml-1"
                aria-label={copy.studio.marks[m.kind]}
              >
                {MARK_GLYPH[m.kind]}
              </span>
            ))}
            {canEdit ? (
              <button
                type="button"
                aria-label={fmt(t.gapLabel, { word: w.word })}
                aria-pressed={gap === w.endPos}
                onClick={() => onGap(w.endPos)}
                className={cn(
                  'mx-0.5 inline-block h-4 w-2 translate-y-0.5 rounded-sm align-baseline outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  gap === w.endPos ? 'bg-accent' : 'hover:bg-accent/40',
                )}
              />
            ) : (
              ' '
            )}
          </span>
        );
      })}
    </p>
  );
}

function VisionCard({
  view,
  canEdit,
  busy,
  locale,
  copy,
  onSave,
}: {
  view: StudioView;
  canEdit: boolean;
  busy: boolean;
  locale: Locale;
  copy: StudioCopy;
  onSave: (body: string) => Promise<boolean>;
}) {
  const t = copy.studio.direction;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(view.vision?.body_md ?? '');
  return (
    <section className="border-border bg-surface rounded-lg border p-5">
      <header className="mb-2 flex items-center justify-between gap-3">
        <p className="label-mono text-info flex items-center gap-2">
          <Eye className="size-4" aria-hidden="true" />
          {t.vision}
        </p>
        <div className="flex items-center gap-3">
          {view.vision ? (
            <p className="label-mono">{formatDate(locale, view.vision.updated_at)}</p>
          ) : null}
          {canEdit && !editing ? (
            <button
              type="button"
              onClick={() => {
                setDraft(view.vision?.body_md ?? '');
                setEditing(true);
              }}
              className="label-mono hover:text-fg"
            >
              {t.edit}
            </button>
          ) : null}
        </div>
      </header>
      {editing ? (
        <div className="space-y-3">
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            rows={4}
            aria-label={t.vision}
          />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={busy}
              onClick={async () => {
                if (await onSave(draft)) setEditing(false);
              }}
            >
              {copy.common.save}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              {copy.common.cancel}
            </Button>
          </div>
        </div>
      ) : view.vision?.body_md ? (
        <p className="whitespace-pre-line text-[0.9375rem]">{view.vision.body_md}</p>
      ) : (
        <p className="text-fg-muted text-sm">{t.visionEmpty}</p>
      )}
    </section>
  );
}

function TcField({
  label,
  value,
  locale,
  disabled,
  onCommit,
}: {
  label: string;
  value: number | null;
  locale: Locale;
  disabled: boolean;
  onCommit: (seconds: number | null) => void;
}) {
  const shown = formatTc(value, locale);
  const [draft, setDraft] = useState(shown);
  useEffect(() => setDraft(shown), [shown]);
  return (
    // biome-ignore lint/a11y/noLabelWithoutControl: wraps the Input component
    <label className="border-control-border flex items-center gap-3 rounded-md border px-3 py-1.5">
      <span className="label-mono">{label}</span>
      <Input
        value={draft}
        disabled={disabled}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => {
          if (draft === shown) return;
          const parsed = draft.trim() === '' ? null : parseTc(draft);
          if (draft.trim() !== '' && parsed === null) return setDraft(shown);
          onCommit(parsed);
        }}
        className="data-mono h-8 w-24 border-0 bg-transparent px-0"
        inputMode="decimal"
      />
    </label>
  );
}

function TakeRow({
  take,
  flat,
  playing,
  position,
  onPlay,
  canEdit,
  busy,
  locale,
  copy,
  onChoose,
  onRetake,
  onDirectorNote,
  retaking,
  setRetaking,
  nextNumber,
}: {
  take: StudioTake;
  flat: FlatCue;
  playing: boolean;
  position: number;
  onPlay: () => void;
  canEdit: boolean;
  busy: boolean;
  locale: Locale;
  copy: StudioCopy;
  onChoose: () => void;
  onRetake: (text: string) => Promise<boolean>;
  onDirectorNote: (note: string) => void;
  retaking: boolean;
  setRetaking: (open: boolean) => void;
  nextNumber: number;
}) {
  const t = copy.studio.direction;
  const [text, setText] = useState('');
  const [noteDraft, setNoteDraft] = useState(take.director_note ?? '');
  useEffect(() => setNoteDraft(take.director_note ?? ''), [take.director_note]);
  const n = take.number ?? 0;
  return (
    <li
      className={cn(
        'rounded-lg border p-4',
        take.active ? 'border-accent bg-accent-soft' : 'border-border bg-surface',
      )}
    >
      <div className="grid items-center gap-4 md:grid-cols-[minmax(9.375rem,12.5rem)_minmax(0,1fr)_minmax(9.375rem,13.75rem)_auto]">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onPlay}
            disabled={!take.asset_id}
            aria-label={fmt(playing ? copy.studio.takes.pauseTake : copy.studio.takes.playTake, {
              n,
            })}
            className="border-control-border hover:bg-surface-2 flex size-9 shrink-0 items-center justify-center rounded-full border outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {playing ? (
              <Pause className="size-4" aria-hidden="true" />
            ) : (
              <Play className="size-4" aria-hidden="true" />
            )}
          </button>
          <div>
            <p className="text-[0.9375rem]">
              {fmt(t.takeVoice, { n, d: formatClip(take.duration_s, locale) })}
            </p>
            <p className={cn('label-mono mt-0.5', take.direction_given && 'text-info')}>
              {take.direction_given
                ? fmt(copy.studio.takes.asked, { text: take.direction_given })
                : copy.studio.takes.noRequest}
            </p>
          </div>
        </div>
        <div className="min-w-0">
          <Waveform
            assetId={take.asset_id}
            progress={playing && take.duration_s > 0 ? position / (take.duration_s + 6) : undefined}
          />
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <TakeMeasures take={take} locale={locale} copy={copy} />
            <TakeBadges take={take} block={flat.block} locale={locale} copy={copy} />
          </div>
        </div>
        <div>
          <p className="label-mono">{t.directorNote}</p>
          {canEdit ? (
            <Input
              value={noteDraft}
              onChange={(e) => setNoteDraft(e.target.value)}
              onBlur={() => noteDraft !== (take.director_note ?? '') && onDirectorNote(noteDraft)}
              aria-label={fmt(t.noteFor, { n })}
              className="mt-1 h-8 border-0 bg-transparent px-0 italic"
            />
          ) : (
            <p className="mt-1 text-sm italic">{take.director_note ?? '—'}</p>
          )}
        </div>
        <div className="flex flex-col items-end gap-2">
          {take.active ? (
            <span className="label-mono border-ok text-ok flex items-center gap-1 rounded-full border px-3 py-1.5">
              <CircleCheck className="size-3.5" aria-hidden="true" />
              {copy.studio.takes.chosen}
            </span>
          ) : canEdit ? (
            <Button variant="outline" disabled={busy} onClick={onChoose}>
              <CircleCheck aria-hidden="true" />
              {copy.studio.takes.choose}
            </Button>
          ) : null}
          {canEdit && !retaking ? (
            <button
              type="button"
              onClick={() => setRetaking(true)}
              className="text-fg-muted hover:text-fg flex items-center gap-1 text-[0.8125rem]"
            >
              <RotateCcw className="size-3.5" aria-hidden="true" />
              {t.askAnother}
            </button>
          ) : null}
        </div>
      </div>
      {retaking ? (
        <div className="border-border mt-3 flex flex-wrap items-start gap-3 border-t pt-3">
          {/* biome-ignore lint/a11y/noLabelWithoutControl: wraps the Textarea component */}
          <label className="border-accent min-w-60 flex-1 rounded-md border px-3 py-2">
            <span className="label-mono text-info block">
              {fmt(t.retakeFor, { n: nextNumber })}
            </span>
            <Textarea
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={2}
              className="mt-1 border-0 bg-transparent px-0"
              autoFocus
            />
          </label>
          <Button variant="ghost" onClick={() => setRetaking(false)}>
            {copy.common.cancel}
          </Button>
          <Button
            disabled={busy || text.trim() === ''}
            onClick={async () => {
              if (await onRetake(text.trim())) {
                setText('');
                setRetaking(false);
              }
            }}
          >
            <RotateCcw aria-hidden="true" />
            {t.askAnotherTake}
          </Button>
        </div>
      ) : null}
    </li>
  );
}

export default function StudioDirection({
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
  const { api, view, busy, notice, run, refresh } = useStudioView(slug, initial, copy);
  const { flat, select: selectCue } = useSelectedCue(view);
  // A cue saved against an old revision (ADR-038 §3): the banner offers the way out.
  const [stale, setStale] = useState<{
    info: StaleInfo;
    body: CuePatch;
    /** The cue as the screen read it when the save was tried (the screen may move to another one). */
    base: StudioCue;
    since: number;
    retry: (body: CuePatch, expected: string | null) => Promise<boolean>;
  } | null>(null);
  const { client, live } = useLive(slug);
  /** The narrator picker replaces the free-text speaker once the API serves narrators. */
  const picker = Boolean(copy.narrator) && view.narrators !== undefined;
  /** Saves a cue patch with the revision this screen read; on a lost race it keeps the patch. */
  const viewRef = useRef(view);
  viewRef.current = view;
  const patchCue = (cue: StudioCue, body: CuePatch, okText?: string) => {
    // the revision at the moment of saving: a second commit right after the first must not use
    // the one the screen had before the first one landed
    const revision = () =>
      viewRef.current.blocks.flatMap((b) => b.cues).find((c) => c.code === cue.code)?.updated_at;
    const attempt = async (
      sent: CuePatch,
      expected: string | null | undefined,
    ): Promise<boolean> => {
      const ok = await run(
        () => api.patchCue(slug, cue.code, guarded(sent, expected)),
        okText,
        (info) =>
          setStale({
            info,
            body: sent,
            base: cue,
            since: Date.now(),
            retry: (next, rev) => attempt(next, rev),
          }),
      );
      if (ok) setStale(null);
      return ok;
    };
    return attempt(body, revision());
  };
  const cueLabels: Record<string, string> = {
    tc_in_s: d.tcIn,
    tc_out_s: d.tcOut,
    speaker: d.speaker,
    direction: d.indication,
  };
  const [gap, setGap] = useState<number | null>(null);
  const select = (code: string) => {
    setGap(null);
    selectCue(code);
  };
  const player = useTakePlayer();
  const [retaking, setRetaking] = useState<string | null>(null);
  const [direction, setDirection] = useState('');
  const [directionTyped, setDirectionTyped] = useState(false);
  const [history, setHistory] = useState<HistoryEntry[] | null>(null);
  const cue = flat?.cue ?? null;
  // A direction typed and not saved, or a save that lost the race: this person is in the cue, and
  // the pill's «Actualizar» does not reload under them.
  const typing =
    canEdit &&
    cue !== null &&
    ((directionTyped && direction !== (cue.direction ?? '')) || stale !== null);
  useEditingPresence(slug, typing && cue ? { kind: 'cue', id: cue.code } : null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: the cue's code resets what was typed
  useEffect(() => {
    setDirection(cue?.direction ?? '');
    setDirectionTyped(false);
  }, [cue?.direction, cue?.code]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: the log is read again after every change of the view
  useEffect(() => {
    let live = true;
    api
      .history(slug, 12)
      .then((rows) => live && setHistory(rows))
      .catch(() => live && setHistory([]));
    return () => {
      live = false;
    };
  }, [api, slug, view]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (ignoreKey(event) || !cue) return;
      if (/^[1-9]$/.test(event.key)) {
        const take = cue.takes.find((x) => x.number === Number(event.key));
        if (take) player.play(take);
      } else if (event.key === ' ') {
        event.preventDefault();
        if (player.playingId) player.stop();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [cue, player]);

  if (!flat || !cue) return <p className="text-fg-muted p-8">{t.empty}</p>;

  const { block } = flat;
  const takes = takesNewestFirst(cue);
  const playing = takes.find((x) => x.id === player.playingId) ?? null;
  const cueAtGap =
    gap === null
      ? null
      : (block.cues.find((c) => gap >= c.text_start && gap <= c.text_end) ?? null);
  const canCut =
    cueAtGap !== null && gap !== null && gap > cueAtGap.text_start && gap < cueAtGap.text_end;
  const next = block.cues.find((c) => c.order === cue.order + 1) ?? null;
  const summary = view.summary;
  const emptyCodes = view.blocks
    .flatMap((b) => b.cues)
    .filter((c) => c.state === 'empty')
    .map((c) => c.code);
  const retakeCodes = view.blocks
    .flatMap((b) => b.cues)
    .filter((c) => c.state === 'retake')
    .map((c) => c.code);

  const applyMark = (kind: MarkKind) => {
    if (!cueAtGap || gap === null) return;
    const marks: CueMark[] = toggleMark(cueAtGap.marks, gap, kind);
    void patchCue(cueAtGap, { marks });
  };

  return (
    <div className="flex flex-col">
      <div className="border-border flex items-center justify-between gap-3 border-b px-4 py-3 xl:hidden sm:px-6">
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
      <div className="grid flex-1 xl:grid-cols-[15rem_minmax(0,1fr)_20rem]">
        <StudioSidebar
          locale={locale}
          view={view}
          current={cue.code}
          onSelect={select}
          copy={copy}
          className="border-border hidden border-r py-4 xl:flex"
        />
        <section className="min-w-0 space-y-4 p-6">
          <VisionCard
            view={view}
            canEdit={canEdit}
            busy={busy}
            locale={locale}
            copy={copy}
            onSave={(body) => run(() => api.putVision(slug, body), copy.common.saved)}
          />

          <section className="border-border bg-surface space-y-4 rounded-lg border p-5">
            <header className="flex flex-wrap items-center gap-3">
              <h2 className="text-xl">{fmt(t.take.label, { code: cue.code })}</h2>
              <StateLine cue={cue} copy={copy} />
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <TcField
                  label={d.tcIn}
                  value={cue.tc_in_s}
                  locale={locale}
                  disabled={!canEdit || busy}
                  onCommit={(v) => void patchCue(cue, { tc_in_s: v })}
                />
                <TcField
                  label={d.tcOut}
                  value={cue.tc_out_s}
                  locale={locale}
                  disabled={!canEdit || busy}
                  onCommit={(v) => void patchCue(cue, { tc_out_s: v })}
                />
                {!picker ? (
                  // biome-ignore lint/a11y/noLabelWithoutControl: wraps the Input component
                  <label className="border-control-border flex items-center gap-2 rounded-md border px-3 py-1.5">
                    <User className="text-fg-muted size-4" aria-hidden="true" />
                    <Input
                      defaultValue={cue.speaker ?? ''}
                      key={`${cue.id}-${cue.speaker ?? ''}`}
                      disabled={!canEdit || busy}
                      placeholder={d.speaker}
                      aria-label={d.speaker}
                      onBlur={(e) => {
                        const v = e.target.value.trim() || null;
                        if (v !== (cue.speaker ?? null)) void patchCue(cue, { speaker: v });
                      }}
                      className="h-8 w-40 border-0 bg-transparent px-0"
                    />
                  </label>
                ) : null}
              </div>
            </header>
            {picker && copy.narrator ? (
              <div className="max-w-md">
                <NarratorPicker
                  take
                  current={cue.narrator ?? null}
                  inherited={block.voice_narrator ?? null}
                  inheritedFrom={block.narrator_source === 'project' ? 'project' : 'block'}
                  options={view.narrators}
                  copy={copy.narrator}
                  disabled={!canEdit || busy}
                  freeText={cue.speaker}
                  onPick={(narratorId) =>
                    patchCue(
                      cue,
                      narratorId
                        ? { narrator_id: narratorId }
                        : { narrator_id: null, speaker: null },
                    )
                  }
                />
              </div>
            ) : null}
            {cue.tc_estimated ? <p className="label-mono">{t.take.estimatedLong}</p> : null}

            <div>
              <p className="label-mono mb-2">
                {plural(locale, d.pautadoTitle, block.cues.length, { code: block.code })}
                {canEdit ? ` · ${d.pautadoHint}` : ''}
              </p>
              <div className={cn('grid gap-4', block.cues.length > 1 && 'md:grid-cols-2')}>
                {block.cues.map((c) => (
                  <div
                    key={c.id}
                    className={cn(
                      'rounded-md',
                      c.id === cue.id && block.cues.length > 1 && 'border-accent border-l-2 pl-3',
                    )}
                  >
                    <p className="label-mono mb-1">
                      {c.id === cue.id ? fmt(d.thisTake, { code: c.code }) : c.code}
                    </p>
                    <CueText
                      cue={c}
                      gap={gap}
                      onGap={setGap}
                      canEdit={canEdit}
                      copy={copy}
                      muted={c.id !== cue.id}
                    />
                  </div>
                ))}
              </div>
              {canEdit && gap !== null ? (
                <div
                  className="border-border bg-surface-2 mt-3 flex flex-wrap items-center gap-2 rounded-md border p-2"
                  role="toolbar"
                  aria-label={d.gapTools}
                >
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy || !canCut}
                    onClick={() => void run(() => api.split(slug, block.code, gap))}
                  >
                    <Scissors aria-hidden="true" />
                    {d.cutHere}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => applyMark('pause')}
                  >
                    {`/ ${t.marks.pause}`}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => applyMark('long_pause')}
                  >
                    {`// ${t.marks.long_pause}`}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    onClick={() => applyMark('breath')}
                  >
                    {`’ ${t.marks.breath}`}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setGap(null)}>
                    {copy.common.close}
                  </Button>
                </div>
              ) : null}
              {canEdit && next ? (
                <Button
                  className="mt-3"
                  size="sm"
                  variant="ghost"
                  disabled={busy}
                  onClick={() => void run(() => api.mergeNext(slug, cue.code))}
                >
                  {fmt(d.mergeNext, { code: next.code })}
                </Button>
              ) : null}
            </div>

            <div className="border-border rounded-md border p-4">
              <p className="label-mono text-info mb-2 flex items-center gap-2">
                <MessageSquareQuote className="size-4" aria-hidden="true" />
                {d.indication}
              </p>
              {canEdit ? (
                <div className="space-y-2">
                  <Textarea
                    value={direction}
                    onChange={(e) => {
                      setDirection(e.target.value);
                      setDirectionTyped(true);
                    }}
                    rows={2}
                    aria-label={d.indication}
                  />
                  {direction !== (cue.direction ?? '') ? (
                    <Button
                      size="sm"
                      disabled={busy}
                      onClick={() =>
                        void patchCue(
                          cue,
                          { direction: direction.trim() || null },
                          copy.common.saved,
                        )
                      }
                    >
                      {copy.common.save}
                    </Button>
                  ) : null}
                </div>
              ) : (
                <p className="text-[0.9375rem]">{cue.direction ?? '—'}</p>
              )}
            </div>
          </section>

          <p className="label-mono">{fmt(d.takesTitle, { code: cue.code, n: takes.length })}</p>
          {stale ? (
            <StaleBanner
              key={stale.since}
              copy={copy.live.stale}
              who={
                live.peers.find((p) => p.user === client?.lastChangedBy(['cues', 'voice'])) ?? null
              }
              since={stale.since}
              rows={threeWayDiff(
                stale.base as unknown as Record<string, unknown>,
                stale.body as Record<string, unknown>,
                stale.info.current,
                // an estimated timecode is not stored: the row says null where the screen showed
                // a value, so only the ones you changed are compared
                Object.fromEntries(
                  Object.entries(cueLabels).filter(
                    ([k]) => k in stale.body || !(k.startsWith('tc_') && stale.base.tc_estimated),
                  ),
                ),
              )}
              unsaved={Object.keys(stale.body)
                .filter((k) => k in cueLabels)
                .map((k) => cueLabels[k] as string)}
              avatarLabel=""
              busy={busy}
              onApply={(choices) => {
                // their cue as it is now, plus your side where you chose «Lo mío»
                const kept = patchKeeping(
                  stale.body,
                  choices,
                  stale.base as unknown as Record<string, unknown>,
                );
                if (Object.keys(kept).length === 0) {
                  setStale(null);
                  void refresh();
                } else void stale.retry(kept, stale.info.updatedAt);
              }}
              onOverwrite={() => void stale.retry(stale.body, stale.info.updatedAt)}
              onDiscard={() => {
                setStale(null);
                void refresh();
              }}
            />
          ) : null}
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
            <div className="border-border text-fg-muted rounded-lg border border-dashed p-8 text-center text-sm">
              {t.takes.none}
            </div>
          ) : (
            <ul className="space-y-3">
              {takes.map((take) => (
                <TakeRow
                  key={take.id}
                  take={take}
                  flat={flat}
                  playing={player.playingId === take.id}
                  position={player.position}
                  onPlay={() => player.toggle(take)}
                  canEdit={canEdit}
                  busy={busy}
                  locale={locale}
                  copy={copy}
                  onChoose={() =>
                    void run(() => api.choose(slug, cue.code, take.id), t.takes.chosenDone)
                  }
                  onRetake={(text) =>
                    run(() => api.requestRetake(slug, cue.code, take.id, text), d.retakeDone)
                  }
                  onDirectorNote={(note) =>
                    void run(() => api.patchTake(slug, take.id, { director_note: note || null }))
                  }
                  retaking={retaking === take.id}
                  setRetaking={(open) => setRetaking(open ? take.id : null)}
                  nextNumber={nextTakeNumber(cue)}
                />
              ))}
            </ul>
          )}
        </section>

        <aside className="border-border space-y-6 border-t p-5 xl:border-t-0 xl:border-l">
          <section>
            <p className="label-mono mb-3">{d.listenTitle}</p>
            <Stage
              shot={shotAt(timedShots(view), cue?.tc_in_s ?? 0)}
              time={cue?.tc_in_s ?? 0}
              copy={copy}
              locale={locale}
            />
            <div className="mt-3 flex items-center gap-3">
              <span
                className="border-control-border flex size-9 items-center justify-center rounded-full border"
                aria-hidden="true"
              >
                {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
              </span>
              <p className="text-sm" aria-live="polite">
                {playing
                  ? fmt(t.takes.listening, { n: playing.number ?? 0 })
                  : t.takes.pickToListen}
              </p>
            </div>
          </section>
          <section>
            <p className="label-mono mb-3">{d.statusTitle}</p>
            <ul className="space-y-2 text-sm">
              <li className="flex items-center gap-2">
                <CircleCheck className="text-ok size-4" aria-hidden="true" />
                {plural(locale, d.statusChosen, summary.chosen)}
              </li>
              <li className="flex items-center gap-2">
                <RotateCcw className="text-warn size-4" aria-hidden="true" />
                {fmt(d.statusRetake, { n: summary.retake, codes: retakeCodes.join(', ') })}
              </li>
              <li className="flex items-center gap-2">
                <span
                  className="border-fg-muted size-4 shrink-0 rounded-full border"
                  aria-hidden="true"
                />
                {fmt(d.statusEmpty, { n: summary.empty, codes: emptyCodes.slice(0, 6).join(', ') })}
              </li>
            </ul>
          </section>
          <section>
            <p className="label-mono mb-3 flex items-center gap-2">
              <History className="size-3.5" aria-hidden="true" />
              {d.historyTitle}
            </p>
            {history === null ? (
              <p className="text-fg-muted text-sm">{copy.common.loading}</p>
            ) : history.length === 0 ? (
              <p className="text-fg-muted text-sm">{d.historyEmpty}</p>
            ) : (
              <ul className="space-y-3">
                {history.map((h, i) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: log rows have no id
                  <li key={i} className="grid grid-cols-[3rem_1fr] gap-3 text-[0.8125rem]">
                    <span className="data-mono text-fg-muted">{formatDateTime(locale, h.at)}</span>
                    <span>
                      {h.actor_email ?? h.actor ?? ''} ·{' '}
                      {d.actions[h.action as keyof typeof d.actions] ?? h.action} ·{' '}
                      {h.target.split('/').slice(1).join('/') || h.target}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
