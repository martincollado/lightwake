// SPDX-License-Identifier: AGPL-3.0-or-later
// §9.4 · «Compartir con el cliente»: create an expiring read-only link, list them, revoke, and
// read what the client marked (favourites and comments). The clear link is shown once, right after
// creating it, and built from this browser's origin.
import { Check, Copy, Heart, Link2, Loader, MessageSquare } from 'lucide-react';
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import {
  createShare,
  DEFAULT_EXPIRY,
  type DeliveryCopy,
  EXPIRY_CHOICES,
  listShares,
  newestFirst,
  revokeShare,
  type ShareCreated,
  type ShareFeedbackRow,
  type ShareRow,
  shareFeedback,
  shareLink,
} from '../../lib/delivery.ts';
import { formatDate, formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select } from '../ui/input.tsx';

const TONE: Record<ShareRow['status'], string> = {
  active: 'text-ok',
  expired: 'text-fg-muted',
  revoked: 'text-destructive',
};

export default function ClientSharePanel({
  slug,
  locale,
  initialRows,
  isPrivate,
  canManage,
  copy,
}: {
  slug: string;
  locale: Locale;
  initialRows: ShareRow[];
  isPrivate: boolean;
  canManage: boolean;
  copy: DeliveryCopy;
}) {
  const t = copy.share;
  const [rows, setRows] = useState(initialRows);
  const [label, setLabel] = useState('');
  const [days, setDays] = useState<number>(DEFAULT_EXPIRY);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [fresh, setFresh] = useState<{ link: string; label: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<ShareFeedbackRow[] | null>(null);
  const [feedbackError, setFeedbackError] = useState(false);

  const disabled = !canManage || isPrivate;

  async function refresh() {
    try {
      setRows(await listShares(browserApi(), slug));
    } catch {
      setMessage({ tone: 'error', text: copy.refreshFailed });
    }
  }

  async function create() {
    setBusy(true);
    setMessage(null);
    try {
      const created: ShareCreated = await createShare(browserApi(), slug, {
        label: label.trim(),
        expires_in_days: days,
      });
      setFresh({ link: shareLink(window.location.origin, created.token), label: created.label });
      setCopied(false);
      setLabel('');
      await refresh();
    } catch {
      setMessage({ tone: 'error', text: t.createFailed });
    } finally {
      setBusy(false);
    }
  }

  async function copyLink() {
    if (!fresh) return;
    try {
      await navigator.clipboard.writeText(fresh.link);
      setCopied(true);
    } catch {
      // The field is selectable: copying by hand still works.
    }
  }

  async function revoke(row: ShareRow) {
    if (!window.confirm(t.revokeConfirm)) return;
    try {
      await revokeShare(browserApi(), slug, row.id);
      await refresh();
    } catch {
      setMessage({ tone: 'error', text: t.revokeFailed });
    }
  }

  async function toggleSelection(row: ShareRow) {
    if (open === row.id) {
      setOpen(null);
      return;
    }
    setOpen(row.id);
    setFeedback(null);
    setFeedbackError(false);
    try {
      setFeedback(await shareFeedback(browserApi(), slug, row.id));
    } catch {
      setFeedbackError(true);
    }
  }

  return (
    <section className="border-border bg-surface flex flex-col gap-5 rounded-lg border p-5">
      <header>
        <h2 className="font-display text-xl">{t.title}</h2>
        <p className="text-fg-muted mt-1 max-w-prose text-sm">{t.body}</p>
      </header>

      {isPrivate ? <p className="text-warn text-sm">{copy.privateProject}</p> : null}

      <div className="grid items-end gap-3 @xl:grid-cols-[minmax(0,1fr)_10rem_auto] @3xl:grid-cols-[minmax(0,1fr)_10rem] @6xl:grid-cols-[minmax(0,1fr)_10rem_auto]">
        <div>
          <Label htmlFor="share-label">{t.label}</Label>
          <Input
            id="share-label"
            value={label}
            maxLength={120}
            placeholder={t.labelPlaceholder}
            disabled={disabled}
            onChange={(event) => setLabel(event.target.value)}
          />
        </div>
        <div>
          <Label htmlFor="share-days">{t.expiry}</Label>
          <Select
            id="share-days"
            value={days}
            disabled={disabled}
            onChange={(event) => setDays(Number(event.target.value))}
          >
            {EXPIRY_CHOICES.map((n) => (
              <option key={n} value={n}>
                {plural(locale, t.days, n)}
              </option>
            ))}
          </Select>
        </div>
        <Button onClick={create} disabled={disabled || busy}>
          {busy ? (
            <Loader className="animate-spin" aria-hidden="true" />
          ) : (
            <Link2 aria-hidden="true" />
          )}
          {busy ? t.creating : t.create}
        </Button>
      </div>
      <p aria-live="polite" className="-mt-3 text-sm">
        {message ? (
          <span className={message.tone === 'ok' ? 'text-ok' : 'text-destructive'}>
            {message.text}
          </span>
        ) : null}
      </p>

      {fresh ? (
        <div role="status" className="border-accent bg-accent-soft rounded-md border p-4">
          <h3 className="font-medium">
            {t.newTitle}
            {fresh.label ? ` · ${fresh.label}` : ''}
          </h3>
          <p className="text-fg-muted mt-0.5 text-sm">{t.newNote}</p>
          <div className="mt-2 flex gap-2">
            <Input
              readOnly
              className="min-w-0"
              value={fresh.link}
              aria-label={t.newTitle}
              onFocus={(event) => event.currentTarget.select()}
            />
            <Button variant="outline" onClick={copyLink}>
              {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
              {copied ? t.copied : t.copy}
            </Button>
          </div>
        </div>
      ) : null}

      <div>
        <h3 className="font-display text-lg">{t.listTitle}</h3>
        {rows.length === 0 ? (
          <p className="text-fg-muted mt-2 text-sm">{t.listEmpty}</p>
        ) : (
          <ul className="divide-border mt-2 divide-y">
            {newestFirst(rows).map((row) => (
              <li key={row.id} className="py-3">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span className="font-medium">{row.label || t.unnamed}</span>
                  <span className={`text-sm ${TONE[row.status]}`}>{t[row.status]}</span>
                  <span className="text-fg-muted text-sm">
                    {fmt(row.status === 'expired' ? t.expiredOn : t.expiresOn, {
                      date: formatDate(locale, row.expires_at),
                    })}
                  </span>
                  <span className="text-fg-muted text-sm">
                    {row.last_viewed_at
                      ? fmt(t.lastViewed, { date: formatDateTime(locale, row.last_viewed_at) })
                      : t.neverViewed}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-3">
                  <span className="flex items-center gap-1 text-sm">
                    <Heart className="size-4" aria-hidden="true" />
                    {plural(locale, t.favorites, row.favorites)}
                  </span>
                  <span className="flex items-center gap-1 text-sm">
                    <MessageSquare className="size-4" aria-hidden="true" />
                    {plural(locale, t.comments, row.comments)}
                  </span>
                  <span className="ml-auto flex gap-2">
                    <Button variant="ghost" size="sm" onClick={() => toggleSelection(row)}>
                      {open === row.id ? t.hideSelection : t.selection}
                    </Button>
                    {row.status === 'active' && canManage ? (
                      <Button variant="destructive" size="sm" onClick={() => revoke(row)}>
                        {t.revoke}
                      </Button>
                    ) : null}
                  </span>
                </div>
                {open === row.id ? (
                  <div className="bg-surface-2 mt-3 rounded-md p-3">
                    {feedbackError ? (
                      <p className="text-destructive text-sm">{t.selectionFailed}</p>
                    ) : feedback === null ? (
                      <Loader className="size-4 animate-spin" aria-hidden="true" />
                    ) : feedback.length === 0 ? (
                      <p className="text-fg-muted text-sm">{t.selectionEmpty}</p>
                    ) : (
                      <ul className="grid gap-2">
                        {feedback.map((item) => (
                          <li key={item.code} className="text-sm">
                            <span className="font-medium">{item.code}</span>
                            {item.favorite ? (
                              <Heart
                                className="text-accent mx-1.5 inline size-4 fill-current"
                                aria-label={t.favorite}
                              />
                            ) : null}
                            <span className="text-fg-muted"> {item.what}</span>
                            {item.comment ? (
                              <p className="mt-0.5 whitespace-pre-wrap">«{item.comment}»</p>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
