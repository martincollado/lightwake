// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · Side panels of the audio timeline: a cue, a voice block (takes), a music segment, the
// sounds to record and the reference-mix report. Pure presentation plus the three edit forms.
import {
  Check,
  ChevronDown,
  ChevronUp,
  CircleCheck,
  CircleDashed,
  Clapperboard,
  Info,
  ListPlus,
  Mic,
  MicOff,
  Music,
  Play,
  Plus,
  Scissors,
  Square,
  Trash2,
  TriangleAlert,
  X,
} from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type {
  AudioCue,
  AudioSegment,
  AudioTimeline,
  AudioVoice,
  CuePatch,
  NarratorBrief,
  SegmentBody,
  SegmentPatch,
} from '../../lib/audio.ts';
import type { Auditioned } from '../../lib/audioPlayback.ts';
import {
  filterRecord,
  groupByShot,
  groupBySource,
  type RecordSource,
  summarize,
} from '../../lib/audioRecord.ts';
import {
  type CueDraft,
  cueDraft,
  cuePatch,
  type SegmentDraft,
  segmentDraft,
  segmentPatch,
  within,
} from '../../lib/autosaveAudio.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { formatDateTime, formatDuration, formatNumber } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { type LeaveRef, useLeaveGuard } from '../../lib/leaveGuard.ts';
import { mixWarnings } from '../../lib/mixWarnings.ts';
import { formatClip } from '../../lib/studio-api.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import AutosaveBar from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';
import NarratorPicker from './NarratorPicker.tsx';

export type AudioCopy = Pick<Messages, 'audio' | 'common' | 'errors' | 'spend'> & {
  access?: Pick<Messages['access'], 'blocked'>;
  /** The block's narrator picker (E110f); without it the panel shows no picker. */
  narrator?: Messages['narrator'];
  /** The animatic monitor's strings (E110i); without them the page shows no monitor. */
  stage?: Messages['studio']['stage'];
};

/** What the panels need from the player: listen to one item and know if it is playing. */
export interface Listen {
  can: (what: Auditioned) => boolean;
  playing: (what: Auditioned) => boolean;
  toggle: (what: Auditioned) => void;
}

export interface PanelProps {
  copy: AudioCopy;
  locale: Locale;
  canEdit: boolean;
  busy: boolean;
  onClose: () => void;
  listen?: Listen;
}

/** Play or stop one item; disabled, with the reason as its title, when it has no file. */
export function ListenButton({
  what,
  listen,
  copy,
  label,
  stopLabel,
  size = 'sm',
}: {
  what: Auditioned;
  listen: Listen;
  copy: AudioCopy;
  label?: string;
  stopLabel?: string;
  size?: 'sm' | 'icon';
}) {
  const t = copy.audio.play.listen;
  const can = listen.can(what);
  const playing = listen.playing(what);
  const text = playing ? (stopLabel ?? t.stop) : (label ?? t.play);
  return (
    <Button
      type="button"
      variant="outline"
      size={size}
      aria-pressed={playing}
      aria-label={size === 'icon' ? text : undefined}
      title={can ? text : t.noFileHint}
      disabled={!can}
      onClick={() => listen.toggle(what)}
    >
      {playing ? <Square aria-hidden="true" /> : <Play aria-hidden="true" />}
      {size === 'icon' ? null : can ? text : t.noFile}
    </Button>
  );
}

const num = (locale: Locale, value: number, digits = 1) => formatNumber(locale, value, digits);
const signed = (locale: Locale, value: number) => `${value > 0 ? '+' : ''}${num(locale, value)}`;

function PanelShell({
  title,
  code,
  onClose,
  closeLabel,
  actions,
  children,
}: {
  title: string;
  code?: string;
  onClose: () => void;
  closeLabel: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  // Focus moves into the panel when it opens; Escape and returning focus are the island's job.
  const ref = useRef<HTMLElement | null>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <section
      ref={ref}
      tabIndex={-1}
      aria-label={title}
      className="max-w-3xl rounded-lg border border-accent bg-surface p-4 outline-none"
    >
      <header className="mb-3 flex items-start justify-between gap-2">
        <div>
          <p className="label-mono">{title}</p>
          {code ? <p className="data-mono text-lg">{code}</p> : null}
        </div>
        <div className="flex items-center gap-1">
          {actions}
          <Button variant="ghost" size="icon" aria-label={closeLabel} onClick={onClose}>
            <X aria-hidden="true" />
          </Button>
        </div>
      </header>
      {children}
    </section>
  );
}

function Field({
  id,
  label,
  value,
  onChange,
  disabled,
  step = '0.1',
  min,
  onBlur,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  step?: string;
  min?: string;
  onBlur?: () => void;
}) {
  return (
    <div>
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type="number"
        inputMode="decimal"
        step={step}
        min={min}
        className="data-mono h-9"
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        onBlur={onBlur}
      />
    </div>
  );
}

// ── Cue ─────────────────────────────────────────────────────────────────────

