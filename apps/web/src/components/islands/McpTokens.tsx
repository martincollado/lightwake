// SPDX-License-Identifier: AGPL-3.0-or-later
// E20 · MCP tokens of the signed-in person: create (the clear token is shown once, in the page,
// with a copy button), list (prefix, created, last used), revoke with an in-row confirmation.
// `McpConnectCard` is the side card: how to connect Claude Code.
import {
  Check,
  CircleAlert,
  CircleCheck,
  CircleMinus,
  Copy,
  Plug,
  Plus,
  SquareTerminal,
  Trash2,
  TriangleAlert,
} from 'lucide-react';
import { useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { type FormatLocale, formatDateTime, formatDay } from '../../lib/format.ts';
import { fmt, type Messages, plural } from '../../lib/i18n/index.ts';
import { claudeCodeCommand, TOKEN_PLACEHOLDER } from '../../lib/settings.ts';
import { type TokenUse, tokenUse } from '../../lib/tokenUse.ts';
import type { McpTokenCreated, McpTokenInfo } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

export type McpTokensCopy = Pick<Messages, 'settings' | 'common' | 'errors'>;

function CopyButton({
  text,
  label,
  copy,
  className,
}: {
  text: string;
  label: string;
  copy: McpTokensCopy;
  className?: string;
}) {
  const [done, setDone] = useState(false);
  return (
    <Button
      type="button"
      variant="outline"
      className={className}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1800);
        } catch {
          // Clipboard blocked: the text is selectable on screen.
        }
      }}
    >
      {done ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      {done ? copy.settings.tokens.copied : label}
    </Button>
  );
}

/** Side card: the MCP address (with a copy button) and the command to run with a token. */
export function McpConnectCard({ mcpUrl, copy }: { mcpUrl: string; copy: McpTokensCopy }) {
  const t = copy.settings.tokens;
  return (
    <section className="border-border bg-surface rounded-lg border p-5">
      <h2 className="font-display flex items-center gap-2.5 text-base font-semibold">
        <Plug className="text-fg-muted size-4" aria-hidden="true" />
        {t.connectTitle}
      </h2>
      <p className="text-fg-muted mt-3 text-sm">{t.connectUrl}</p>
      <div className="mt-1.5 flex items-stretch gap-2">
        <p className="data-mono border-control-border min-w-0 flex-1 rounded-md border px-3 py-2 text-sm break-all select-all">
          {mcpUrl}
        </p>
        <CopyButton text={mcpUrl} label={t.copyUrl} copy={copy} className="h-auto min-h-11" />
      </div>
      <p className="text-fg-muted mt-4 text-sm">{t.connectBody}</p>
      <pre className="data-mono border-border bg-bg mt-2 overflow-x-auto rounded-md border p-3 text-xs whitespace-pre-wrap break-all">
        {claudeCodeCommand(mcpUrl, TOKEN_PLACEHOLDER)}
      </pre>
    </section>
  );
}

function useDescriber(copy: McpTokensCopy, locale: FormatLocale) {
  const t = copy.settings.tokens;
  return (use: TokenUse, iso: string | null): string => {
    switch (use.kind) {
      case 'never':
        return t.neverUsed;
      case 'yesterday':
        return t.usedYesterday;
      case 'old':
        return fmt(t.usedOn, { date: formatDateTime(locale, iso) });
      case 'recent': {
        const key =
          use.elapsed.unit === 'minutes'
            ? t.usedMinutes
            : use.elapsed.unit === 'hours'
              ? t.usedHours
              : t.usedDays;
        return fmt(key, { n: use.elapsed.n });
      }
    }
  };
}

const COLS = '@lg:grid-cols-[minmax(0,1fr)_5.5rem_5.5rem_5.5rem_5.5rem]';

