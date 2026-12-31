// SPDX-License-Identifier: AGPL-3.0-or-later
// E110g / M110g / M110h · Ajustes · Narradores: the workspace's narrators. Wide: the table and,
// beside it, the sheet of the one being edited. Narrow: the list as cards; picking one (or «Nuevo
// narrador») swaps the list for the sheet, with a way back. Archived, never deleted.
import { ChevronLeft, ChevronRight, Mic, Plus, Sparkles } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { type NarratorDraft, narratorDraft, narratorPatch } from '../../lib/autosaveNarrator.ts';
import { type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import {
  AI_MODELS,
  modelLabel,
  type Narrator,
  type NarratorBody,
  type NarratorKind,
  validVoiceId,
  voiceLine,
} from '../../lib/narrators.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Input, Textarea } from '../ui/input.tsx';
import { Select } from '../ui/select.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import { Feedback, type Message } from './shared.tsx';

type Copy = Messages['settings']['narrators'];
type Props = {
  initial: Narrator[];
  canEdit: boolean;
  /** Open the empty sheet straight away (`?nuevo=1`, from a picker's «Nuevo narrador…»). */
  startNew?: boolean;
  locale: Locale;
  copy: { narrators: Copy; common: Messages['common']; errors: Messages['errors'] };
};

const NEW = 'new';

function Badge({ kind, copy }: { kind: NarratorKind; copy: Copy }) {
  return (
    <span className="bg-surface-2 text-fg-muted rounded px-1.5 py-0.5 font-mono text-[0.625rem] tracking-[0.12em] uppercase">
      {kind === 'ai' ? copy.ai : copy.human}
    </span>
  );
}

function Avatar({ kind }: { kind: NarratorKind }) {
  const Icon = kind === 'ai' ? Sparkles : Mic;
  return (
    <span className="bg-surface-2 flex size-8 shrink-0 items-center justify-center rounded-full">
      <Icon className="text-fg size-4" aria-hidden="true" />
    </span>
  );
}

export default function NarratorsPanel({ initial, canEdit, startNew, locale, copy }: Props) {
  const c = copy.narrators;
  const [rows, setRows] = useState(initial);
  const [open, setOpen] = useState<string | null>(startNew && canEdit ? NEW : null);
  const [message, setMessage] = useState<Message>(null);
  const words = { human: c.human, ai: c.ai, booth: c.booth, provider: c.provider };
  const editing = open && open !== NEW ? (rows.find((r) => r.id === open) ?? null) : null;
  const leaving: LeaveRef = useRef(null);
  /** Another sheet (or none): what the open one has waiting is saved first. */
  async function show(next: string | null) {
    if (next === open || !(await mayLeave(leaving))) return;
    setOpen(next);
    setMessage(null);
  }

  const used = (n: Narrator) =>
    n.archived ? c.archived : n.projects ? plural(locale, c.used, n.projects) : c.unused;

  function put(saved: Narrator) {
    setRows((list) => {
      const others = list.filter((r) => r.id !== saved.id);
      const next = [...others, saved];
      return next.sort(
        (a, b) => Number(a.archived) - Number(b.archived) || a.name.localeCompare(b.name, locale),
      );
    });
  }

  const sheetOpen = open !== null;
  return (
    <div className="@container">
      <div className={cn('flex flex-col gap-5 @3xl:flex-row @3xl:items-start')}>
        <div className={cn('min-w-0 flex-1', sheetOpen && 'hidden @3xl:block')}>
          {canEdit && (
            <Button
              type="button"
              className="mb-4 w-full @xl:w-auto"
              variant="outline"
              onClick={() => {
                void show(NEW);
              }}
            >
              <Plus aria-hidden="true" />
              {c.add}
            </Button>
          )}
          {rows.length === 0 ? (
            <p className="text-fg-muted border-border rounded-[var(--radius)] border border-dashed p-6 text-sm">
              {c.empty}
            </p>
          ) : (
            <>
              <div className="hidden overflow-x-auto @2xl:block">
                <table className="border-border w-full border-separate border-spacing-0 overflow-hidden rounded-[var(--radius)] border text-sm">
                  <thead>
                    <tr className="text-fg-muted text-left font-mono text-[0.6875rem] tracking-[0.12em] uppercase">
                      <th className="px-3 py-2.5 font-normal whitespace-nowrap">{c.colName}</th>
                      <th className="px-3 py-2.5 font-normal whitespace-nowrap">{c.colKind}</th>
                      <th className="px-3 py-2.5 font-normal">{c.colVoice}</th>
                      <th className="px-3 py-2.5 font-normal whitespace-nowrap">{c.colUsed}</th>
                      <th className="w-10" />
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((n) => (
                      <tr
                        key={n.id}
                        className={cn(
                          'border-border [&>td]:border-border [&>td]:border-t',
                          n.archived && 'opacity-55',
                          open === n.id && 'bg-surface',
                        )}
                      >
                        <td className="px-3 py-3 whitespace-nowrap">
                          <span className="flex items-center gap-2.5">
                            <Avatar kind={n.kind} />
                            <span className="font-semibold">{n.name}</span>
                          </span>
                        </td>
                        <td className="px-3 py-3 whitespace-nowrap">
                          <Badge kind={n.kind} copy={c} />
                        </td>
                        <td className="text-fg-muted px-3 py-3">{voiceLine(n, words)}</td>
                        <td className="text-fg-muted px-3 py-3 whitespace-nowrap">{used(n)}</td>
                        <td className="px-2 py-3 text-right">
                          {canEdit && (
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon"
                              aria-label={c.edit.replace('{name}', n.name)}
                              onClick={() => {
                                void show(n.id);
                              }}
                            >
                              <ChevronRight aria-hidden="true" />
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <ul className="border-border divide-border divide-y overflow-hidden rounded-[var(--radius)] border @2xl:hidden">
                {rows.map((n) => {
                  const body = (
                    <>
                      <Avatar kind={n.kind} />
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-2">
                          <span className="truncate text-sm font-semibold">{n.name}</span>
                          <Badge kind={n.kind} copy={c} />
                        </span>
                        <span className="text-fg-muted mt-0.5 block truncate text-[0.8125rem]">
                          {voiceLine(n, words)} · {used(n)}
                        </span>
                      </span>
                    </>
                  );
                  return (
                    <li key={n.id} className={cn(n.archived && 'opacity-55')}>
                      {canEdit ? (
                        <button
                          type="button"
                          className="hover:bg-surface-2/60 focus-visible:ring-accent flex min-h-14 w-full items-center gap-3 px-3.5 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset"
                          aria-label={c.edit.replace('{name}', n.name)}
                          onClick={() => {
                            void show(n.id);
                          }}
                        >
                          {body}
                          <ChevronRight className="text-fg-muted size-4" aria-hidden="true" />
                        </button>
                      ) : (
                        <div className="flex min-h-14 items-center gap-3 px-3.5 py-3">{body}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
          {message && !sheetOpen ? (
            <div className="mt-3">
              <Feedback message={message} />
            </div>
          ) : null}
          <p className="text-fg-muted mt-4 text-xs leading-snug">
            {canEdit ? c.help : c.editorOnly}
          </p>
        </div>
        {sheetOpen && canEdit ? (
          editing ? (
            <NarratorEditSheet
              key={editing.id}
              narrator={editing}
              copy={copy}
              leaving={leaving}
              onChange={put}
              onClose={() => setOpen(null)}
              onArchived={(saved, text) => {
                put(saved);
                setMessage({ tone: 'ok', text });
                setOpen(null);
              }}
            />
          ) : (
            <NarratorSheet
              key={NEW}
              copy={copy}
              onClose={() => setOpen(null)}
              onSaved={(saved, text) => {
                put(saved);
                setMessage({ tone: 'ok', text });
                setOpen(null);
              }}
            />
          )
        ) : null}
      </div>
    </div>
  );
}

const LABEL = 'text-fg-muted mb-1.5 block font-mono text-[0.6875rem] tracking-[0.12em] uppercase';

/** The frame both sheets share: the way back on a phone and the title. */
function Sheet({
  title,
  back,
  onBack,
  children,
}: {
  title: string;
  back: string;
  onBack: () => void;
  children: React.ReactNode;
}) {
  return (
    <section
      aria-labelledby="narrator-sheet-title"
      className="bg-surface border-border w-full rounded-[var(--radius)] border p-5 @3xl:w-[360px] @3xl:shrink-0"
    >
      <button
        type="button"
        onClick={onBack}
        className="text-fg-muted hover:text-fg mb-3 -ml-1 inline-flex min-h-11 items-center gap-1 text-sm @3xl:hidden"
      >
        <ChevronLeft className="size-4" aria-hidden="true" />
        {back}
      </button>
      <h3 id="narrator-sheet-title" className="font-display mb-4 text-xl break-words">
        {title}
      </h3>
      {children}
    </section>
  );
}

/** Name, kind, voice and notes. `change` says whether the value is a choice or typed text. */
function NarratorFields({
  draft,
  copy: c,
  invalid,
  change,
}: {
  draft: NarratorDraft;
  copy: Copy;
  invalid?: Partial<Record<keyof NarratorDraft, string>>;
  change: <K extends keyof NarratorDraft>(
    key: K,
    value: NarratorDraft[K],
    how?: boolean | 'blur',
  ) => void;
}) {
  const { kind, voice, model } = draft.speech;
  const voiceBad = kind === 'ai' && voice.trim() !== '' && !validVoiceId(voice);
  const speech = (over: Partial<NarratorDraft['speech']>, how?: boolean | 'blur') =>
    change('speech', { ...draft.speech, ...over }, how);
  const segment = (value: NarratorKind, text: string) => (
    <button
      type="button"
      aria-pressed={kind === value}
      onClick={() => speech({ kind: value }, true)}
      className={cn(
        'focus-visible:ring-accent h-9 rounded-[5px] px-3.5 text-sm outline-none focus-visible:ring-2 pointer-coarse:h-11',
        kind === value ? 'bg-surface-2 text-fg' : 'text-fg-muted hover:text-fg',
      )}
    >
      {text}
    </button>
  );
  return (
    <>
      <div>
        <label htmlFor="narrator-name" className={LABEL}>
          {c.name}
        </label>
        <Input
          id="narrator-name"
          value={draft.name}
          maxLength={200}
          placeholder={c.namePlaceholder}
          aria-invalid={invalid?.name ? true : undefined}
          onChange={(e) => change('name', e.target.value, 'blur')}
          required
        />
        <FieldError message={invalid?.name} />
      </div>
      <fieldset>
        <legend className={LABEL}>{c.kind}</legend>
        <div className="border-control-border inline-flex gap-1 rounded-md border p-0.5">
          {segment('human', c.kindHuman)}
          {segment('ai', c.kindAi)}
        </div>
      </fieldset>
      {kind === 'ai' && (
        <>
          <div>
            <label htmlFor="narrator-voice" className={LABEL}>
              {c.voiceId}
            </label>
            <Input
              id="narrator-voice"
              value={voice}
              className="data-mono"
              placeholder={c.voiceIdPlaceholder}
              aria-invalid={voiceBad || invalid?.speech ? true : undefined}
              aria-describedby="narrator-voice-hint"
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => speech({ voice: e.target.value }, 'blur')}
            />
            <p
              id="narrator-voice-hint"
              className={cn('mt-1.5 text-xs', voiceBad ? 'text-destructive' : 'text-fg-muted')}
            >
              {voiceBad ? c.voiceIdInvalid : c.voiceIdHint}
            </p>
            {voiceBad ? null : <FieldError message={invalid?.speech} />}
          </div>
          <div>
            <label htmlFor="narrator-model" className={LABEL}>
              {c.model}
            </label>
            <Select
              id="narrator-model"
              value={model}
              onChange={(e) => speech({ model: e.target.value }, true)}
            >
              <option value="">{c.modelDefault}</option>
              {AI_MODELS.map((m) => (
                <option key={m} value={m}>
                  {modelLabel(m)}
                </option>
              ))}
            </Select>
          </div>
        </>
      )}
      <div>
        <label htmlFor="narrator-notes" className={LABEL}>
          {c.notes}
        </label>
        <Textarea
          id="narrator-notes"
          value={draft.notes}
          maxLength={2000}
          rows={3}
          placeholder={c.notesPlaceholder}
          onChange={(e) => change('notes', e.target.value)}
        />
      </div>
    </>
  );
}

/** An existing narrator: every field saves itself. Archiving stays a button. */
function NarratorEditSheet({
  narrator,
  copy,
  leaving,
  onChange,
  onClose,
  onArchived,
}: {
  narrator: Narrator;
  copy: Props['copy'];
  leaving: LeaveRef;
  onChange: (n: Narrator) => void;
  onClose: () => void;
  onArchived: (n: Narrator, text: string) => void;
}) {
  const c = copy.narrators;
  const auto = useAutosave<NarratorDraft, Narrator, Partial<NarratorBody>>({
    row: narrator,
    draftOf: narratorDraft,
    patchOf: (field, draft, row) => {
      const made = narratorPatch(field, draft, row);
      if (made.ok) return made;
      const message = {
        name: c.nameRequired,
        voiceMissing: c.voiceRequired,
        voiceInvalid: c.voiceIdInvalid,
      }[made.problem];
      return { ok: false, message };
    },
    revisionOf: () => undefined,
    save: (patch) => browserApi().patchNarrator(narrator.id, patch),
    reload: async () => {
      const found = (await browserApi().narrators()).find((n) => n.id === narrator.id);
      if (!found) throw new ApiError({ status: 404, title: 'not found' });
      return found;
    },
    describe: describeSave(copy.errors, copy.errors.unknown, c.nameTaken),
    onSaved: onChange,
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** The voice that becoming «a person» dropped, to take it back. */
  const [dropped, setDropped] = useState<NarratorDraft['speech'] | null>(null);
  const closeUndo = useCallback(() => setDropped(null), []);
  const done = async () => {
    if (await guard.leave()) onClose();
  };

  async function archive() {
    setBusy(true);
    setError(null);
    try {
      if (!(await guard.leave())) return;
      const saved = await browserApi().patchNarrator(narrator.id, {
        archived: !narrator.archived,
      });
      onArchived(saved, narrator.archived ? c.restored : c.archivedDone);
    } catch (failure) {
      setError(describeSave(copy.errors, copy.errors.unknown, c.nameTaken)(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet title={narrator.name} back={c.title} onBack={() => void done()}>
      <form
        className="flex flex-col gap-4"
        noValidate
        onBlur={() => void controller.flush()}
        onSubmit={(event) => {
          event.preventDefault();
          void controller.flush();
        }}
      >
        <NarratorFields
          draft={auto.draft}
          copy={c}
          invalid={auto.invalid}
          change={(key, value, how) => {
            if (key === 'speech') {
              const before = controller.snapshot().draft.speech;
              const next = value as NarratorDraft['speech'];
              if (next.kind === 'human' && before.kind === 'ai' && before.voice) {
                setDropped(before);
              }
            }
            controller.set(key, value, how);
          }}
        />
        {error ? (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        ) : null}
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
          <Button type="button" variant="outline" onClick={() => void done()}>
            {copy.common.done}
          </Button>
        </AutosaveBar>
        <Button
          type="button"
          variant="link"
          className={cn('self-start px-0', !narrator.archived && 'text-destructive')}
          disabled={busy}
          onClick={() => void archive()}
        >
          {narrator.archived ? c.unarchive : c.archive}
        </Button>
      </form>
      {dropped ? (
        <UndoToast
          message={c.voiceRemoved}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          onUndo={() => {
            controller.set('speech', dropped, true);
            setDropped(null);
          }}
          onClose={closeUndo}
        />
      ) : null}
    </Sheet>
  );
}

/** A new narrator: nothing exists until «Create». */
function NarratorSheet({
  copy,
  onClose,
  onSaved,
}: {
  copy: Props['copy'];
  onClose: () => void;
  onSaved: (n: Narrator, text: string) => void;
}) {
  const c = copy.narrators;
  const [draft, setDraft] = useState<NarratorDraft>({
    name: '',
    speech: { kind: 'human', voice: '', model: '' },
    notes: '',
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { kind, voice, model } = draft.speech;
  const ready =
    draft.name.trim() !== '' && (kind === 'human' || (voice.trim() !== '' && validVoiceId(voice)));

  async function submit() {
    const body: NarratorBody = {
      name: draft.name.trim(),
      kind,
      ai_voice_id: kind === 'ai' ? voice.trim() : null,
      ai_model: kind === 'ai' ? model || null : null,
      notes: draft.notes.trim() || null,
    };
    setBusy(true);
    setError(null);
    try {
      onSaved(await browserApi().createNarrator(body), c.saved);
    } catch (e) {
      setError(describeSave(copy.errors, copy.errors.unknown, c.nameTaken)(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet title={c.newTitle} back={c.title} onBack={onClose}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready && !busy) void submit();
        }}
      >
        <NarratorFields
          draft={draft}
          copy={c}
          change={(key, value) => setDraft((current) => ({ ...current, [key]: value }))}
        />
        {error ? (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
            {c.cancel}
          </Button>
          <Button type="submit" disabled={!ready || busy}>
            {c.create}
          </Button>
        </div>
      </form>
    </Sheet>
  );
}