export function CuePanel({
  cue,
  onSave,
  reload,
  leaving,
  ...p
}: PanelProps & {
  cue: AudioCue;
  /** Saves and repaints the timeline; answers with the cue as it is now. */
  onSave: (patch: CuePatch) => Promise<AudioCue>;
  reload: () => Promise<AudioCue>;
  leaving: LeaveRef;
}) {
  const t = p.copy.audio;
  const auto = useAutosave<CueDraft, AudioCue, CuePatch>({
    row: cue,
    draftOf: cueDraft,
    patchOf: (field, draft, row) => {
      const made = cuePatch(field, draft, row);
      if (made.ok) return made;
      return {
        ok: false,
        message: made.problem === 'fades' ? t.cue.fadesTooLong : t.invalidNumbers,
      };
    },
    revisionOf: () => undefined,
    save: onSave,
    reload,
    describe: describeSave(p.copy.errors, t.failed),
  });
  const { controller, draft } = auto;
  const guard = useLeaveGuard(controller, leaving);
  useEffect(() => controller.adopt(cue), [controller, cue]);
  const flush = () => void controller.flush();
  const problem = Object.values(auto.invalid)[0];

  const targetN = within(draft.target);
  const capN = within(draft.cap);
  const preview =
    cue.measured_lufs !== null && targetN !== null && capN !== null
      ? {
          gain: Math.min(targetN - cue.measured_lufs, capN),
          capped: targetN - cue.measured_lufs > capN,
        }
      : null;

  return (
    <PanelShell
      title={t.cue.title}
      code={`${cue.code} · ${cue.name}`}
      onClose={p.onClose}
      closeLabel={p.copy.common.close}
      actions={
        p.listen ? (
          <ListenButton what={{ kind: 'cue', id: cue.id }} listen={p.listen} copy={p.copy} />
        ) : null
      }
    >
      <dl className="data-mono mb-3 grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-fg-muted">
        <dt>{t.cue.kind}</dt>
        <dd className="text-fg">{t.cueKinds[cue.kind]}</dd>
        <dt>{t.cue.lane}</dt>
        <dd className="text-fg">{t.lanes[cue.lane]}</dd>
        <dt>{t.cue.range}</dt>
        <dd className="text-fg">
          {formatDuration(cue.start_s)}–{formatDuration(cue.end_s)}
        </dd>
        {cue.anchor_shot ? (
          <>
            <dt>{t.cue.shot}</dt>
            <dd className="text-fg">{cue.anchor_shot}</dd>
          </>
        ) : null}
      </dl>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          flush();
        }}
        className="grid grid-cols-2 gap-3"
      >
        <Field
          id="cue-target"
          label={t.cue.target}
          value={draft.target}
          onChange={(value) => controller.set('target', value, 'blur')}
          onBlur={flush}
          disabled={!p.canEdit}
        />
        <Field
          id="cue-cap"
          label={t.cue.cap}
          value={draft.cap}
          onChange={(value) => controller.set('cap', value, 'blur')}
          onBlur={flush}
          disabled={!p.canEdit}
          min="0"
        />
        <Field
          id="cue-fade-in"
          label={t.cue.fadeIn}
          value={draft.fades.in}
          onChange={(value) => controller.set('fades', { ...draft.fades, in: value }, 'blur')}
          onBlur={flush}
          disabled={!p.canEdit}
          min="0"
        />
        <Field
          id="cue-fade-out"
          label={t.cue.fadeOut}
          value={draft.fades.out}
          onChange={(value) => controller.set('fades', { ...draft.fades, out: value }, 'blur')}
          onBlur={flush}
          disabled={!p.canEdit}
          min="0"
        />
        <p className="col-span-2 flex items-start gap-2 text-sm" role="status">
          {!cue.has_asset ? (
            <>
              <CircleDashed className="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden="true" />
              <span className="text-fg-muted">{t.cue.noAudio}</span>
            </>
          ) : preview === null ? (
            <>
              <CircleDashed className="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden="true" />
              <span className="text-fg-muted">{t.cue.notMeasured}</span>
            </>
          ) : (
            <>
              {preview.capped ? (
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden="true" />
              ) : (
                <Check className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden="true" />
              )}
              <span>
                {fmt(t.cue.gain, {
                  gain: signed(p.locale, preview.gain),
                  measured: num(p.locale, cue.measured_lufs ?? 0),
                })}
                {preview.capped ? <span className="block text-warn">{t.cue.capped}</span> : null}
              </span>
            </>
          )}
        </p>
        <label className="col-span-2 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 accent-[var(--accent)]"
            checked={draft.record}
            disabled={!p.canEdit}
            onChange={(event) => controller.set('record', event.target.checked, true)}
          />
          {t.cue.record}
        </label>
        <div className="col-span-2">
          <Label htmlFor="cue-note">{t.cue.note}</Label>
          <Textarea
            id="cue-note"
            className="min-h-16"
            value={draft.note}
            disabled={!p.canEdit}
            onChange={(event) => controller.set('note', event.target.value)}
            onBlur={flush}
          />
        </div>
        {problem ? (
          <p className="col-span-2 flex items-center gap-2 text-sm text-destructive" role="alert">
            <TriangleAlert className="size-4" aria-hidden="true" />
            {problem}
          </p>
        ) : null}
        {p.canEdit ? (
          <AutosaveBar
            className="col-span-2"
            auto={auto}
            copy={p.copy.common.autosave}
            onDiscard={
              guard.unsaved
                ? () => {
                    guard.discard();
                    p.onClose();
                  }
                : undefined
            }
          />
        ) : null}
      </form>
    </PanelShell>
  );
}