export default function McpTokens({
  initial,
  locale,
  mcpUrl,
  copy,
}: {
  initial: McpTokenInfo[];
  locale: FormatLocale;
  mcpUrl: string;
  copy: McpTokensCopy;
}) {
  const t = copy.settings.tokens;
  const describeUse = useDescriber(copy, locale);
  const [tokens, setTokens] = useState(initial);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ tooMany: boolean; text: string } | null>(null);
  const [fresh, setFresh] = useState<McpTokenCreated | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const nameField = useRef<HTMLInputElement>(null);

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
      const made = await browserApi().createMcpToken(name.trim());
      setFresh(made);
      setName('');
      setTokens(await browserApi().mcpTokens());
    } catch (cause) {
      fail(cause);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(token: McpTokenInfo) {
    setError(null);
    try {
      await browserApi().revokeMcpToken(token.id);
      setTokens((cur) => cur.filter((row) => row.id !== token.id));
      setAsking(null);
    } catch (cause) {
      fail(cause);
    }
  }

  return (
    <div className="@container flex flex-col gap-5">
      {fresh ? (
        <section aria-labelledby="token-fresh" className="flex flex-col gap-2.5">
          <h2 id="token-fresh" className="font-display text-base font-semibold">
            {t.freshHeading}
          </h2>
          <div className="border-accent bg-surface rounded-lg border-2 p-5">
            <p role="status" className="flex items-center gap-2.5 text-sm font-medium">
              <CircleCheck className="text-ok size-4" aria-hidden="true" />
              {fmt(t.freshTitle, { name: fresh.name })}
            </p>
            <p className="text-fg-muted mt-3 text-sm">{t.createdBody}</p>
            <div className="mt-2 flex flex-col gap-2 @lg:flex-row">
              <Input
                readOnly
                aria-label={t.tokenField}
                value={fresh.token}
                onFocus={(event) => event.currentTarget.select()}
                className="data-mono bg-surface-2 h-11 min-w-0 flex-1"
              />
              <CopyButton text={fresh.token} label={t.copyToken} copy={copy} className="h-11" />
            </div>
            <p className="text-fg-muted mt-4 text-sm">{t.connectBody}</p>
            <pre className="data-mono border-border bg-bg mt-2 overflow-x-auto rounded-md border p-3 text-xs whitespace-pre-wrap break-all">
              {claudeCodeCommand(mcpUrl, fresh.token)}
            </pre>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
              <CopyButton
                text={claudeCodeCommand(mcpUrl, fresh.token)}
                label={t.copyCommand}
                copy={copy}
                className="h-11"
              />
              <Button
                type="button"
                variant="outline"
                className="h-11"
                onClick={() => setFresh(null)}
              >
                <Check aria-hidden="true" />
                {t.done}
              </Button>
            </div>
          </div>
        </section>
      ) : null}

      <section className="border-border bg-surface rounded-lg border p-5">
        <h2 className="font-display text-base font-semibold">{t.createCardTitle}</h2>
        <form onSubmit={create} className="mt-3 flex flex-col gap-3 @lg:flex-row @lg:items-end">
          <div className="min-w-0 flex-1">
            <Label
              htmlFor="token-name"
              className="normal-case tracking-normal text-sm font-normal text-fg-muted"
            >
              {t.name}
            </Label>
            <Input
              id="token-name"
              ref={nameField}
              maxLength={80}
              autoComplete="off"
              placeholder={t.namePlaceholder}
              className="h-11"
              value={name}
              onChange={(event) => setName(event.target.value)}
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
      </section>

      {tokens.length === 0 ? (
        <div className="border-border bg-surface flex flex-col gap-4 rounded-lg border border-dashed p-5 @lg:flex-row @lg:items-center @lg:justify-between">
          <div className="flex items-center gap-3">
            <SquareTerminal className="text-fg-muted size-5 shrink-0" aria-hidden="true" />
            <div>
              <p className="text-sm font-medium">{t.emptyTitle}</p>
              <p className="text-fg-muted text-sm">{t.emptyBody}</p>
            </div>
          </div>
          <Button type="button" className="h-11" onClick={() => nameField.current?.focus()}>
            <Plus aria-hidden="true" />
            {t.create}
          </Button>
        </div>
      ) : (
        <section className="border-border bg-surface overflow-hidden rounded-lg border">
          <div className="flex items-center justify-between gap-3 px-5 py-4">
            <h2 className="font-display text-base font-semibold">{t.listTitle}</h2>
            <p className="text-fg-muted text-sm">{plural(locale, t.activeCount, tokens.length)}</p>
          </div>
          <div
            aria-hidden="true"
            className={`bg-surface-2 text-fg-muted hidden gap-x-2 px-5 py-2.5 text-sm @lg:grid ${COLS}`}
          >
            <span>{t.colName}</span>
            <span>{t.prefix}</span>
            <span>{t.created}</span>
            <span>{t.lastUsed}</span>
            <span />
          </div>
          <ul className="divide-border divide-y">
            {tokens.map((token) => {
              const use = tokenUse(token.last_used_at);
              const UseIcon = use.kind === 'never' ? CircleMinus : CircleCheck;
              return (
                <li key={token.id}>
                  <div
                    className={`grid grid-cols-1 items-center gap-x-2 gap-y-1.5 px-5 py-3 ${COLS}`}
                  >
                    <p className="flex min-w-0 items-center gap-2.5 text-sm font-medium">
                      <SquareTerminal
                        className="text-fg-muted size-4 shrink-0"
                        aria-hidden="true"
                      />
                      <span className="truncate" title={token.name}>
                        {token.name}
                      </span>
                    </p>
                    <p className="data-mono text-fg-muted truncate text-xs">
                      <span className="sr-only">{t.prefix}: </span>
                      {token.prefix}…
                    </p>
                    <p className="text-fg-muted text-sm whitespace-nowrap">
                      <span className="sr-only">{t.created}: </span>
                      {formatDay(locale, token.created_at.slice(0, 10))}
                    </p>
                    <p className="flex items-center gap-2 text-sm whitespace-nowrap">
                      <UseIcon
                        className={use.kind === 'never' ? 'text-fg-muted size-4' : 'text-ok size-4'}
                        aria-hidden="true"
                      />
                      <span className="sr-only">{t.lastUsed}: </span>
                      {describeUse(use, token.last_used_at)}
                    </p>
                    <Button
                      type="button"
                      variant="destructive"
                      className="h-11 @lg:h-9"
                      aria-label={fmt(t.revokeLabel, { name: token.name })}
                      aria-expanded={asking === token.id}
                      onClick={() => setAsking(token.id)}
                    >
                      <Trash2 aria-hidden="true" />
                      {t.revoke}
                    </Button>
                  </div>
                  {asking === token.id ? (
                    <div className="bg-surface-2 flex flex-col gap-3 px-5 py-3 @lg:flex-row @lg:items-center @lg:justify-between">
                      <p role="alert" className="text-destructive flex items-start gap-2.5 text-sm">
                        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                        {fmt(t.revokeConfirm, { name: token.name })}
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
                          onClick={() => void revoke(token)}
                        >
                          <Trash2 aria-hidden="true" />
                          {t.revokeToken}
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
