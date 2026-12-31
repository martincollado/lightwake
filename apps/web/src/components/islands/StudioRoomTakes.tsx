// SPDX-License-Identifier: AGPL-3.0-or-later
// E110c · Sala de control › Tomas. The monitor (frame, subtitle of the line being heard, compact
// counter, the take text with the heard line marked, A/B against the chosen take and the
// transport), then the takes newest first with their measurements, and on the right the gear
// summary and the request for another take. «…» holds the rest of the actions, with the delete
// dialog of E110d. Takes are heard in the browser from their own file.
import {
  CircleCheck,
  Clapperboard,
  ClipboardPaste,
  CornerDownRight,
  Eraser,
  MoreHorizontal,
  Pause,
  Pin,
  Play,
  Scissors,
  StickyNote,
  Trash2,
  TriangleAlert,
} from 'lucide-react';
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import { describeSave } from '../../lib/autosaveError.ts';
import { textPatch } from '../../lib/autosaveStudio.ts';
import { formatNumber } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import {
  type FlatCue,
  flattenCues,
  formatClip,
  layoutTake,
  nextTakeNumber,
  punchOverlaps,
  type StudioTake,
  type StudioView,
  shotAt,
  takesNewestFirst,
  timedShots,
} from '../../lib/studio-api.ts';
import { latencyFor } from '../../lib/studio-prefs.ts';
import {
  type CounterState,
  deletePreview,
  formatSeconds1,
  heardLineIndex,
  lineTones,
  soundsNow,
  speechWindow,
  takeSourceKind,
} from '../../lib/studio-room.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import AutosaveBar from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { Textarea } from '../ui/input.tsx';
import { Sheet, SheetContent, SheetTitle } from '../ui/sheet.tsx';
import { RoomCounter, studioHref, Waveform } from './StudioParts.tsx';
import { BlockWarnings, Stage } from './StudioStage.tsx';
import {
  ignoreKey,
  type StudioCopy,
  useDeviceLists,
  useFileDuration,
  useMediaQuery,
  usePrefs,
  useStudioHold,
  type useStudioView,
  useTakePlayer,
} from './StudioState.ts';
import { TakeBadges } from './StudioTakeBadges.tsx';

type Room = ReturnType<typeof useStudioView>;
type Player = ReturnType<typeof useTakePlayer>;

const num1 = (locale: Locale, v: number | undefined) =>
  v === undefined || !Number.isFinite(v) ? null : formatNumber(locale, v, 1);

function SourceBadge({ take, copy }: { take: StudioTake; copy: StudioCopy }) {
  const s = copy.studio.spaces.sala;
  const ai = takeSourceKind(take) === 'ai';
  return (
    <span
      className={cn(
        'label-mono rounded border px-1.5 py-0.5 text-[0.625rem]',
        ai ? 'border-info text-info' : 'border-control-border text-fg-muted',
      )}
    >
      {ai ? s.sourceAi : s.sourceMic}
    </span>
  );
}

function sourceLine(take: StudioTake, copy: StudioCopy) {
  const s = copy.studio.spaces.sala;
  return fmt(takeSourceKind(take) === 'ai' ? s.sourceAiLine : s.sourceRecorded, {
    voice: take.voice,
  });
}

// ── The «…» menu: a dropdown from md up, a bottom sheet on a phone ─────────────

interface MenuEntry {
  key: string;
  label: string;
  icon: ReactNode;
  onSelect: () => void;
  destructive?: boolean;
}