// ── Voice block ─────────────────────────────────────────────────────────────

export function VoicePanel({
  block,
  mixDuckDb,
  onActivate,
  narrators,
  defaultNarrator,
  onNarrator,
  ...p
}: PanelProps & {
  block: AudioVoice;
  mixDuckDb: number;
  onActivate: (takeId: string) => Promise<boolean>;
  /** The live narrators of the workspace (absent on an older API: no picker then). */
  narrators?: NarratorBrief[];
  /** The project's narrator: what a block without its own inherits. */
  defaultNarrator?: NarratorBrief | null;
  onNarrator?: (narratorId: string | null) => Promise<boolean>;
}) {
  const t = p.copy.audio;
  const duck = block.duck_db ?? mixDuckDb;
  return (
    <PanelShell
      title={t.voice.title}
      code={block.code}
      onClose={p.onClose}
      closeLabel={p.copy.common.close}
      actions={
        p.listen ? (
          <ListenButton what={{ kind: 'voice', id: block.id }} listen={p.listen} copy={p.copy} />
        ) : null
      }
    >
      {block.text ? (
        <blockquote className="mb-3 border-l-2 border-border pl-3 font-display text-sm">
          {block.text}
        </blockquote>
      ) : null}
      {p.copy.narrator && onNarrator && narrators !== undefined ? (
        <div className="mb-3">
          <NarratorPicker
            current={block.narrator ?? null}
            inherited={defaultNarrator}
            inheritedFrom="project"
            options={narrators}
            onPick={onNarrator}
            copy={p.copy.narrator}
            disabled={!p.canEdit || p.busy}
          />
          <p className="text-fg-muted mt-1.5 text-xs leading-snug">{p.copy.narrator.help}</p>
        </div>
      ) : null}
      {p.copy.narrator && block.author ? (
        <p className="text-fg-muted mb-3 text-xs">
          {fmt(p.copy.narrator.writtenBy, { name: block.author })}
        </p>
      ) : null}
      <dl className="data-mono mb-3 grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-fg-muted">
        <dt>{t.voice.shots}</dt>
        <dd className="text-fg">{block.shots.join(', ') || p.copy.common.noValue}</dd>
        <dt>{t.voice.hole}</dt>
        <dd className="text-fg">
          {block.hole
            ? `${formatDuration(block.hole.start_s)}–${formatDuration(block.hole.end_s)}`
            : t.voice.noHole}
        </dd>
        <dt>{t.voice.placed}</dt>
        <dd className="text-fg">
          {block.placed
            ? `${num(p.locale, block.placed.start_s)}–${num(p.locale, block.placed.end_s)} s`
            : t.voice.notPlaced}
        </dd>
        {block.lead_s ? (
          <>
            <dt>{t.voice.lead}</dt>
            <dd className="text-fg">
              {fmt(t.voice.leadValue, { s: num(p.locale, block.lead_s) })}
            </dd>
          </>
        ) : null}
        <dt>{t.voice.duck}</dt>
        <dd className="text-fg">
          {num(p.locale, duck)} dB{block.duck_db === null ? ` (${t.voice.duckProject})` : ''}
        </dd>
        {block.alternative_of ? (
          <>
            <dt>{t.voice.alternative}</dt>
            <dd className="text-fg">{block.alternative_of}</dd>
          </>
        ) : null}
      </dl>
      <fieldset className="grid gap-2" disabled={!p.canEdit || p.busy}>
        <legend className="label-mono mb-1">{t.voice.takes}</legend>
        {block.takes.length === 0 ? (
          <p className="flex items-center gap-2 text-sm text-fg-muted">
            <MicOff className="size-4" aria-hidden="true" />
            {t.voice.noTakes}
          </p>
        ) : (
          block.takes.map((take) => (
            <div
              key={take.id}
              className="flex items-center gap-2 rounded-md border border-control-border pr-2 has-[:checked]:border-accent has-[:checked]:bg-accent-soft"
            >
              <label className="flex flex-1 cursor-pointer items-center gap-3 px-3 py-2 text-sm">
                <input
                  type="radio"
                  name={`take-${block.id}`}
                  className="size-4 accent-[var(--accent)]"
                  checked={take.active}
                  onChange={() => {
                    if (!take.active) void onActivate(take.id);
                  }}
                />
                <span className="flex-1">
                  {take.voice}
                  <span className="data-mono ml-2 text-xs text-fg-muted">
                    {num(p.locale, take.duration_s)} s
                  </span>
                </span>
                {take.active ? (
                  <span className="label-mono inline-flex items-center gap-1 text-accent">
                    <Check className="size-3.5" aria-hidden="true" />
                    {t.voice.active}
                  </span>
                ) : null}
              </label>
              {p.listen ? (
                <ListenButton
                  what={{ kind: 'take', blockId: block.id, takeId: take.id }}
                  listen={p.listen}
                  copy={p.copy}
                  size="icon"
                  label={`${t.play.listen.take}: ${take.voice}`}
                  stopLabel={`${t.play.listen.stopTake}: ${take.voice}`}
                />
              ) : null}
            </div>
          ))
        )}
      </fieldset>
    </PanelShell>
  );
}

// ── Music segment ───────────────────────────────────────────────────────────

