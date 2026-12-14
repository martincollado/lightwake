// SPDX-License-Identifier: AGPL-3.0-or-later
// E110g / M110g / M110h · Ajustes · Narradores: the workspace's narrators. Wide: the table and,
// beside it, the sheet of the one being edited. Narrow: the list as cards; picking one (or «Nuevo
// narrador») swaps the list for the sheet, with a way back. Archived, never deleted.
import { ChevronLeft, ChevronRight, Mic, Plus, Sparkles } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  AI_MODELS,
  modelLabel,
  type Narrator,
  type NarratorBody,
  type NarratorKind,
  validVoiceId,
  voiceLine,
} from '../../lib/narrators.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Input, Textarea } from '../ui/input.tsx';
import { Select } from '../ui/select.tsx';
import { Feedback, type Message } from './shared.tsx';

type Copy = Messages['settings']['narrators'];
type Props = {
  initial: Narrator[];
  canEdit: boolean;
  /** Open the empty sheet straight away (`?nuevo=1`, from a picker's «Nuevo narrador…»). */
  startNew?: boolean;
  locale: Locale;
  copy: { narrators: Copy; errors: Messages['errors'] };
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
                setOpen(NEW);
                setMessage(null);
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
                                setOpen(n.id);
                                setMessage(null);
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
                            setOpen(n.id);
                            setMessage(null);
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
          <NarratorSheet
            key={open}
            narrator={editing}
            copy={copy}
            onClose={() => setOpen(null)}
            onSaved={(saved, text) => {
              put(saved);
              setMessage({ tone: 'ok', text });
              setOpen(null);
            }}
          />
        ) : null}
      </div>
    </div>
  );
}

function NarratorSheet({
  narrator,
  copy,
  onClose,
  onSaved,
}: {
  narrator: Narrator | null;
  copy: Props['copy'];
  onClose: () => void;
  onSaved: (n: Narrator, text: string) => void;
}) {
  const c = copy.narrators;
  const [name, setName] = useState(narrator?.name ?? '');
  const [kind, setKind] = useState<NarratorKind>(narrator?.kind ?? 'human');
  const [voice, setVoice] = useState(narrator?.ai_voice_id ?? '');
  const [model, setModel] = useState(narrator?.ai_model ?? '');
  const [notes, setNotes] = useState(narrator?.notes ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const voiceBad = kind === 'ai' && voice.trim() !== '' && !validVoiceId(voice);
  const ready = name.trim() !== '' && (kind === 'human' || (voice.trim() !== '' && !voiceBad));

  async function run(task: () => Promise<Narrator>, text: string) {
    setBusy(true);
    setError(null);
    try {
      onSaved(await task(), text);
    } catch (e) {
      const err = e instanceof ApiError ? e : null;
      if (err?.status === 409) setError(c.nameTaken);
      else setError(copy.errors[err?.kind ?? 'unknown'] ?? copy.errors.unknown);
    } finally {
      setBusy(false);
    }
  }

  function submit() {
    const body: NarratorBody = {
      name: name.trim(),
      kind,
      ai_voice_id: kind === 'ai' ? voice.trim() : null,
      ai_model: kind === 'ai' ? model || null : null,
      notes: notes.trim() || null,
    };
    const api = browserApi();
    void run(
      () => (narrator ? api.patchNarrator(narrator.id, body) : api.createNarrator(body)),
      c.saved,
    );
  }

  const label = 'text-fg-muted mb-1.5 block font-mono text-[0.6875rem] tracking-[0.12em] uppercase';
  const segment = (value: NarratorKind, text: string) => (
    <button
      type="button"
      aria-pressed={kind === value}
      onClick={() => setKind(value)}
      className={cn(
        'focus-visible:ring-accent h-9 rounded-[5px] px-3.5 text-sm outline-none focus-visible:ring-2 pointer-coarse:h-11',
        kind === value ? 'bg-surface-2 text-fg' : 'text-fg-muted hover:text-fg',
      )}
    >
      {text}
    </button>
  );

  return (
    <section
      aria-labelledby="narrator-sheet-title"
      className="bg-surface border-border w-full rounded-[var(--radius)] border p-5 @3xl:w-[360px] @3xl:shrink-0"
    >
      <button
        type="button"
        onClick={onClose}
        className="text-fg-muted hover:text-fg mb-3 -ml-1 inline-flex min-h-11 items-center gap-1 text-sm @3xl:hidden"
      >
        <ChevronLeft className="size-4" aria-hidden="true" />
        {c.title}
      </button>
      <h3 id="narrator-sheet-title" className="font-display mb-4 text-xl">
        {narrator ? narrator.name : c.newTitle}
      </h3>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready && !busy) submit();
        }}
      >
        <div>
          <label htmlFor="narrator-name" className={label}>
            {c.name}
          </label>
          <Input
            id="narrator-name"
            value={name}
            maxLength={200}
            placeholder={c.namePlaceholder}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>
        <fieldset>
          <legend className={label}>{c.kind}</legend>
          <div className="border-control-border inline-flex gap-1 rounded-md border p-0.5">
            {segment('human', c.kindHuman)}
            {segment('ai', c.kindAi)}
          </div>
        </fieldset>
        {kind === 'ai' && (
          <>
            <div>
              <label htmlFor="narrator-voice" className={label}>
                {c.voiceId}
              </label>
              <Input
                id="narrator-voice"
                value={voice}
                className="data-mono"
                placeholder={c.voiceIdPlaceholder}
                aria-invalid={voiceBad || undefined}
                aria-describedby="narrator-voice-hint"
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => setVoice(e.target.value)}
              />
              <p
                id="narrator-voice-hint"
                className={cn('mt-1.5 text-xs', voiceBad ? 'text-destructive' : 'text-fg-muted')}
              >
                {voiceBad ? c.voiceIdInvalid : c.voiceIdHint}
              </p>
            </div>
            <div>
              <label htmlFor="narrator-model" className={label}>
                {c.model}
              </label>
              <Select id="narrator-model" value={model} onChange={(e) => setModel(e.target.value)}>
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
          <label htmlFor="narrator-notes" className={label}>
            {c.notes}
          </label>
          <Textarea
            id="narrator-notes"
            value={notes}
            maxLength={2000}
            rows={3}
            placeholder={c.notesPlaceholder}
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>
        {error ? (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          {narrator ? (
            <Button
              type="button"
              variant="link"
              className={cn('mr-auto px-0', !narrator.archived && 'text-destructive')}
              disabled={busy}
              onClick={() =>
                void run(
                  () => browserApi().patchNarrator(narrator.id, { archived: !narrator.archived }),
                  narrator.archived ? c.restored : c.archivedDone,
                )
              }
            >
              {narrator.archived ? c.unarchive : c.archive}
            </Button>
          ) : (
            <span className="mr-auto" />
          )}
          <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
            {c.cancel}
          </Button>
          <Button type="submit" disabled={!ready || busy}>
            {narrator ? c.save : c.create}
          </Button>
        </div>
      </form>
    </section>
  );
}
