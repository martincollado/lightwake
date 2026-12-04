// SPDX-License-Identifier: AGPL-3.0-or-later
// F5b · «Claves para otros productos» (Ajustes → Integraciones, owner only): create a space key
// (the clear key is shown once, in the page, with a copy button), list them with the month's quota
// and revoke with an in-row confirmation. Designed in lightwake.pen (E99a, E99b).
import {
  Check,
  CircleAlert,
  CircleCheck,
  CircleMinus,
  Copy,
  KeyRound,
  Plus,
  Trash2,
  TriangleAlert,
} from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { type FormatLocale, formatDateTime, formatDay } from '../../lib/format.ts';
import { fmt, type Messages, plural } from '../../lib/i18n/index.ts';
import type { SpaceKeyCreated, SpaceKeyInfo } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

export type SpaceKeysCopy = Pick<Messages, 'spaceKeys' | 'errors'>;

const COLS = '@lg:grid-cols-[minmax(0,1fr)_8rem_7rem_8rem_6.5rem]';
const DEFAULT_QUOTA = 30;

export default function SpaceKeys({
  initial,
  locale,
  copy,
}: {
  initial: SpaceKeyInfo[];
  locale: FormatLocale;
  copy: SpaceKeysCopy;
}) {
  const t = copy.spaceKeys;
  const [keys, setKeys] = useState(initial);
  const [name, setName] = useState('');
  const [quota, setQuota] = useState(String(DEFAULT_QUOTA));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ tooMany: boolean; text: string } | null>(null);
  const [fresh, setFresh] = useState<SpaceKeyCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [asking, setAsking] = useState<string | null>(null);

  const fail = (cause: unknown) => {
    const kind = cause instanceof ApiError ? cause.kind : 'unknown';
    setError(
      kind === 'validation'
        ? { tooMany: true, text: t.tooMany }
        : { tooMany: false, text: copy.errors[kind] },
    );
  };

  async function create(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const made = await browserApi().createSpaceKey(
        name.trim(),
        Math.min(1000, Math.max(1, Number.parseInt(quota, 10) || DEFAULT_QUOTA)),
      );
      setFresh(made);
      setName('');
      setKeys(await browserApi().spaceKeys());
    } catch (cause) {
      fail(cause);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(key: SpaceKeyInfo) {
    setError(null);
    try {
      await browserApi().revokeSpaceKey(key.id);
      setKeys((cur) => cur.filter((row) => row.id !== key.id));
      setAsking(null);
    } catch (cause) {
      fail(cause);
    }
  }

  return (
    <section aria-labelledby="space-keys" className="@container mt-8 flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <h2 id="space-keys" className="font-display text-lg font-semibold">
          {t.title}
        </h2>
        <p className="text-fg-muted text-sm leading-relaxed">{t.intro}</p>
      </div>

      {fresh ? (
        <div className="border-accent bg-surface rounded-lg border-2 p-5">
          <p role="status" className="flex items-center gap-2.5 text-sm font-medium">
            <CircleCheck className="text-ok size-4" aria-hidden="true" />
            {fmt(t.freshTitle, { name: fresh.name })}
          </p>
          <p className="text-fg-muted mt-3 text-sm">{t.freshBody}</p>
          <div className="mt-2 flex flex-col gap-2 @lg:flex-row">
            <Input
              readOnly
              aria-label={t.keyField}
              value={fresh.key}
              onFocus={(event) => event.currentTarget.select()}
              className="data-mono bg-surface-2 h-11 min-w-0 flex-1"
            />
            <Button
              type="button"
              variant="outline"
              className="h-11"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(fresh.key);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1800);
                } catch {
                  // Clipboard blocked: the key is selectable on screen.
                }
              }}
            >
              {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
              {copied ? t.copied : t.copyKey}
            </Button>
          </div>
          <div className="mt-3 flex justify-end">
            <Button type="button" variant="outline" className="h-11" onClick={() => setFresh(null)}>
              <Check aria-hidden="true" />
              {t.done}
            </Button>
          </div>
        </div>
      ) : null}

      <div className="border-border bg-surface rounded-lg border p-5">
        <h3 className="font-display text-base font-semibold">{t.createTitle}</h3>
        <form onSubmit={create} className="mt-3 flex flex-col gap-3 @lg:flex-row @lg:items-end">
          <div className="min-w-0 flex-1">
            <Label
              htmlFor="space-key-name"
              className="normal-case tracking-normal text-sm font-normal text-fg-muted"
            >
              {t.name}
            </Label>
            <Input
              id="space-key-name"
              maxLength={80}
              autoComplete="off"
              placeholder={t.namePlaceholder}
              className="h-11"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          <div className="@lg:w-44">
            <Label
              htmlFor="space-key-quota"
              className="normal-case tracking-normal text-sm font-normal text-fg-muted"
            >
              {t.quota}
            </Label>
            <Input
              id="space-key-quota"
              type="number"
              inputMode="numeric"
              min={1}
              max={1000}
              className="h-11"
              value={quota}
              onChange={(event) => setQuota(event.target.value)}
            />
          </div>
          <Button type="submit" className="h-11" disabled={busy || name.trim() === ''}>
            <Plus aria-hidden="true" />
            {t.create}
          </Button>
        </form>
        {error ? (
          <div
            role="alert"
            className={
              error.tooMany
                ? 'border-warn text-warn mt-3 flex items-start gap-2.5 rounded-md border p-3 text-sm'
                : 'text-destructive mt-3 flex items-start gap-2.5 text-sm'
            }
          >
            <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <p>
              {error.tooMany ? (
                <strong className="block font-medium">{t.tooManyTitle}</strong>
              ) : null}
              {error.text}
            </p>
          </div>
        ) : null}
      </div>

      {keys.length === 0 ? (
        <div className="border-border bg-surface flex items-center gap-3 rounded-lg border border-dashed p-5">
          <KeyRound className="text-fg-muted size-5 shrink-0" aria-hidden="true" />
          <div>
            <p className="text-sm font-medium">{t.emptyTitle}</p>
            <p className="text-fg-muted text-sm">{t.emptyBody}</p>
          </div>
        </div>
      ) : (
        <div className="border-border bg-surface overflow-hidden rounded-lg border">
          <div className="flex items-center justify-between gap-3 px-5 py-4">
            <h3 className="font-display text-base font-semibold">{t.listTitle}</h3>
            <p className="text-fg-muted text-sm">{plural(locale, t.activeCount, keys.length)}</p>
          </div>
          <div
            aria-hidden="true"
            className={`bg-surface-2 text-fg-muted hidden gap-x-2 px-5 py-2.5 text-sm @lg:grid ${COLS}`}
          >
            <span>{t.colName}</span>
            <span>{t.colPrefix}</span>
            <span>{t.colQuota}</span>
            <span>{t.colLastUsed}</span>
            <span />
          </div>
          <ul className="divide-border divide-y">
            {keys.map((key) => {
              const UseIcon = key.last_used_at ? CircleCheck : CircleMinus;
              return (
                <li key={key.id}>
                  <div
                    className={`grid grid-cols-1 items-center gap-x-2 gap-y-1.5 px-5 py-3 ${COLS}`}
                  >
                    <p className="flex min-w-0 items-center gap-2.5 text-sm font-medium">
                      <KeyRound className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
                      <span className="truncate" title={key.name}>
                        {key.name}
                      </span>
                    </p>
                    <p className="data-mono text-fg-muted truncate text-xs">
                      <span className="sr-only">{t.colPrefix}: </span>
                      {key.prefix}…
                    </p>
                    <p
                      className="text-fg-muted text-sm whitespace-nowrap"
                      title={fmt(t.resetsOn, {
                        date: formatDay(locale, key.quota.resets_at.slice(0, 10)),
                      })}
                    >
                      <span className="sr-only">{t.colQuota}: </span>
                      {fmt(t.quotaOf, { used: key.quota.used, limit: key.quota.monthly })}
                    </p>
                    <p className="flex items-center gap-2 text-sm whitespace-nowrap">
                      <UseIcon
                        className={key.last_used_at ? 'text-ok size-4' : 'text-fg-muted size-4'}
                        aria-hidden="true"
                      />
                      <span className="sr-only">{t.colLastUsed}: </span>
                      {key.last_used_at ? formatDateTime(locale, key.last_used_at) : t.neverUsed}
                    </p>
                    <Button
                      type="button"
                      variant="destructive"
                      className="h-11 @lg:h-9"
                      aria-label={fmt(t.revokeLabel, { name: key.name })}
                      aria-expanded={asking === key.id}
                      onClick={() => setAsking(key.id)}
                    >
                      <Trash2 aria-hidden="true" />
                      {t.revoke}
                    </Button>
                  </div>
                  {asking === key.id ? (
                    <div className="bg-surface-2 flex flex-col gap-3 px-5 py-3 @lg:flex-row @lg:items-center @lg:justify-between">
                      <p role="alert" className="text-destructive flex items-start gap-2.5 text-sm">
                        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                        {fmt(t.revokeConfirm, { name: key.name })}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          variant="ghost"
                          className="h-11 @lg:h-9"
                          onClick={() => setAsking(null)}
                        >
                          {t.cancel}
                        </Button>
                        <Button
                          type="button"
                          variant="destructive"
                          className="h-11 @lg:h-9"
                          onClick={() => void revoke(key)}
                        >
                          <Trash2 aria-hidden="true" />
                          {t.revokeKey}
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}