type SegmentProps = PanelProps & {
  segment: AudioSegment | null; // null = new
  pieces: AudioTimeline['pieces'];
  onSave: (patch: SegmentPatch) => Promise<AudioSegment>;
  reload: () => Promise<AudioSegment>;
  leaving: LeaveRef;
  onCreate: (body: SegmentBody) => Promise<boolean>;
  onDelete: () => Promise<boolean>;
};

export function SegmentPanel(props: SegmentProps) {
  return props.segment ? (
    <ExistingSegment {...props} segment={props.segment} />
  ) : (
    <NewSegment {...props} />
  );
}

/** The six figures and the note of a segment. */
function SegmentFields({
  draft,
  change,
  onBlur,
  p,
}: {
  draft: SegmentDraft;
  change: <K extends keyof SegmentDraft>(key: K, value: SegmentDraft[K], typed?: boolean) => void;
  onBlur?: () => void;
  p: PanelProps;
}) {
  const t = p.copy.audio;
  const cut = (key: keyof SegmentDraft['cut']) => (value: string) =>
    change('cut', { ...draft.cut, [key]: value });
  const shared = { disabled: !p.canEdit, ...(onBlur ? { onBlur } : {}) };
  return (
    <>
      <Field
        id="seg-start"
        label={t.segment.start}
        value={draft.start}
        onChange={(value) => change('start', value)}
        min="0"
        {...shared}
      />
      <Field
        id="seg-gain"
        label={t.segment.gain}
        value={draft.gain}
        onChange={(value) => change('gain', value)}
        {...shared}
      />
      <Field
        id="seg-src-start"
        label={t.segment.sourceStart}
        value={draft.cut.from}
        onChange={cut('from')}
        min="0"
        {...shared}
      />
      <Field
        id="seg-src-end"
        label={t.segment.sourceEnd}
        value={draft.cut.to}
        onChange={cut('to')}
        min="0"
        {...shared}
      />
      <Field
        id="seg-fade-in"
        label={t.segment.fadeIn}
        value={draft.cut.fadeIn}
        onChange={cut('fadeIn')}
        min="0"
        {...shared}
      />
      <Field
        id="seg-fade-out"
        label={t.segment.fadeOut}
        value={draft.cut.fadeOut}
        onChange={cut('fadeOut')}
        min="0"
        {...shared}
      />
      <div className="col-span-2">
        <Label htmlFor="seg-note">{t.segment.note}</Label>
        <Textarea
          id="seg-note"
          className="min-h-16"
          value={draft.note}
          disabled={!p.canEdit}
          onChange={(e) => change('note', e.target.value, true)}
          onBlur={onBlur}
        />
      </div>
    </>
  );
}

function Problem({ message }: { message: string | undefined }) {
  return message ? (
    <p className="col-span-2 flex items-center gap-2 text-sm text-destructive" role="alert">
      <TriangleAlert className="size-4" aria-hidden="true" />
      {message}
    </p>
  ) : null;
}

/** A segment already on the timeline saves itself; removing it is still asked for. */
function ExistingSegment({
  segment,
  onSave,
  reload,
  leaving,
  onDelete,
  onCreate: _onCreate,
  pieces: _pieces,
  ...p
}: SegmentProps & { segment: AudioSegment }) {
  const t = p.copy.audio;
  const [confirm, setConfirm] = useState(false);
  const auto = useAutosave<SegmentDraft, AudioSegment, SegmentPatch>({
    row: segment,
    draftOf: segmentDraft,
    patchOf: (field, draft, row) => {
      const made = segmentPatch(field, draft, row);
      if (made.ok) return made;
      return {
        ok: false,
        message: made.problem === 'fades' ? t.segment.fadesTooLong : t.segment.invalid,
      };
    },
    revisionOf: () => undefined,
    save: onSave,
    reload,
    describe: describeSave(p.copy.errors, t.failed),
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  useEffect(() => controller.adopt(segment), [controller, segment]);
  const flush = () => void controller.flush();

  return (
    <PanelShell
      title={t.segment.title}
      code={segment.piece}
      onClose={p.onClose}
      closeLabel={p.copy.common.close}
      actions={
        p.listen ? (
          <ListenButton
            what={{ kind: 'segment', id: segment.id }}
            listen={p.listen}
            copy={p.copy}
          />
        ) : null
      }
    >
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          flush();
        }}
        className="grid grid-cols-2 gap-3"
      >
        <SegmentFields
          p={p}
          draft={auto.draft}
          onBlur={flush}
          change={(key, value, typed) => controller.set(key, value, typed ? false : 'blur')}
        />
        <Problem message={Object.values(auto.invalid)[0]} />
        {p.canEdit ? (
          <>
            <AutosaveBar
              className="col-span-2"
              auto={auto}
              copy={p.copy.common.autosave}
              onDiscard={
                guard.unsaved
                  ? () => {
                      guard.discard();
                      p.onClose();
                    }
                  : undefined
              }
            />
            {confirm ? (
              <div className="col-span-2 flex flex-wrap items-center gap-2" role="alert">
                <span className="text-sm text-destructive">{t.segment.confirmDelete}</span>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={p.busy}
                  onClick={() => {
                    // nothing is saved on the way out of what is being removed
                    controller.discard();
                    void onDelete();
                  }}
                >
                  <Trash2 aria-hidden="true" />
                  {t.segment.delete}
                </Button>
                <Button type="button" variant="ghost" size="sm" onClick={() => setConfirm(false)}>
                  {p.copy.common.cancel}
                </Button>
              </div>
            ) : (
              <Button
                type="button"
                variant="outline"
                className="col-span-2"
                onClick={() => setConfirm(true)}
              >
                <Trash2 aria-hidden="true" />
                {t.segment.delete}
              </Button>
            )}
          </>
        ) : null}
      </form>
    </PanelShell>
  );
}

