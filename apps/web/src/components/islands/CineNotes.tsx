// SPDX-License-Identifier: AGPL-3.0-or-later
// Film craft, "My notes": the user's private notes (title, topics, status) and a create / edit
// form. Notes are indexed asynchronously by a worker, so while any note is still pending the list
// is refetched gently every few seconds and the polling stops once all are indexed.
import { Lock, Plus, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import {
  type CineNote,
  cineClient,
  formatTopics,
  hasPendingIndex,
  NOTES_POLL_MS,
  noteInput,
  parseTopics,
} from '../../lib/cine.ts';
import { formatDate } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';
import type { CineCopy } from './CinePanel.tsx';

interface Props {
  locale: Locale;
  copy: CineCopy;
  /** Note open in the editor (from the URL), or null. */
  noteId: string | null;
  /** `null` opens no note; `'new'` is not used: a blank form is shown when `creating`. */
  onOpen: (id: string | null) => void;
}

interface Form {
  title: string;
  body: string;
  language: 'es' | 'en';
  topics: string;
}

const blank = (locale: Locale): Form => ({ title: '', body: '', language: locale, topics: '' });

export default function CineNotes({ locale, copy, noteId, onOpen }: Props) {
  const t = copy.craft;
  const client = useRef(cineClient(browserApi())).current;
  const [notes, setNotes] = useState<CineNote[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<Form>(blank(locale));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  const errorText = useCallback(
    (e: unknown, fallback: string) =>
      e instanceof ApiError ? (copy.errors[e.kind] ?? fallback) : fallback,
    [copy.errors],
  );

  const refresh = useCallback(async () => {
    try {
      setNotes(await client.listNotes());
      setListError(null);
    } catch (e) {
      setListError(errorText(e, t.notesLoadFailed));
    }
  }, [client, errorText, t.notesLoadFailed]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Gentle polling: only while some note still waits for indexing.
  const pending = notes ? hasPendingIndex(notes) : false;
  useEffect(() => {
    if (!pending) return;
    const timer = window.setInterval(() => void refresh(), NOTES_POLL_MS);
    return () => window.clearInterval(timer);
  }, [pending, refresh]);

  // Load the note named by the URL into the editor.
  useEffect(() => {
    if (!noteId) return;
    let live = true;
    setCreating(false);
    setMessage(null);
    client
      .getNote(noteId)
      .then((n) => {
        if (!live) return;
        setForm({
          title: n.title,
          body: n.body,
          language: n.language,
          topics: formatTopics(n.topics),
        });
      })
      .catch((e) => {
        if (!live) return;
        setMessage({
          kind: 'error',
          text: e instanceof ApiError && e.status === 404 ? t.noteMissing : errorText(e, t.failed),
        });
        onOpen(null);
      });
    return () => {
      live = false;
    };
  }, [noteId, client, errorText, onOpen, t.noteMissing, t.failed]);

  const editing = noteId !== null || creating;

  function startNew() {
    onOpen(null);
    setForm(blank(locale));
    setMessage(null);
    setCreating(true);
  }

  function close() {
    setCreating(false);
    setMessage(null);
    onOpen(null);
  }

  async function save(event: React.SyntheticEvent) {
    event.preventDefault();
    const body = noteInput(form);
    if (!body) {
      setMessage({ kind: 'error', text: t.noteRequired });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const saved = noteId ? await client.updateNote(noteId, body) : await client.createNote(body);
      setMessage({ kind: 'ok', text: t.noteSaved });
      setCreating(false);
      onOpen(saved.id);
      await refresh();
    } catch (e) {
      setMessage({ kind: 'error', text: errorText(e, t.noteSaveFailed) });
    } finally {
      setBusy(false);
    }
  }

  async function remove(note: CineNote) {
    if (!window.confirm(fmt(t.noteDeleteConfirm, { title: note.title }))) return;
    setMessage(null);
    try {
      await client.deleteNote(note.id);
      if (note.id === noteId) close();
      await refresh();
    } catch (e) {
      setMessage({ kind: 'error', text: errorText(e, t.noteDeleteFailed) });
    }
  }

  const topicChips = parseTopics(form.topics);

  return (
    <div className="mt-5">
      <p className="text-fg-muted flex items-start gap-2 text-sm">
        <Lock className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
        <span>{t.notesPrivacy}</span>
      </p>

      <div className="mt-4 grid gap-6 @3xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <section aria-label={t.tabNotes} className="min-w-0">
          <div className="flex items-center justify-between gap-3">
            <p className="label-mono">{t.tabNotes}</p>
            <Button type="button" size="sm" variant="outline" onClick={startNew}>
              <Plus aria-hidden="true" />
              {t.notesNew}
            </Button>
          </div>
          <div className="mt-3" aria-live="polite">
            {listError ? (
              <p className="text-destructive text-sm">{listError}</p>
            ) : notes === null ? (
              <p className="text-fg-muted text-sm" role="status">
                {t.notesLoading}
              </p>
            ) : notes.length === 0 ? (
              <div className="border-border rounded-lg border p-6 text-center">
                <p className="text-fg-muted mx-auto max-w-sm text-sm">{t.notesEmpty}</p>
              </div>
            ) : (
              <ul className="space-y-2">
                {notes.map((n) => (
                  <li
                    key={n.id}
                    className={`bg-surface rounded-lg border p-3 ${
                      n.id === noteId ? 'border-accent' : 'border-border'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <button
                        type="button"
                        aria-label={fmt(t.noteEdit, { title: n.title })}
                        aria-current={n.id === noteId ? 'true' : undefined}
                        onClick={() => onOpen(n.id)}
                        className="focus-visible:ring-accent min-w-0 rounded text-left text-sm font-medium outline-none focus-visible:ring-2"
                      >
                        {n.title}
                      </button>
                      <Button
                        type="button"
                        size="icon"
                        variant="ghost"
                        className="-my-1 -mr-1 size-8"
                        aria-label={`${t.noteDelete}: ${n.title}`}
                        onClick={() => void remove(n)}
                      >
                        <Trash2 aria-hidden="true" />
                      </Button>
                    </div>
                    {n.topics.length > 0 ? (
                      <ul className="mt-2 flex flex-wrap gap-1.5" aria-label={t.noteTopics}>
                        {n.topics.map((topic) => (
                          <li
                            key={topic}
                            className="bg-surface-2 text-fg-muted rounded-full px-2 py-0.5 text-xs"
                          >
                            {topic}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                    <p className="label-mono mt-2 flex flex-wrap items-center gap-x-2">
                      <span>{fmt(t.noteUpdated, { date: formatDate(locale, n.updated_at) })}</span>
                      <span aria-hidden="true">·</span>
                      <span className={n.indexed ? 'text-ok' : 'text-warn'}>
                        {n.indexed ? t.noteIndexed : t.notePending}
                      </span>
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>

        <section aria-label={t.noteTitle} className="min-w-0">
          {message ? (
            <p
              role={message.kind === 'error' ? 'alert' : 'status'}
              className={`mb-3 text-sm ${message.kind === 'error' ? 'text-destructive' : 'text-fg-muted'}`}
            >
              {message.text}
            </p>
          ) : null}
          {editing ? (
            <form onSubmit={save} className="flex flex-col gap-4">
              <div>
                <Label htmlFor="note-title">{t.noteTitle}</Label>
                <Input
                  id="note-title"
                  maxLength={200}
                  autoComplete="off"
                  placeholder={t.noteTitlePlaceholder}
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                />
              </div>
              <div>
                <Label htmlFor="note-body">{t.noteBody}</Label>
                <Textarea
                  id="note-body"
                  rows={12}
                  aria-describedby="note-body-hint"
                  className="font-mono text-[0.8125rem]"
                  value={form.body}
                  onChange={(e) => setForm({ ...form, body: e.target.value })}
                />
                <p id="note-body-hint" className="text-fg-muted mt-1 text-[0.8125rem]">
                  {t.noteBodyHint}
                </p>
              </div>
              <div className="grid gap-4 sm:grid-cols-[10rem_minmax(0,1fr)]">
                <div>
                  <Label htmlFor="note-language">{t.noteLanguage}</Label>
                  <Select
                    id="note-language"
                    value={form.language}
                    onChange={(e) =>
                      setForm({ ...form, language: e.target.value === 'en' ? 'en' : 'es' })
                    }
                  >
                    <option value="es">{t.languageEs}</option>
                    <option value="en">{t.languageEn}</option>
                  </Select>
                </div>
                <div>
                  <Label htmlFor="note-topics">{t.noteTopics}</Label>
                  <Input
                    id="note-topics"
                    autoComplete="off"
                    aria-describedby="note-topics-hint"
                    placeholder={t.noteTopicsPlaceholder}
                    value={form.topics}
                    onChange={(e) => setForm({ ...form, topics: e.target.value })}
                  />
                  <p id="note-topics-hint" className="text-fg-muted mt-1 text-[0.8125rem]">
                    {t.noteTopicsHint}
                  </p>
                  {topicChips.length > 0 ? (
                    <ul className="mt-2 flex flex-wrap gap-1.5" aria-hidden="true">
                      {topicChips.map((topic) => (
                        <li
                          key={topic}
                          className="bg-surface-2 text-fg-muted rounded-full px-2 py-0.5 text-xs"
                        >
                          {topic}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <Button type="submit" disabled={busy}>
                  {busy ? t.noteSaving : t.noteSave}
                </Button>
                <Button type="button" variant="ghost" onClick={close}>
                  {t.noteCancel}
                </Button>
              </div>
            </form>
          ) : null}
        </section>
      </div>
    </div>
  );
}
