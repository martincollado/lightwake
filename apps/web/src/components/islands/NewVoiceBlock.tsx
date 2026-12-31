// SPDX-License-Identifier: AGPL-3.0-or-later
// «New voice block»: its text and, if wanted, who wrote it. No narrator is asked: the project's
// voices it (ADR-058), and a block that differs gets its own on the sound page.
import { Plus } from 'lucide-react';
import { useId, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { nextBlockCode } from '../../lib/narratorVoice.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';

export default function NewVoiceBlock({
  slug,
  codes,
  copy,
}: {
  slug: string;
  /** The codes in use when the page was read. */
  codes: string[];
  copy: Pick<Messages, 'narrator' | 'common'>;
}) {
  const t = copy.narrator.newBlock;
  const id = useId();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [author, setAuthor] = useState('');
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const next = nextBlockCode(codes.map((code) => ({ code })));

  async function create(event: React.FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    setFailed(false);
    try {
      // Read again just before writing: the write is by code, so a code someone took meanwhile
      // would have its text overwritten.
      const code = nextBlockCode((await browserApi().project(slug)).voice_blocks);
      const writer = author.trim();
      await browserApi().putVoiceBlocks(slug, [
        { code, text: text.trim(), ...(writer ? { author: writer } : {}) },
      ]);
      window.location.hash = code;
      window.location.reload();
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }

  const field =
    'border-control-border bg-bg focus-visible:ring-accent w-full rounded-md border p-3 text-base outline-none focus-visible:ring-2 md:text-sm';

  return (
    <>
      <Button onClick={() => setOpen(true)}>
        <Plus aria-hidden="true" />
        {t.open}
      </Button>
      <Dialog open={open} onOpenChange={(value) => !busy && setOpen(value)}>
        <DialogContent closeLabel={copy.common.close} className="max-w-lg">
          <DialogTitle>{t.title}</DialogTitle>
          <DialogDescription className="text-fg-muted text-sm">
            {fmt(t.help, { code: next })}
          </DialogDescription>
          <form onSubmit={create} className="grid gap-3">
            <label htmlFor={`${id}-text`} className="text-sm font-medium">
              {t.text}
            </label>
            <textarea
              id={`${id}-text`}
              required
              rows={4}
              value={text}
              readOnly={busy}
              onChange={(e) => setText(e.target.value)}
              className={field}
            />
            <label htmlFor={`${id}-author`} className="text-sm font-medium">
              {t.author}
            </label>
            <input
              id={`${id}-author`}
              value={author}
              readOnly={busy}
              maxLength={200}
              onChange={(e) => setAuthor(e.target.value)}
              className={`${field} min-h-11 py-2`}
            />
            {failed ? (
              <p role="alert" className="text-destructive text-sm">
                {t.failed}
              </p>
            ) : null}
            <div className="flex flex-wrap justify-end gap-2">
              <Button type="button" variant="ghost" disabled={busy} onClick={() => setOpen(false)}>
                {t.cancel}
              </Button>
              <Button type="submit" disabled={busy || !text.trim()}>
                {busy ? t.creating : t.create}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}