/** A new segment: nothing exists until «Create». */
function NewSegment({ pieces, onCreate, ...p }: SegmentProps) {
  const t = p.copy.audio;
  const [draft, setDraft] = useState<SegmentDraft>(() => segmentDraft(null));
  const [pieceId, setPieceId] = useState(pieces[0]?.id ?? '');
  const [problem, setProblem] = useState<string>();

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    let body: Record<string, unknown> = {};
    for (const field of ['start', 'gain', 'cut', 'note'] as const) {
      const made = segmentPatch(field, draft, {});
      if (!made.ok) {
        setProblem(made.problem === 'fades' ? t.segment.fadesTooLong : t.segment.invalid);
        return;
      }
      body = { ...body, ...made.patch };
    }
    setProblem(undefined);
    await onCreate({
      ...(body as unknown as SegmentBody),
      ...(pieceId ? { piece_id: pieceId } : {}),
    });
  }

  return (
    <PanelShell title={t.segment.newTitle} onClose={p.onClose} closeLabel={p.copy.common.close}>
      <form noValidate onSubmit={submit} className="grid grid-cols-2 gap-3">
        {pieces.length > 1 ? (
          <div className="col-span-2">
            <Label htmlFor="seg-piece">{t.segment.piece}</Label>
            <Select
              id="seg-piece"
              className="h-9"
              value={pieceId}
              onChange={(event) => setPieceId(event.target.value)}
            >
              {pieces.map((piece) => (
                <option key={piece.id} value={piece.id}>
                  {piece.name}
                </option>
              ))}
            </Select>
          </div>
        ) : null}
        <SegmentFields
          p={p}
          draft={draft}
          change={(key, value) => setDraft((current) => ({ ...current, [key]: value }))}
        />
        <Problem message={problem} />
        {p.canEdit ? (
          <Button type="submit" className="col-span-2" disabled={p.busy}>
            {p.busy ? p.copy.common.saving : t.segment.create}
          </Button>
        ) : null}
      </form>
    </PanelShell>
  );
}

// ── Sounds to record and reference mix ──────────────────────────────────────

const SOURCE_ICON = { shot: Clapperboard, cue: Mic, extra: ListPlus } as const;

function SoundChip({
  text,
  source,
  refs,
  showRefs,
  sourceLabel,
}: {
  text: string;
  source: RecordSource;
  refs: string[];
  showRefs: boolean;
  sourceLabel: string;
}) {
  const Icon = SOURCE_ICON[source];
  return (
    <li className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-border bg-surface-2 px-2.5 py-1 text-xs">
      <Icon className="size-3.5 shrink-0 text-fg-muted" aria-hidden="true" />
      <span className="sr-only">{sourceLabel}: </span>
      <span className="min-w-0">{text}</span>
      {showRefs && refs.length > 0 ? (
        <span className="data-mono shrink-0 text-fg-muted">{refs.join(' ')}</span>
      ) : null}
    </li>
  );
}