function TakeMenu({ entries, label }: { entries: MenuEntry[]; label: string }) {
  const wide = useMediaQuery('(min-width: 768px)');
  const [open, setOpen] = useState(false);
  const trigger = (
    <button
      type="button"
      aria-label={label}
      onClick={wide ? undefined : () => setOpen(true)}
      className="border-border hover:bg-surface-2 text-fg-muted hover:text-fg flex size-9 items-center justify-center rounded-md border outline-none focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:size-11"
    >
      <MoreHorizontal className="size-4" aria-hidden="true" />
    </button>
  );
  if (entries.length === 0) return null;
  if (wide) {
    return (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {entries.map((e) => (
            <DropdownMenuItem
              key={e.key}
              onSelect={e.onSelect}
              className={cn(e.destructive && 'text-destructive')}
            >
              {e.icon}
              {e.label}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    );
  }
  return (
    <>
      {trigger}
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="bottom" className="bg-surface text-fg p-2">
          <SheetTitle className="sr-only">{label}</SheetTitle>
          {entries.map((e) => (
            <button
              key={e.key}
              type="button"
              onClick={() => {
                setOpen(false);
                e.onSelect();
              }}
              className={cn(
                'hover:bg-surface-2 flex min-h-12 items-center gap-3 rounded-md px-4 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent',
                e.destructive && 'text-destructive',
              )}
            >
              <span className="[&_svg]:size-4" aria-hidden="true">
                {e.icon}
              </span>
              {e.label}
            </button>
          ))}
        </SheetContent>
      </Sheet>
    </>
  );
}

// ── Punch-in and note panels (they open under the row) ─────────────────────────

function PunchPanel({
  take,
  cueCode,
  slug,
  player,
  copy,
  locale,
  onClose,
}: {
  take: StudioTake;
  cueCode: string;
  slug: string;
  player: Player;
  copy: StudioCopy;
  locale: Locale;
  onClose: () => void;
}) {
  const t = copy.studio.takes;
  const s = copy.studio.spaces.sala;
  const fileS = useFileDuration(take.asset_id);
  const [range, setRange] = useState<[number, number] | null>(null);
  const n = take.number ?? 0;
  const overlaps = range ? punchOverlaps(take, range[0], range[1]) : false;
  const href = range
    ? `${studioHref(slug, 'reader', cueCode)}&punch=${encodeURIComponent(take.id)}&in=${range[0]}&out=${range[1]}`
    : '#';
  return (
    <div className="border-border mt-3 space-y-3 border-t pt-3">
      <p className="label-mono text-accent">{fmt(s.punchTitle, { n })}</p>
      <Waveform
        assetId={take.asset_id}
        selection={range && fileS ? [range[0] / fileS, range[1] / fileS] : null}
        label={t.punchSelect}
        onSelect={
          fileS
            ? (a, b) => {
                const from = Math.round(a * fileS * 10) / 10;
                const to = Math.round(b * fileS * 10) / 10;
                setRange(to - from >= 0.3 ? [from, to] : null);
              }
            : undefined
        }
      />
      <p className={cn('text-[0.8125rem]', overlaps ? 'text-warn' : 'text-fg-muted')}>
        {range
          ? overlaps
            ? t.punchOverlap
            : fmt(t.punchRange, {
                n,
                k: take.children.length + 1,
                from: formatClip(range[0], locale),
                to: formatClip(range[1], locale),
              })
          : s.punchHint}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        {range ? (
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              player.play({ ...take, children: [] }, Math.max(0, range[0] - 1), range[1] + 1)
            }
          >
            <Play aria-hidden="true" />
            {t.punchListen}
          </Button>
        ) : null}
        {range && !overlaps ? (
          <a
            href={href}
            className="border-control-border hover:bg-surface-2 inline-flex h-8 items-center gap-2 rounded-md border px-3 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <Scissors className="size-3.5" aria-hidden="true" />
            {t.punchRecord}
          </a>
        ) : null}
        <Button variant="ghost" size="sm" onClick={onClose}>
          {s.punchClose}
        </Button>
      </div>
      {take.children.length > 0 ? (
        <ul className="space-y-1">
          {take.children.map((child, i) => (
            <li key={child.id} className="label-mono flex items-center gap-3">
              <CornerDownRight className="size-3" aria-hidden="true" />
              {fmt(t.punchChild, {
                n,
                k: i + 1,
                from: formatClip(child.punch_in_s ?? 0, locale),
                to: formatClip(child.punch_out_s ?? 0, locale),
              })}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** The note of a take, saved as it is written. */
function NotePanel({
  take,
  copy,
  leaving,
  onSave,
  onClose,
}: {
  take: StudioTake;
  copy: StudioCopy;
  leaving: LeaveRef;
  onSave: (note: string | null) => Promise<void>;
  onClose: () => void;
}) {
  const stored = useRef({ note: take.note ?? '' });
  useStudioHold(leaving);
  const auto = useAutosave<{ note: string }, { note: string }, { note?: string }>({
    row: stored.current,
    draftOf: (row) => ({ ...row }),
    patchOf: (_field, draft, row) => textPatch('note', draft.note, row.note),
    revisionOf: () => undefined,
    save: async ({ note = stored.current.note }) => {
      await onSave(note || null);
      stored.current = { note };
      return stored.current;
    },
    reload: async () => stored.current,
    describe: describeSave(copy.errors, copy.studio.failed),
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  return (
    <div className="border-border mt-3 space-y-2 border-t pt-3">
      <Textarea
        value={auto.draft.note}
        onChange={(e) => controller.set('note', e.target.value)}
        onBlur={() => void controller.flush()}
        aria-label={fmt(copy.studio.spaces.sala.noteTitle, { n: take.number ?? 0 })}
        rows={2}
        autoFocus
      />
      <AutosaveBar
        auto={auto}
        copy={copy.common.autosave}
        onDiscard={
          guard.unsaved
            ? () => {
                guard.discard();
                onClose();
              }
            : undefined
        }
      >
        <Button
          size="sm"
          variant="outline"
          onClick={async () => {
            if (await guard.leave()) onClose();
          }}
        >
          {copy.common.done}
        </Button>
      </AutosaveBar>
    </div>
  );
}

// ── One take of the list ────────────────────────────────────────────────────────

function TakeRow({
  take,
  flat,
  selected,
  playing,
  position,
  canEdit,
  busy,
  slug,
  player,
  copy,
  locale,
  onSelect,
  onChoose,
  onPlacement,
  onKeepHere,
  onNote,
  onDelete,
}: {
  take: StudioTake;
  flat: FlatCue;
  selected: boolean;
  playing: boolean;
  position: number;
  canEdit: boolean;
  busy: boolean;
  slug: string;
  player: Player;
  copy: StudioCopy;
  locale: Locale;
  onSelect: () => void;
  onChoose: () => void;
  onPlacement: (placement: 'rule' | 'measured') => void;
  onKeepHere: () => void;
  onNote: (note: string | null) => Promise<void>;
  onDelete: () => void;
}) {
  const t = copy.studio.takes;
  const s = copy.studio.spaces.sala;
  const [panel, setPanel] = useState<'note' | 'punch' | null>(null);
  const noteLeaving: LeaveRef = useRef(null);
  const n = take.number ?? 0;
  const recorded = take.source === 'recorded' || take.source === 'uploaded';
  const fileS = useFileDuration(take.asset_id);
  const progress = playing
    ? fileS
      ? position / fileS
      : position / (take.duration_s + 6)
    : undefined;
  const m = take.measurements;
  const clipped = m?.clipped_samples ?? 0;
  const lufs = num1(locale, m?.lufs);
  const peak = num1(locale, m?.true_peak_dbfs ?? m?.peak_dbfs);
  const entries: MenuEntry[] = [
    {
      key: 'pase',
      label: s.menu.listenPase,
      icon: <Clapperboard />,
      onSelect: () => {
        window.location.href = studioHref(slug, 'pase', flat.cue.code);
      },
    },
  ];
  if (canEdit && recorded && take.placement === 'measured') {
    entries.push({
      key: 'rule',
      label: s.menu.recolocate,
      icon: <ClipboardPaste />,
      onSelect: () => onPlacement('rule'),
    });
  }
  if (canEdit && take.placement === 'rule') {
    entries.push({
      key: 'said',
      label: s.menu.backToSaid,
      icon: <Eraser />,
      onSelect: () => onPlacement('measured'),
    });
  }
  if (canEdit && take.needs_review) {
    entries.push({ key: 'keep', label: s.menu.keepHere, icon: <Pin />, onSelect: onKeepHere });
  }
  if (canEdit) {
    entries.push({
      key: 'note',
      label: take.note ? s.menu.editNote : s.menu.addNote,
      icon: <StickyNote />,
      onSelect: () => setPanel('note'),
    });
  }
  if (canEdit && recorded && take.number !== null && take.asset_id) {
    entries.push({
      key: 'punch',
      label: s.menu.punch,
      icon: <Scissors />,
      onSelect: () => void mayLeave(noteLeaving).then((ok) => ok && setPanel('punch')),
    });
  }
  if (canEdit && take.number !== null) {
    entries.push({
      key: 'delete',
      label: s.menu.remove,
      icon: <Trash2 />,
      onSelect: onDelete,
      destructive: true,
    });
  }
  return (
    // biome-ignore lint/a11y/useKeyWithClickEvents: the play button is the keyboard route
    <li
      onClick={onSelect}
      aria-current={selected ? 'true' : undefined}
      className={cn(
        'rounded-lg border px-4 py-3',
        take.active
          ? 'border-border bg-accent-soft'
          : playing || selected
            ? 'border-accent bg-surface'
            : 'border-border bg-surface',
      )}
    >
      <div className="grid grid-cols-[auto_minmax(0,1fr)_auto_auto] items-center gap-x-3 gap-y-2 md:grid-cols-[auto_minmax(8rem,12rem)_minmax(0,1fr)_minmax(9rem,13rem)_auto_auto]">
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onSelect();
            player.toggle(take);
          }}
          disabled={!take.asset_id}
          aria-label={fmt(playing ? t.pauseTake : t.playTake, { n })}
          className="border-control-border hover:bg-surface-2 flex size-10 items-center justify-center rounded-full border outline-none focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:size-11"
        >
          {playing ? (
            <Pause className="size-4" aria-hidden="true" />
          ) : (
            <Play className="size-4" aria-hidden="true" />
          )}
        </button>
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.9375rem] font-medium">
            {fmt(s.takeLine, { n, d: formatSeconds1(take.duration_s, locale) })}
            <SourceBadge take={take} copy={copy} />
          </p>
          <p className="text-fg-muted truncate text-[0.8125rem]">{sourceLine(take, copy)}</p>
        </div>
        <div className="hidden min-w-0 md:block">
          <Waveform assetId={take.asset_id} progress={progress} className="h-7" />
        </div>
        <div className="hidden min-w-0 space-y-0.5 text-[0.75rem] md:block">
          <p className="data-mono text-fg-muted">
            {lufs !== null && peak !== null
              ? fmt(s.measures, { lufs, peak })
              : take.asset_id
                ? s.unmeasured
                : ''}
          </p>
          {clipped > 0 ? (
            <p className="text-warn flex items-center gap-1">
              <TriangleAlert className="size-3 shrink-0" aria-hidden="true" />
              {fmt(s.clipped, { n: clipped })}
            </p>
          ) : null}
          {take.latency_estimated ? (
            <p className="text-warn flex items-center gap-1">
              <TriangleAlert className="size-3 shrink-0" aria-hidden="true" />
              {s.latency}
            </p>
          ) : null}
          {take.note ? (
            <p className="text-fg-muted truncate">{fmt(s.note, { text: take.note })}</p>
          ) : null}
        </div>
        <div className="justify-self-end">
          {take.active ? (
            <span className="label-mono text-ok flex items-center gap-1.5 px-2">
              <CircleCheck className="size-4" aria-hidden="true" />
              {s.chosen}
            </span>
          ) : canEdit ? (
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={(e) => {
                e.stopPropagation();
                onChoose();
              }}
              aria-keyshortcuts="Enter"
            >
              <CircleCheck aria-hidden="true" />
              {s.choose}
            </Button>
          ) : null}
        </div>
        {/* biome-ignore lint/a11y/noStaticElementInteractions: keeps the menu clicks off the row */}
        <div onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
          <TakeMenu entries={entries} label={fmt(s.menuFor, { n })} />
        </div>
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-2 md:hidden">
        <span className="data-mono text-fg-muted text-[0.75rem]">
          {lufs !== null && peak !== null ? fmt(s.measures, { lufs, peak }) : null}
        </span>
        <TakeBadges take={take} block={flat.block} locale={locale} copy={copy} />
      </div>
      <div className="mt-2 hidden flex-wrap items-center gap-2 md:flex">
        <TakeBadges
          take={{ ...take, latency_estimated: false, measurements: null }}
          block={flat.block}
          locale={locale}
          copy={copy}
        />
      </div>
      {panel === 'note' ? (
        <NotePanel
          take={take}
          copy={copy}
          leaving={noteLeaving}
          onSave={onNote}
          onClose={() => setPanel(null)}
        />
      ) : null}
      {panel === 'punch' ? (
        <PunchPanel
          take={take}
          cueCode={flat.cue.code}
          slug={slug}
          player={player}
          copy={copy}
          locale={locale}
          onClose={() => setPanel(null)}
        />
      ) : null}
    </li>
  );
}

// ── Delete dialog (E110d) ───────────────────────────────────────────────────────

function DeleteTakeDialog({
  take,
  flat,
  copy,
  locale,
  busy,
  onCancel,
  onConfirm,
}: {
  take: StudioTake | null;
  flat: FlatCue;
  copy: StudioCopy;
  locale: Locale;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const d = copy.studio.spaces.del;
  const code = flat.cue.code;
  const preview = useMemo(() => (take ? deletePreview(flat.cue, take) : null), [take, flat.cue]);
  const kind = (x: StudioTake) =>
    takeSourceKind(x) === 'ai'
      ? copy.studio.spaces.sala.sourceAi
      : copy.studio.spaces.sala.sourceMic;
  const len = (x: StudioTake) => formatSeconds1(x.duration_s, locale);
  const n = take?.number ?? 0;
  const punchList = preview?.punchChildren.map((_c, i) => `${n}.${i + 1}`).join(', ');
  return (
    <Dialog open={take !== null} onOpenChange={(open) => !open && onCancel()}>
      <DialogContent closeLabel={d.close}>
        {take && preview ? (
          <div className="space-y-4">
            <DialogTitle className="flex items-start gap-3">
              <Trash2 className="text-destructive mt-1 size-5 shrink-0" aria-hidden="true" />
              {preview.last ? fmt(d.lastTitle, { code }) : fmt(d.title, { n, code })}
            </DialogTitle>
            <DialogDescription className="text-fg-muted text-sm">
              {preview.last
                ? fmt(d.lastBody, { code })
                : preview.wasChosen
                  ? fmt(d.chosenBody, { next: preview.successor?.number ?? 0 })
                  : fmt(d.plainBody, { n, code })}
              {preview.punchChildren.length > 0
                ? fmt(preview.punchChildren.length === 1 ? d.punchOne : d.punchMany, {
                    list: punchList ?? '',
                  })
                : null}
            </DialogDescription>
            <ul className="bg-surface-2 space-y-1 rounded-md px-4 py-3 text-[0.8125rem]">
              <li>
                {take.note
                  ? fmt(d.rowTakeNote, { n, source: kind(take), d: len(take), text: take.note })
                  : fmt(d.rowTake, { n, source: kind(take), d: len(take) })}
              </li>
              {preview.punchChildren.map((c, i) => (
                <li key={c.id}>
                  {fmt(d.rowPunch, {
                    n,
                    k: i + 1,
                    d: formatSeconds1(
                      Math.max(0, (c.punch_out_s ?? 0) - (c.punch_in_s ?? 0)),
                      locale,
                    ),
                  })}
                </li>
              ))}
              {preview.wasChosen && preview.successor ? (
                <li>
                  {fmt(d.rowStays, {
                    n: preview.successor.number ?? 0,
                    source: kind(preview.successor),
                    d: len(preview.successor),
                  })}
                </li>
              ) : null}
            </ul>
            {preview.generated ? <p className="text-fg-muted text-[0.75rem]">{d.aiNote}</p> : null}
            <div className="flex flex-wrap justify-end gap-3">
              <Button variant="outline" onClick={onCancel}>
                {copy.common.cancel}
              </Button>
              <Button variant="destructive" disabled={busy} onClick={onConfirm}>
                <Trash2 aria-hidden="true" />
                {busy ? d.working : d.confirm}
              </Button>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

// ── Right column ────────────────────────────────────────────────────────────────

function GearCard({
  slug,
  cueCode,
  copy,
  locale,
}: {
  slug: string;
  cueCode: string;
  copy: StudioCopy;
  locale: Locale;
}) {
  const g = copy.studio.spaces.sala.gear;
  const [prefs] = usePrefs();
  const { inputs, outputs } = useDeviceLists();
  const mic = prefs.micId
    ? (inputs.find((d) => d.deviceId === prefs.micId)?.label ?? null)
    : (inputs.find((d) => d.deviceId === 'default')?.label ?? g.defaultMic);
  const sink = prefs.sinkId
    ? (outputs.find((d) => d.deviceId === prefs.sinkId)?.label ?? null)
    : null;
  const latency = latencyFor(prefs, prefs.micId, prefs.sinkId);
  const rows: { label: string; value: string | null }[] = [
    { label: g.mic, value: mic || null },
    { label: g.headphones, value: sink ?? g.systemOut },
    {
      label: g.latency,
      value: latency ? `${formatNumber(locale, Math.round(latency.seconds * 1000))} ms` : null,
    },
    {
      label: g.noise,
      value: prefs.noise ? `${formatNumber(locale, prefs.noise.db, 0)} dBFS` : null,
    },
  ];
  return (
    <section className="border-border bg-surface rounded-lg border p-4">
      <h2 className="label-mono mb-3">{g.title}</h2>
      <dl className="space-y-2 text-sm">
        {rows.map((r) => (
          <div key={r.label} className="flex items-baseline gap-3">
            <span
              aria-hidden="true"
              className={cn('size-2 shrink-0 rounded-full', r.value ? 'bg-ok' : 'bg-fg-muted')}
            />
            <dt className="text-fg-muted w-28 shrink-0">{r.label}</dt>
            <dd className="min-w-0 truncate">{r.value ?? g.unmeasured}</dd>
          </div>
        ))}
      </dl>
      <a
        href={studioHref(slug, 'room', cueCode)}
        className="text-accent mt-3 inline-block text-[0.8125rem] underline-offset-2 hover:underline"
      >
        {g.open} →
      </a>
    </section>
  );
}

// ── The screen ──────────────────────────────────────────────────────────────────

export default function StudioRoomTakes({
  slug,
  room,
  flat,
  copy,
  locale,
  canEdit,
}: {
  slug: string;
  room: Room;
  flat: FlatCue | null;
  copy: StudioCopy;
  locale: Locale;
  canEdit: boolean;
}) {
  const t = copy.studio;
  const s = t.spaces.sala;
  const d = t.direction;
  const { api, view, setView, busy, notice, run, setNotice } = room;
  const player = useTakePlayer();
  const [selected, setSelected] = useState<string | null>(null);
  const [compareId, setCompareId] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [retakeText, setRetakeText] = useState('');
  const cue = flat?.cue ?? null;
  const shots = useMemo(() => timedShots(view), [view]);
  const takes = useMemo(() => (cue ? takesNewestFirst(cue) : []), [cue]);
  const chosen = takes.find((x) => x.active) ?? null;

  // the take in the monitor: the one playing, else the one last picked, else the chosen one
  const playing = takes.find((x) => x.id === player.playingId) ?? null;
  const monitored =
    playing ??
    takes.find((x) => x.id === selected) ??
    takes.find((x) => x.id === compareId) ??
    chosen ??
    takes[0] ??
    null;
  const compare = takes.find((x) => x.id === compareId) ?? (monitored?.active ? null : monitored);

  const listen = (take: StudioTake, from = 0) => {
    setSelected(take.id);
    if (!take.active) setCompareId(take.id);
    player.play(take, from);
  };

  // biome-ignore lint/correctness/useExhaustiveDependencies: `listen` only reads `player` and these setters
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (ignoreKey(event) || !cue) return;
      if (/^[1-9]$/.test(event.key)) {
        const take = cue.takes.find((x) => x.number === Number(event.key));
        if (take) listen(take);
      } else if (event.key === ' ') {
        event.preventDefault();
        if (player.playingId) player.stop();
        else if (monitored) listen(monitored);
      } else if (event.key === 'Enter' && canEdit && selected) {
        const take = cue.takes.find((x) => x.id === selected);
        if (take && !take.active) {
          event.preventDefault();
          void run(() => api.choose(slug, cue.code, take.id), t.takes.chosenDone);
        }
      } else if ((event.key === 'Delete' || event.key === 'Backspace') && canEdit && selected) {
        const take = cue.takes.find((x) => x.id === selected);
        if (take && take.number !== null) {
          event.preventDefault();
          setDeleting(take.id);
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [cue, selected, canEdit, player, monitored, run, api, slug, t.takes.chosenDone]);

  if (!flat || !cue) return <p className="text-fg-muted p-8">{t.empty}</p>;

  const tcIn = cue.tc_in_s ?? 0;
  const isPlaying = playing !== null;
  const fileStart = monitored?.file_start_s ?? tcIn;
  const playhead = isPlaying ? fileStart + player.position : tcIn;
  const lines = layoutTake(cue.text, cue.marks, cue.text_start, 34);
  const heard = monitored && isPlaying ? heardLineIndex(lines, monitored, player.position) : -1;
  const tones = lineTones({
    lines: lines.length,
    followPace: true,
    paced: heard,
    running: isPlaying,
  });
  const heardLine = heard >= 0 ? lines[heard] : null;
  const subtitle = heardLine
    ? heardLine.parts.map((p) => (p.kind === 'text' ? p.text : '')).join('')
    : null;
  const total = isPlaying ? player.duration || playing.duration_s : (monitored?.duration_s ?? 0);
  // What a plain «play» hears is the take's window, never the pre-roll and beeps: the readout and
  // «Queda» count inside it, while `player.position` stays file time for the line highlight.
  const piece = monitored?.play ?? null;
  const windowIn = piece?.src_in_s ?? 0;
  const windowLength = piece?.length_s ?? total;
  const heardS = isPlaying ? Math.min(windowLength, Math.max(0, player.position - windowIn)) : 0;
  const state: CounterState = isPlaying ? 'listening' : 'standby';
  const blockTakes = flat.block.block_takes;
  const blockTake =
    takes.length === 0 ? (blockTakes.find((x) => x.active) ?? blockTakes[0] ?? null) : null;
  const deletingTake = takes.find((x) => x.id === deleting) ?? null;

  const confirmDelete = async () => {
    if (!deletingTake) return;
    const code = cue.code;
    const n = deletingTake.number ?? 0;
    const got: { view: StudioView | null } = { view: null };
    player.stop();
    const ok = await run(async () => {
      got.view = await api.deleteTake(slug, deletingTake.id);
      return got.view;
    });
    setDeleting(null);
    if (!ok) return;
    setSelected(null);
    setCompareId(null);
    const after = got.view
      ? flattenCues(got.view).find((f) => f.cue.code === code)?.cue
      : undefined;
    const now = soundsNow(after);
    setNotice({
      tone: 'ok',
      text: now
        ? fmt(t.spaces.del.done, { n, next: now.number ?? 0 })
        : after && after.takes.length === 0
          ? fmt(t.spaces.del.doneLast, { n, code })
          : fmt(t.spaces.del.doneOther, { n }),
    });
  };

  /** The same passage of the line in `to`: the playing take's place in its speech window, mapped. */
  const matchedPosition = (from: StudioTake | null, to: StudioTake) => {
    if (!from || from.id === to.id) return player.position;
    const a = speechWindow(from);
    const b = speechWindow(to);
    const fraction = a.end > a.start ? (player.position - a.start) / (a.end - a.start) : 0;
    return b.start + Math.min(Math.max(fraction, 0), 1) * (b.end - b.start);
  };

  const abButton = (label: string, take: StudioTake | null, on: boolean) => (
    <button
      type="button"
      disabled={!take?.asset_id}
      aria-pressed={on}
      onClick={() => take && listen(take, isPlaying ? matchedPosition(playing, take) : 0)}
      className={cn(
        'h-8 rounded px-3 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50',
        on ? 'bg-bg border-control-border border text-fg' : 'text-fg-muted hover:text-fg',
      )}
    >
      {label}
    </button>
  );

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 p-4 sm:p-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="min-w-0 space-y-6">
        <section
          aria-label={s.monitor}
          className="border-border bg-surface grid gap-4 rounded-lg border p-4 lg:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]"
        >
          <div className="min-w-0 space-y-3">
            <Stage shot={shotAt(shots, playhead)} time={playhead} copy={copy} locale={locale} small>
              {subtitle ? (
                <p
                  aria-label={undefined}
                  data-theme="dark"
                  className="bg-bg/80 text-fg absolute right-3 bottom-3 left-3 rounded px-3 py-1.5 text-center text-sm"
                >
                  {subtitle}
                </p>
              ) : null}
            </Stage>
            <RoomCounter
              compact
              time={playhead}
              fps={view.project.fps}
              state={state}
              enters={null}
              takeCode={fmt(s.takeLine, {
                n: monitored?.number ?? 0,
                d: formatSeconds1(monitored?.duration_s ?? 0, locale),
              })}
              takeLength={null}
              takeClock={heardS}
              leftLabel={t.spaces.counter.left}
              left={Math.max(0, windowLength - heardS)}
              copy={copy}
              locale={locale}
            />
          </div>
          <div className="min-w-0 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="label-mono text-accent" aria-live="polite">
                {isPlaying && monitored
                  ? monitored.voice
                    ? fmt(s.listening, {
                        n: monitored.number ?? 0,
                        kind: takeSourceKind(monitored) === 'ai' ? s.sourceAi : s.sourceMic,
                        voice: monitored.voice,
                      })
                    : fmt(s.listeningNoVoice, {
                        n: monitored.number ?? 0,
                        kind: takeSourceKind(monitored) === 'ai' ? s.sourceAi : s.sourceMic,
                      })
                  : s.monitorIdle}
              </p>
              {/* biome-ignore lint/a11y/useSemanticElements: a button group, not a form fieldset */}
              <div
                role="group"
                aria-label={s.abLabel}
                className="border-border bg-surface-2/60 flex rounded-md border p-0.5"
              >
                {abButton(
                  fmt(s.abThis, { n: (compare ?? monitored)?.number ?? 0 }),
                  compare ?? monitored,
                  isPlaying && playing?.id === (compare ?? monitored)?.id && !playing?.active,
                )}
                {abButton(
                  chosen ? fmt(s.abChosen, { n: chosen.number ?? 0 }) : s.abNoChosen,
                  chosen,
                  isPlaying && playing?.active === true,
                )}
              </div>
            </div>
            <section
              aria-label={t.take.textLabel}
              className="space-y-1 text-[1.125rem] font-medium leading-[1.4] sm:text-[1.25rem]"
            >
              {lines.map((line, i) => (
                <p
                  // biome-ignore lint/suspicious/noArrayIndexKey: lines are positional
                  key={i}
                  aria-current={tones[i] === 'current' && isPlaying ? 'true' : undefined}
                  className={cn(
                    'border-l-4 pl-3',
                    tones[i] === 'current' && isPlaying && 'border-accent text-fg',
                    (tones[i] === 'ahead' || (tones[i] === 'current' && !isPlaying)) &&
                      'text-fg-muted border-transparent',
                    tones[i] === 'done' && 'text-fg-muted border-transparent',
                  )}
                >
                  {line.parts.map((p) => (p.kind === 'text' ? p.text : '')).join('')}
                  {line.parts
                    .filter((p) => p.kind === 'mark')
                    .map((p, k) => (
                      // biome-ignore lint/suspicious/noArrayIndexKey: marks are positional
                      <span key={k} className="text-info ml-2" aria-hidden="true">
                        {p.kind === 'mark'
                          ? p.mark === 'pause'
                            ? '/'
                            : p.mark === 'long_pause'
                              ? '//'
                              : '’'
                          : null}
                      </span>
                    ))}
                </p>
              ))}
            </section>
            <div className="flex items-center gap-3">
              <button
                type="button"
                disabled={!monitored?.asset_id}
                aria-label={isPlaying ? s.transportPause : s.transportPlay}
                onClick={() => (isPlaying ? player.stop() : monitored && listen(monitored))}
                className="bg-fg text-bg flex size-10 shrink-0 items-center justify-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50 pointer-coarse:size-11"
              >
                {isPlaying ? (
                  <Pause className="size-4" aria-hidden="true" />
                ) : (
                  <Play className="size-4" aria-hidden="true" />
                )}
              </button>
              <div className="min-w-0 flex-1">
                <Waveform
                  assetId={monitored?.asset_id ?? null}
                  progress={isPlaying && total > 0 ? player.position / total : undefined}
                />
              </div>
              <span className="data-mono text-fg-muted shrink-0 text-[0.75rem]">
                {formatSeconds1(heardS, locale)} / {formatSeconds1(windowLength, locale)}
              </span>
            </div>
          </div>
        </section>

        <BlockWarnings warnings={flat.block.warnings} copy={copy} />
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p className="label-mono">{fmt(s.listTitle, { code: cue.code })}</p>
          <p className="label-mono hidden normal-case tracking-normal md:block">{s.keys}</p>
        </div>
        {notice ? (
          <p
            role={notice.tone === 'error' ? 'alert' : 'status'}
            className={cn(
              'flex items-center gap-2 rounded-md border px-4 py-2.5 text-sm',
              notice.tone === 'error' ? 'border-destructive text-destructive' : 'border-border',
            )}
          >
            {notice.tone === 'ok' ? (
              <CircleCheck className="text-ok size-4 shrink-0" aria-hidden="true" />
            ) : null}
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
                {player.playingId === blockTake.id ? (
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
              {s.none}
            </div>
          )
        ) : (
          <ul className="space-y-3">
            {takes.map((take) => (
              <TakeRow
                key={take.id}
                take={take}
                flat={flat}
                selected={selected === take.id}
                playing={player.playingId === take.id}
                position={player.position}
                canEdit={canEdit}
                busy={busy}
                slug={slug}
                player={player}
                copy={copy}
                locale={locale}
                onSelect={() => {
                  setSelected(take.id);
                  if (!take.active) setCompareId(take.id);
                }}
                onChoose={() =>
                  void run(() => api.choose(slug, cue.code, take.id), t.takes.chosenDone)
                }
                onPlacement={(placement) =>
                  void run(() => api.patchTake(slug, take.id, { placement }))
                }
                onKeepHere={() => void run(() => api.keepHere(slug, take.id), t.takes.keptDone)}
                onNote={async (note) => setView(await api.patchTake(slug, take.id, { note }))}
                onDelete={() => {
                  setSelected(take.id);
                  setDeleting(take.id);
                }}
              />
            ))}
          </ul>
        )}
      </div>

      <aside className="space-y-4">
        <GearCard slug={slug} cueCode={cue.code} copy={copy} locale={locale} />
        {canEdit ? (
          <section className="border-border bg-surface rounded-lg border p-4">
            <h2 className="label-mono mb-3">{s.retake.title}</h2>
            <Textarea
              value={retakeText}
              onChange={(e) => setRetakeText(e.target.value)}
              placeholder={s.retake.placeholder}
              aria-label={s.retake.label}
              rows={3}
            />
            <Button
              variant="outline"
              className="mt-3"
              disabled={busy || retakeText.trim() === '' || !(monitored ?? takes[0])}
              onClick={async () => {
                const target = monitored ?? takes[0];
                if (!target) return;
                const ok = await run(
                  () => api.requestRetake(slug, cue.code, target.id, retakeText.trim()),
                  d.retakeDone,
                );
                if (ok) setRetakeText('');
              }}
            >
              <Eraser className="hidden" aria-hidden="true" />
              {s.retake.button}
            </Button>
            <p className="text-fg-muted mt-2 text-[0.75rem]">
              {fmt(t.takes.name, { n: nextTakeNumber(cue) })}
            </p>
          </section>
        ) : null}
      </aside>

      <DeleteTakeDialog
        take={deletingTake}
        flat={flat}
        copy={copy}
        locale={locale}
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={() => void confirmDelete()}
      />
    </div>
  );
}
