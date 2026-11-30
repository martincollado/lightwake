// SPDX-License-Identifier: AGPL-3.0-or-later
// The chat history of one project and specialist: resume a chat, rename it, delete it (with a
// confirmation). It takes the transcript's place while open and nothing here sends a message.
import { ArrowLeft, Pencil, Trash2 } from 'lucide-react';
import { type KeyboardEvent, useState } from 'react';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import type { ThreadSummary } from './assistantModel.ts';
import { assistant } from './assistantStore.ts';

type Copy = Messages['assistant'];

const ICON_BUTTON =
  'text-fg-muted hover:text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex size-8 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none disabled:opacity-40';

function when(value: string | null, locale: Locale): string {
  if (!value) return '';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? ''
    : new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

function Row({
  thread,
  current,
  copy,
  locale,
  onDelete,
}: {
  thread: ThreadSummary;
  current: boolean;
  copy: Copy;
  locale: Locale;
  onDelete: (thread: ThreadSummary) => void;
}) {
  const t = copy.chat.history;
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(thread.title);
  const shown = thread.title || copy.chat.header.untitled;

  async function save() {
    if (!title.trim()) return;
    if (title.trim() !== thread.title) await assistant.renameThread(thread.id, title);
    setRenaming(false);
  }
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') {
      event.stopPropagation();
      setRenaming(false);
      setTitle(thread.title);
    } else if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void save();
    }
  };

  if (renaming) {
    return (
      <li className="border-border flex items-center gap-1.5 rounded-md border p-2">
        <input
          // biome-ignore lint/a11y/noAutofocus: the user just asked to rename this chat
          autoFocus
          value={title}
          maxLength={80}
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label={t.renameLabel}
          className="border-control-border text-fg focus-visible:ring-accent h-8 min-w-0 flex-1 rounded-md border bg-transparent px-2 text-sm focus-visible:ring-2 focus-visible:outline-none"
        />
        <Button type="button" size="sm" variant="outline" onClick={() => void save()}>
          {t.save}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => {
            setRenaming(false);
            setTitle(thread.title);
          }}
        >
          {t.cancel}
        </Button>
      </li>
    );
  }

  return (
    <li
      className={cn(
        'border-border flex items-start gap-1 rounded-md border',
        current && 'bg-accent-soft/50 border-accent',
      )}
    >
      <button
        type="button"
        onClick={() => void assistant.openThread(thread.id)}
        aria-label={fmt(t.resume, { title: shown })}
        aria-current={current ? 'true' : undefined}
        className="hover:bg-surface-2 focus-visible:ring-accent min-w-0 flex-1 rounded-md p-2 text-left focus-visible:ring-2 focus-visible:outline-none"
      >
        <span className="block truncate text-sm font-medium">{shown}</span>
        {thread.preview ? (
          <span className="text-fg-muted block truncate text-xs">{thread.preview}</span>
        ) : null}
        <span className="data-mono text-fg-muted mt-0.5 block text-[0.625rem] uppercase tracking-[1px]">
          {current ? `${t.current} · ` : ''}
          {plural(locale, t.messages, thread.messageCount)}
          {when(thread.updatedAt, locale) ? ` · ${when(thread.updatedAt, locale)}` : ''}
        </span>
      </button>
      <div className="flex shrink-0 items-center pt-1 pr-1">
        <button
          type="button"
          className={ICON_BUTTON}
          aria-label={`${t.rename}: ${shown}`}
          onClick={() => setRenaming(true)}
        >
          <Pencil aria-hidden="true" className="size-3.5" />
        </button>
        <button
          type="button"
          className={ICON_BUTTON}
          aria-label={`${t.delete}: ${shown}`}
          onClick={() => onDelete(thread)}
        >
          <Trash2 aria-hidden="true" className="size-3.5" />
        </button>
      </div>
    </li>
  );
}

export function ThreadHistory({
  threads,
  loaded,
  currentId,
  specialistName,
  copy,
  locale,
}: {
  threads: ThreadSummary[];
  loaded: boolean;
  currentId: string | null;
  specialistName: string;
  copy: Copy;
  locale: Locale;
}) {
  const t = copy.chat.history;
  const [pending, setPending] = useState<ThreadSummary | null>(null);
  const [deleting, setDeleting] = useState(false);

  async function confirm() {
    if (!pending) return;
    setDeleting(true);
    await assistant.deleteThread(pending.id);
    setDeleting(false);
    setPending(null);
  }

  return (
    <section aria-label={fmt(t.title, { name: specialistName })} className="space-y-3">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => assistant.setHistoryOpen(false)}
          aria-label={t.back}
          title={t.back}
          className={ICON_BUTTON}
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
        </button>
        <h3 className="label-mono m-0 text-[0.6875rem] font-normal">
          {'// '}
          {fmt(t.title, { name: specialistName })}
        </h3>
      </div>
      {!loaded ? (
        <p role="status" className="text-fg-muted m-0 text-sm">
          {t.loading}
        </p>
      ) : threads.length === 0 ? (
        <p className="text-fg-muted m-0 text-sm">{t.empty}</p>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
          {threads.map((thread) => (
            <Row
              key={thread.id}
              thread={thread}
              current={thread.id === currentId}
              copy={copy}
              locale={locale}
              onDelete={setPending}
            />
          ))}
        </ul>
      )}
      <Dialog open={pending !== null} onOpenChange={(open) => !open && setPending(null)}>
        <DialogContent closeLabel={t.cancel}>
          <DialogTitle>{t.deleteTitle}</DialogTitle>
          <DialogDescription>{t.deleteBody}</DialogDescription>
          {pending ? (
            <p className="m-0 mt-3 truncate text-sm font-medium">
              {pending.title || copy.chat.header.untitled}
            </p>
          ) : null}
          <div className="mt-5 flex justify-end gap-2">
            <DialogClose asChild>
              <Button type="button" variant="ghost">
                {t.cancel}
              </Button>
            </DialogClose>
            <Button
              type="button"
              variant="destructive"
              disabled={deleting}
              onClick={() => void confirm()}
            >
              {t.deleteConfirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