/** «Sonidos que grabar»: a one-line summary until opened, then a filterable, grouped list. */
export function ToRecordCard({ view, copy }: { view: AudioTimeline; copy: AudioCopy }) {
  const t = copy.audio.toRecord;
  const r = copy.audio.play.record;
  const [open, setOpen] = useState(false);
  const [group, setGroup] = useState<'shot' | 'kind'>('shot');
  const [query, setQuery] = useState('');
  const listId = useId();
  const summary = useMemo(() => summarize(view.to_record), [view.to_record]);
  const shown = useMemo(() => filterRecord(view.to_record, query), [view.to_record, query]);

  if (view.to_record.length === 0) return <p className="text-sm text-fg-muted">{t.empty}</p>;
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="text-sm font-medium">
          {summary.shots > 0
            ? fmt(r.summary, { sounds: summary.sounds, shots: summary.shots })
            : fmt(r.summaryNoShots, { sounds: summary.sounds })}
        </p>
        <ul className="data-mono flex flex-wrap gap-x-3 gap-y-1 text-xs text-fg-muted">
          {(['shot', 'cue', 'extra'] as const)
            .filter((k) => summary.bySource[k] > 0)
            .map((k) => {
              const Icon = SOURCE_ICON[k];
              return (
                <li key={k} className="inline-flex items-center gap-1">
                  <Icon className="size-3.5" aria-hidden="true" />
                  <span className="sr-only">{r.kinds[k]}: </span>
                  {summary.bySource[k]}
                </li>
              );
            })}
        </ul>
        <Button
          variant="outline"
          size="sm"
          className="ml-auto"
          aria-expanded={open}
          aria-controls={listId}
          onClick={() => setOpen((o) => !o)}
        >
          {open ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
          {open ? r.hide : r.show}
        </Button>
      </div>
      {open ? (
        <div id={listId} className="grid gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Input
              type="search"
              aria-label={r.filter}
              placeholder={r.filterPlaceholder}
              className="h-9 min-w-0 flex-1"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <fieldset className="flex gap-1 border-0 p-0">
              <legend className="sr-only">{r.view}</legend>
              {(['shot', 'kind'] as const).map((g) => (
                <Button
                  key={g}
                  variant={group === g ? 'default' : 'outline'}
                  size="sm"
                  aria-pressed={group === g}
                  onClick={() => setGroup(g)}
                >
                  {g === 'shot' ? r.byShot : r.byKind}
                </Button>
              ))}
            </fieldset>
          </div>
          <div className="max-h-[26rem] overflow-y-auto pr-1">
            {shown.length === 0 ? (
              <p className="text-sm text-fg-muted">{r.noMatch}</p>
            ) : group === 'shot' ? (
              <ul className="grid gap-2">
                {groupByShot(shown).map((g) => (
                  <li key={g.code ?? 'none'} className="flex items-start gap-2">
                    <span
                      className={cn(
                        'data-mono mt-0.5 shrink-0 rounded-sm border border-control-border px-1.5 py-1 text-xs',
                        g.code === null && 'text-fg-muted',
                      )}
                    >
                      <span className="sr-only">
                        {g.code ? fmt(r.shotChip, { code: g.code }) : ''}
                      </span>
                      <span aria-hidden={g.code !== null}>{g.code ?? r.noShot}</span>
                    </span>
                    <ul className="flex flex-wrap gap-1.5">
                      {g.items.map((item) => (
                        <SoundChip
                          key={`${item.source}:${item.text}`}
                          {...item}
                          showRefs={false}
                          sourceLabel={t.source[item.source]}
                        />
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="grid gap-3">
                {groupBySource(shown).map((g) => {
                  const Icon = SOURCE_ICON[g.source];
                  return (
                    <section key={g.source} aria-label={r.kinds[g.source]}>
                      <h3 className="label-mono mb-1.5 flex items-center gap-1.5 text-[0.625rem]">
                        <Icon className="size-3.5" aria-hidden="true" />
                        {r.kinds[g.source]}
                        <span className="data-mono text-fg-muted">{g.items.length}</span>
                      </h3>
                      <ul className="flex flex-wrap gap-1.5">
                        {g.items.map((item) => (
                          <SoundChip
                            key={`${item.source}:${item.text}`}
                            {...item}
                            showRefs
                            sourceLabel={t.source[item.source]}
                          />
                        ))}
                      </ul>
                    </section>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** The two side lists as tabs: a compact area instead of two long cards. */
export function SideArea({
  view,
  copy,
  locale,
  listenMix,
  mixPlaying,
  slug,
  canEdit,
  busy,
  fix,
  music,
}: {
  view: AudioTimeline;
  copy: AudioCopy;
  locale: Locale;
  listenMix: () => void;
  mixPlaying: boolean;
  slug: string;
  canEdit: boolean;
  busy: boolean;
  /** One-click fixes for the silence warnings; each answers with the fresh timeline. */
  fix: (kind: 'cover-head' | 'cover-tail' | 'trim') => Promise<boolean>;
  /** The music versions, as the first tab (E110j): no loose player beside the lists. */
  music?: React.ReactNode;
}) {
  const t = copy.audio;
  const base = useId();
  // A silent head or tail is the first thing to fix (no video starts or ends mute): with one, the
  // mix tab opens first and carries the count.
  const silent = mixWarnings(view);
  const silences = (silent.head ? 1 : 0) + (silent.tail ? 1 : 0);
  const tabs: { id: 'music' | 'record' | 'report'; label: string; count: number | null }[] = [
    ...(music ? [{ id: 'music' as const, label: t.play.side.music, count: null }] : []),
    { id: 'record', label: t.play.side.record, count: view.to_record.length },
    { id: 'report', label: t.play.side.report, count: silences > 0 ? silences : null },
  ];
  const [tab, setTab] = useState<(typeof tabs)[number]['id']>(
    silences > 0 ? 'report' : music ? 'music' : 'record',
  );
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const move = (event: React.KeyboardEvent, index: number) => {
    const delta = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (delta === 0) return;
    event.preventDefault();
    const next = tabs[(index + delta + tabs.length) % tabs.length];
    if (next) {
      setTab(next.id);
      refs.current[next.id]?.focus();
    }
  };
  return (
    <section aria-label={t.play.side.label} className="rounded-lg border border-border bg-surface">
      <div role="tablist" aria-label={t.play.side.label} className="flex border-b border-border">
        {tabs.map((x, i) => (
          <button
            key={x.id}
            ref={(node) => {
              refs.current[x.id] = node;
            }}
            type="button"
            role="tab"
            id={`${base}-${x.id}-tab`}
            aria-selected={tab === x.id}
            aria-controls={`${base}-${x.id}`}
            tabIndex={tab === x.id ? 0 : -1}
            className={cn(
              'label-mono flex-1 border-b-2 px-3 py-3 text-[0.6875rem] outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent',
              tab === x.id ? 'border-accent text-fg' : 'border-transparent text-fg-muted',
            )}
            onClick={() => setTab(x.id)}
            onKeyDown={(event) => move(event, i)}
          >
            {x.label}
            {x.count !== null ? <span className="data-mono ml-1.5">{x.count}</span> : null}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`${base}-${tab}`}
        aria-labelledby={`${base}-${tab}-tab`}
        className="p-4"
      >
        {tab === 'music' && music ? (
          music
        ) : tab === 'record' ? (
          <ToRecordCard view={view} copy={copy} />
        ) : (
          <MixReportCard
            view={view}
            copy={copy}
            locale={locale}
            listenMix={listenMix}
            mixPlaying={mixPlaying}
            slug={slug}
            canEdit={canEdit}
            busy={busy}
            fix={fix}
          />
        )}
      </div>
    </section>
  );
}

export function MixReportCard({
  view,
  copy,
  locale,
  listenMix,
  mixPlaying,
  slug,
  canEdit,
  busy,
  fix,
}: {
  view: AudioTimeline;
  copy: AudioCopy;
  locale: Locale;
  listenMix: () => void;
  mixPlaying: boolean;
  slug: string;
  canEdit: boolean;
  busy: boolean;
  fix: (kind: 'cover-head' | 'cover-tail' | 'trim') => Promise<boolean>;
}) {
  const t = copy.audio.report;
  const p = copy.audio.play.reportPlay;
  const report = view.mix_report;
  const measured = report?.measurements['mix:reference'];
  return (
    <div className="grid gap-3">
      {view.mix_file ? (
        <Button variant="outline" size="sm" className="justify-self-start" onClick={listenMix}>
          {mixPlaying ? <Square aria-hidden="true" /> : <Play aria-hidden="true" />}
          {mixPlaying ? p.stop : p.play}
        </Button>
      ) : (
        <p className="text-xs text-fg-muted">{p.none}</p>
      )}
      {/* The planned mix's silences show before any render: they come from the timeline itself. */}
      <SilenceWarnings
        view={view}
        copy={copy}
        locale={locale}
        canEdit={canEdit}
        busy={busy}
        fix={fix}
      />
      {report === null ? (
        <p className="text-sm text-fg-muted">{t.empty}</p>
      ) : (
        <div className="grid gap-3 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            <span className="label-mono rounded-full border border-control-border px-2.5 py-0.5">
              {report.dry_run ? t.dryRun : t.real}
            </span>
            {report.at ? (
              <span className="data-mono text-xs text-fg-muted">
                {formatDateTime(locale, report.at)}
              </span>
            ) : null}
          </p>
          {measured !== undefined ? (
            <p className="data-mono">
              {fmt(t.loudness, {
                measured: num(locale, measured),
                target: num(locale, view.mix.mix_lufs),
              })}
            </p>
          ) : null}
          {report.voice_vs_bed.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[18rem] border-collapse text-left">
                <caption className="sr-only">{t.voiceVsBed}</caption>
                <thead>
                  <tr className="label-mono text-[0.625rem]">
                    <th className="py-1 pr-3 font-normal">{t.block}</th>
                    <th className="py-1 pr-3 font-normal">{t.voice}</th>
                    <th className="py-1 pr-3 font-normal">{t.bed}</th>
                    <th className="py-1 font-normal">{t.diff}</th>
                  </tr>
                </thead>
                <tbody className="data-mono text-xs">
                  {report.voice_vs_bed.map((row) => (
                    <tr key={row.block} className="border-t border-border">
                      <td className="py-1 pr-3">{row.block}</td>
                      <td className="py-1 pr-3">{num(locale, row.voice_lufs)}</td>
                      <td className="py-1 pr-3">{num(locale, row.bed_lufs)}</td>
                      <td className="py-1">{signed(locale, row.voice_minus_bed_db)} dB</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <p>
            <a
              href={`/p/${encodeURIComponent(slug)}/estudio/pase`}
              className="inline-flex h-8 items-center gap-2 rounded-md border border-control-border px-3 text-[0.8125rem] outline-none hover:bg-surface-2 focus-visible:ring-2 focus-visible:ring-accent"
            >
              <Clapperboard className="size-3.5" aria-hidden="true" />
              {t.listenInPase}
            </a>
          </p>
        </div>
      )}
    </div>
  );
}

/** The mix in one strip: voice and music over the video, the silent head and tail tinted. */
function MixStrip({ view, copy }: { view: AudioTimeline; copy: AudioCopy }) {
  const t = copy.audio.report;
  const total = Math.max(view.duration_s, 1e-6);
  const pct = (v: number) => `${Math.min(100, Math.max(0, (v / total) * 100))}%`;
  const clips = view.voice.flatMap((b) => b.clips ?? []).filter((c) => c.asset_id);
  const w = mixWarnings(view);
  return (
    <div
      role="img"
      aria-label={t.stripLabel}
      className="relative grid h-9 gap-px overflow-hidden rounded-sm bg-surface-2"
    >
      <div className="relative">
        {clips.map((c) => (
          <span
            key={`${c.take_id}-${c.start_s}`}
            className="absolute top-0 h-full bg-tl-voice"
            style={{
              left: pct(c.start_s),
              width: `${Math.max(0.4, ((c.end_s - c.start_s) / total) * 100)}%`,
            }}
          />
        ))}
      </div>
      <div className="relative">
        {view.music.segments.map((g) => (
          <span
            key={g.id}
            className="absolute top-0 h-full bg-tl-music"
            style={{
              left: pct(g.start_s),
              width: `${Math.max(0.4, ((g.end_s - g.start_s) / total) * 100)}%`,
            }}
          />
        ))}
      </div>
      {w.head && w.head.seconds > 0 ? (
        <span
          aria-hidden="true"
          className="absolute inset-y-0 left-0 border-r border-dashed border-warn bg-warn/20"
          style={{ width: pct(w.head.seconds) }}
        />
      ) : null}
      {w.tail && w.tail.seconds > 0 ? (
        <span
          aria-hidden="true"
          className="absolute inset-y-0 right-0 border-l border-dashed border-warn bg-warn/20"
          style={{ width: pct(w.tail.seconds) }}
        />
      ) : null}
    </div>
  );
}

/** E110f · «El vídeo empieza con X s de silencio» / «acaba con Y s», each with its one-click fix. */
function SilenceWarnings({
  view,
  copy,
  locale,
  canEdit,
  busy,
  fix,
}: {
  view: AudioTimeline;
  copy: AudioCopy;
  locale: Locale;
  canEdit: boolean;
  busy: boolean;
  fix: (kind: 'cover-head' | 'cover-tail' | 'trim') => Promise<boolean>;
}) {
  const t = copy.audio.report;
  const w = mixWarnings(view);
  // the fix needs an active piece with a file, the same segments that can sound
  const hasMusic = view.music.segments.some((g) => g.asset_id);
  const takes = view.voice.reduce(
    (n, b) => n + (b.clips ?? []).filter((c) => c.asset_id).length,
    0,
  );
  const secs = (v: number) => num(locale, v, 1);
  const clip = (v: number) => formatClip(v, locale);
  const card = 'flex flex-wrap items-center gap-3 rounded-md border border-warn px-4 py-3';
  const btn = 'shrink-0';
  return (
    <div className="grid gap-3">
      <MixStrip view={view} copy={copy} />
      {w.head ? (
        <div className={card} role="status">
          <TriangleAlert className="size-4 shrink-0 text-warn" aria-hidden="true" />
          <div className="min-w-0 flex-1 basis-56">
            <p className="font-medium">{fmt(t.headTitle, { s: secs(w.head.seconds) })}</p>
            <p className="text-[0.8125rem] text-fg-muted">
              {w.head.first
                ? fmt(t.headBody, { first: w.head.first, at: clip(w.head.at_s ?? w.head.seconds) })
                : fmt(t.headBodyNoFirst, { at: clip(w.head.at_s ?? w.head.seconds) })}
            </p>
          </div>
          {canEdit && hasMusic ? (
            <Button
              size="sm"
              className={btn}
              disabled={busy}
              onClick={() => void fix('cover-head')}
            >
              <Music aria-hidden="true" />
              {busy ? t.working : t.coverMusic}
            </Button>
          ) : null}
        </div>
      ) : null}
      {w.tail ? (
        <div className={card} role="status">
          <TriangleAlert className="size-4 shrink-0 text-warn" aria-hidden="true" />
          <div className="min-w-0 flex-1 basis-56">
            <p className="font-medium">{fmt(t.tailTitle, { s: secs(w.tail.seconds) })}</p>
            <p className="text-[0.8125rem] text-fg-muted">
              {fmt(t.tailBody, {
                end: clip(w.tail.at_s ?? view.duration_s - w.tail.seconds),
                total: clip(view.duration_s),
              })}
            </p>
          </div>
          {canEdit ? (
            <div className="flex flex-wrap gap-2">
              {hasMusic ? (
                <Button
                  size="sm"
                  variant="outline"
                  className={btn}
                  disabled={busy}
                  onClick={() => void fix('cover-tail')}
                >
                  <Music aria-hidden="true" />
                  {t.coverMusic}
                </Button>
              ) : null}
              <Button size="sm" className={btn} disabled={busy} onClick={() => void fix('trim')}>
                <Scissors aria-hidden="true" />
                {fmt(t.trimTo, {
                  end: clip(w.tail.at_s ?? view.duration_s - w.tail.seconds),
                })}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
      {w.other.map((text) => (
        <p key={text} className="flex items-start gap-2 text-warn">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>{text}</span>
        </p>
      ))}
      {!w.head && !w.tail && takes > 0 ? (
        <div className="flex items-start gap-3 rounded-md bg-surface-2 px-4 py-3">
          <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden="true" />
          <div>
            <p className="font-medium">{fmt(t.allGood, { n: takes })}</p>
            <p className="text-[0.8125rem] text-fg-muted">{t.allGoodBody}</p>
          </div>
        </div>
      ) : null}
      {!hasMusic && (w.head || w.tail) ? (
        <p className="flex items-start gap-3 rounded-md border border-border px-4 py-3 text-[0.8125rem] text-fg-muted">
          <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden="true" />
          {t.noMusic}
        </p>
      ) : null}
    </div>
  );
}

export function NewSegmentButton({
  onClick,
  disabled,
  label,
}: {
  onClick: (event: React.MouseEvent<HTMLButtonElement>) => void;
  disabled: boolean;
  label: string;
}) {
  return (
    <Button variant="outline" size="sm" onClick={onClick} disabled={disabled}>
      <Plus aria-hidden="true" />
      {label}
    </Button>
  );
}
