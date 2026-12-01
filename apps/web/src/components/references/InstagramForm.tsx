// SPDX-License-Identifier: AGPL-3.0-or-later
// E100a · «Enlace de Instagram» tab of the add dialog: paste the post link, type who made it, add
// tags, project, shot and notes. Saving sends only that text (POST /v1/references/instagram); the
// author is never looked up and Instagram is not contacted.
import { Bookmark, CircleCheck, Link as LinkIcon } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { cleanHandle, parseInstagramUrl, saveErrorKey } from '../../lib/instagram.ts';
import { type ProjectRef, parseTagInput, referencesClient } from '../../lib/references.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export function InstagramForm({
  copy: t,
  errors,
  projects,
  onCancel,
  onSaved,
}: {
  copy: Messages['references'];
  errors: Messages['errors'];
  projects: ProjectRef[];
  onCancel: () => void;
  /** `existing` is true when the post was already in the library (only its tags were added). */
  onSaved: (existing: boolean) => Promise<void>;
}) {
  const c = t.instagram;
  const [url, setUrl] = useState('');
  const [author, setAuthor] = useState('');
  const [tags, setTags] = useState('');
  const [project, setProject] = useState('');
  const [shot, setShot] = useState('');
  const [notes, setNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const link = parseInstagramUrl(url);
  const typed = url.trim() !== '';
  // The author is only the person's own words: a typed handle that is not one is flagged, not guessed.
  const badAuthor = author.trim() !== '' && cleanHandle(author) === null;
  const handle = cleanHandle(author) ?? link?.author ?? null;

  async function submit(e: { preventDefault: () => void }) {
    e.preventDefault();
    if (!link || badAuthor) return;
    setBusy(true);
    setError(null);
    try {
      const out = await referencesClient(browserApi()).saveInstagram({
        url: link.url,
        ...(handle ? { author: handle } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
        ...(project ? { project } : {}),
        ...(project && shot.trim() ? { shot: shot.trim() } : {}),
        tags: parseTagInput(tags),
      });
      await onSaved(!out.created);
    } catch (err) {
      const key = err instanceof ApiError ? saveErrorKey(err.code) : null;
      setError(
        err instanceof ApiError && err.status === 403
          ? t.noWrite
          : key
            ? c.invalidLink
            : `${c.saveFailed} ${err instanceof ApiError ? (errors[err.kind] ?? '') : ''}`.trim(),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="mt-4 flex flex-col gap-4">
      <div>
        <Label htmlFor="ig-url">{c.linkLabel}</Label>
        <div className="relative">
          <LinkIcon
            className="text-fg-muted pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
            aria-hidden="true"
          />
          <Input
            id="ig-url"
            inputMode="url"
            required
            autoComplete="off"
            spellCheck={false}
            placeholder={c.linkPlaceholder}
            value={url}
            aria-invalid={typed && !link}
            aria-describedby="ig-url-state"
            onChange={(e) => setUrl(e.target.value)}
            className="data-mono pl-9"
          />
        </div>
        <div id="ig-url-state" aria-live="polite">
          {link ? (
            <div className="border-accent bg-accent-soft mt-3 flex gap-3 rounded-md border p-3">
              <CircleCheck className="text-accent mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div>
                <p className="text-sm font-medium">{c.detectedTitle}</p>
                <p className="text-fg-muted mt-0.5 text-xs leading-snug">{c.detectedBody}</p>
              </div>
            </div>
          ) : typed ? (
            <p className="text-destructive mt-2 text-sm">{c.invalidLink}</p>
          ) : null}
        </div>
      </div>
      <div>
        <Label htmlFor="ig-author">{c.authorLabel}</Label>
        <Input
          id="ig-author"
          autoComplete="off"
          spellCheck={false}
          maxLength={100}
          placeholder={link?.author ? `@${link.author}` : c.authorPlaceholder}
          value={author}
          aria-invalid={badAuthor}
          onChange={(e) => setAuthor(e.target.value)}
        />
        <p className="text-fg-muted mt-1.5 text-xs">{c.authorHint}</p>
      </div>
      <div>
        <Label htmlFor="ig-tags">{t.addTags}</Label>
        <Input id="ig-tags" value={tags} onChange={(e) => setTags(e.target.value)} />
      </div>
      {projects.length > 0 ? (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label htmlFor="ig-project">{c.projectLabel}</Label>
            <Select
              id="ig-project"
              value={project}
              onChange={(e) => {
                setProject(e.target.value);
                if (!e.target.value) setShot('');
              }}
            >
              <option value="">{c.noProject}</option>
              {projects.map((p) => (
                <option key={p.slug} value={p.slug}>
                  {p.title}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <Label htmlFor="ig-shot">{c.shotLabel}</Label>
            <Input
              id="ig-shot"
              value={shot}
              maxLength={12}
              disabled={!project}
              placeholder={c.shotPlaceholder}
              onChange={(e) => setShot(e.target.value)}
            />
          </div>
        </div>
      ) : null}
      <div>
        <Label htmlFor="ig-notes">{c.notesLabel}</Label>
        <Textarea
          id="ig-notes"
          rows={3}
          maxLength={5000}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
      </div>
      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t.cancel}
        </Button>
        <Button type="submit" disabled={busy || !link || badAuthor}>
          <Bookmark aria-hidden="true" />
          {busy ? c.saving : c.save}
        </Button>
      </div>
    </form>
  );
}
