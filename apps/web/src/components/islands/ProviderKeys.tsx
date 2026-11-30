// SPDX-License-Identifier: AGPL-3.0-or-later
// E90 · AI keys of the workspace (ADR-024, ADR-033/040). One card per provider, and every action
// resolves in its own card, with no dialogs: test (the card says what happened), add or change
// (the field opens in the card and stays open on an error), remove (confirmed in the card, saying
// what stops working). What the instance manages (LiteLLM gateway or Vertex) has no key to put and
// says so; a self-hoster with workspace keys sees the key flow for every provider. Stored
// encrypted by the API, only the last four characters ever come back.
import {
  Activity,
  Check,
  CircleAlert,
  CircleCheck,
  Eye,
  EyeOff,
  FlaskConical,
  KeyRound,
  Loader,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  TriangleAlert,
  WifiOff,
} from 'lucide-react';
import { type ReactNode, useState } from 'react';
import {
  groupProviders,
  keyProblem,
  managedVia,
  missingKeys,
  modeOf,
  PROVIDERS,
  type ProviderId,
  primaryAddId,
  type TestState,
  testView,
} from '../../lib/aiKeys.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { FormatLocale } from '../../lib/format.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { BadgeTone } from '../../lib/statusBadge.ts';
import type { AiBackend, ProviderKeyInfo } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { StatusBadge } from '../StatusBadge.tsx';
import { Button } from '../ui/button.tsx';

/** `23 nov 2026`: the day the key was stored, no weekday. */
function savedOn(locale: FormatLocale, iso: string): string {
  return new Intl.DateTimeFormat(locale, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(iso));
}

export type ProviderKeysCopy = Pick<Messages, 'settings' | 'common' | 'errors'>;

const STRIP_TEXT: Record<BadgeTone, string> = {
  ok: 'text-ok',
  info: 'text-info',
  warn: 'text-warn',
  danger: 'text-destructive',
  neutral: 'text-fg-muted',
  busy: 'text-info',
};

/** A strip inside a card, under the header: what happened, in words and with a glyph. */
function Strip({
  tone,
  children,
  role,
}: {
  tone: BadgeTone;
  children: ReactNode;
  role?: 'alert' | 'status';
}) {
  const Glyph = tone === 'ok' ? CircleCheck : tone === 'warn' ? TriangleAlert : CircleAlert;
  return (
    <p
      role={role ?? (tone === 'danger' ? 'alert' : 'status')}
      className={cn(
        'bg-surface-2 flex items-start gap-2.5 px-5 py-3 text-[0.8125rem] leading-snug',
        STRIP_TEXT[tone],
      )}
    >
      <Glyph className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}

export default function ProviderKeys({
  initialKeys,
  configured,
  isOwner,
  networkEnabled,
  backend,
  locale,
  copy,
}: {
  /** Owner only: the keys with their ending; null for other members. */
  initialKeys: ProviderKeyInfo[] | null;
  /** Names of the providers with a key (every member). */
  configured: string[];
  isOwner: boolean;
  networkEnabled: boolean;
  /** Where AI runs: managed by the instance (gateway or Vertex), or with workspace keys. */
  backend: AiBackend | null;
  locale: FormatLocale;
  copy: ProviderKeysCopy;
}) {
  const t = copy.settings.keys;
  const [keys, setKeys] = useState<ProviderKeyInfo[]>(initialKeys ?? []);
  const [editing, setEditing] = useState<ProviderId | null>(null);
  const [removing, setRemoving] = useState<ProviderId | null>(null);
  const [value, setValue] = useState('');
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tests, setTests] = useState<Partial<Record<ProviderId, TestState>>>({});

  const keyOf = (id: string) => keys.find((k) => k.provider === id) ?? null;
  const has = (id: ProviderId) => (isOwner ? keyOf(id) !== null : configured.includes(id));
  const nameOf = (id: ProviderId) => t.providers[id].name;
  const groups = groupProviders(backend);
  const missing = missingKeys(backend, has);
  const primaryId = primaryAddId(missing, isOwner);
  const via = managedVia(backend);

  const close = () => {
    setEditing(null);
    setValue('');
    setVisible(false);
    setError(null);
  };

  async function save(id: ProviderId) {
    if (keyProblem(value)) {
      setError(t.tooShort);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const saved = await browserApi().setProviderKey(id, value.trim());
      setKeys((list) => [...list.filter((k) => k.provider !== id), saved]);
      close();
      setNotice(fmt(t.savedOk, { provider: nameOf(id) }));
      void test(id); // a fresh key is checked straight away
    } catch (cause) {
      const kind = cause instanceof ApiError ? cause.kind : 'unknown';
      setError(
        kind === 'validation' ? t.tooShort : (copy.errors[kind] ?? copy.settings.saveFailed),
      );
    } finally {
      setBusy(false);
    }
  }

  async function test(id: ProviderId) {
    setTests((all) => ({ ...all, [id]: 'testing' }));
    try {
      const { result } = await browserApi().testProviderKey(id);
      setTests((all) => ({ ...all, [id]: result }));
    } catch {
      setTests((all) => ({ ...all, [id]: 'unreachable' }));
    }
  }

  async function remove(id: ProviderId) {
    setBusy(true);
    try {
      await browserApi().removeProviderKey(id);
      setKeys((list) => list.filter((k) => k.provider !== id));
      setTests(({ [id]: _gone, ...rest }) => rest);
      setRemoving(null);
      setNotice(fmt(t.removedOk, { provider: nameOf(id) }));
    } catch (cause) {
      const kind = cause instanceof ApiError ? cause.kind : 'unknown';
      setNotice(copy.errors[kind] ?? copy.settings.saveFailed);
    } finally {
      setBusy(false);
    }
  }

  const openEditor = (id: ProviderId) => {
    setRemoving(null);
    setNotice(null);
    setValue('');
    setError(null);
    setEditing(id);
  };

  function card(id: ProviderId) {
    const meta = PROVIDERS.find((p) => p.id === id);
    const mode = modeOf(backend, id);
    const info = mode === 'keyed' ? keyOf(id) : null;
    const present = mode === 'keyed' && has(id);
    const isEditing = editing === id;
    const isRemoving = removing === id && info !== null;
    const state = tests[id];
    const view = state ? testView(state, mode === 'managed') : null;
    const names = t.providers[id];
    const testing = state === 'testing';

    // Badge: the state of the key, replaced by what a test just found.
    let badge: { tone: BadgeTone; glyph?: 'pause'; text: string };
    if (isRemoving) badge = { tone: 'ok', text: isOwner ? t.badge.saved : t.badge.configured };
    else if (view && !isEditing) badge = { tone: view.tone, text: t.badge[view.badge] };
    else if (mode === 'managed')
      badge = networkEnabled
        ? { tone: 'info', text: t.badge.managed }
        : { tone: 'neutral', glyph: 'pause', text: t.badge.paused };
    else if (mode === 'not_used') badge = { tone: 'neutral', text: t.badge.notUsed };
    else if (isEditing)
      badge = present
        ? { tone: 'warn', glyph: undefined, text: t.badge.changing }
        : { tone: 'warn', text: t.badge.adding };
    else if (present) badge = { tone: 'ok', text: isOwner ? t.badge.saved : t.badge.configured };
    else badge = { tone: 'warn', text: t.badge.none };

    const description =
      mode === 'not_used' && 'notUsed' in names ? (names.notUsed as string) : names.use;
    const border = isRemoving || (isEditing && error) ? 'danger' : isEditing ? 'accent' : 'default';

    // The footer's left text.
    let footText: ReactNode;
    if (mode === 'managed') {
      const base =
        via === 'litellm'
          ? t.managedLitellm
          : fmt(t.managedVertex, {
              project: backend?.vertex?.project ?? '',
              location: backend?.vertex?.location ?? '',
            });
      footText = networkEnabled ? base : `${base} · ${t.pausedSuffix}`;
    } else if (mode === 'not_used') footText = t.notUsedLine;
    else if (isRemoving) footText = t.removeFoot;
    else if (present && !isOwner) footText = t.readyLine;
    else if (present && info)
      footText = testing
        ? fmt(t.testingLine, { last4: info.last4 })
        : info.updated_at
          ? fmt(t.savedLine, { last4: info.last4, date: savedOn(locale, info.updated_at) })
          : fmt(t.savedLineNoDate, { last4: info.last4 });
    else if (!present && !isOwner) footText = fmt(t.askOwner, { provider: names.name });
    else footText = names.missing;
    const mono = mode === 'managed' || (present && isOwner && !isRemoving);

    const testButton = (label: string) => (
      <Button variant="outline" disabled={testing} onClick={() => void test(id)}>
        {testing ? (
          <Loader className="animate-spin" aria-hidden="true" />
        ) : mode === 'managed' ? (
          state && view?.problem ? (
            <RefreshCw aria-hidden="true" />
          ) : (
            <Activity aria-hidden="true" />
          )
        ) : (
          <FlaskConical aria-hidden="true" />
        )}
        {testing ? t.badge.testing : label}
      </Button>
    );

    let actions: ReactNode = null;
    if (isOwner && !isEditing) {
      if (mode === 'managed') actions = testButton(view?.problem ? t.probeAgain : t.probe);
      else if (mode === 'keyed' && isRemoving)
        actions = (
          <>
            <Button variant="ghost" onClick={() => setRemoving(null)}>
              {copy.common.cancel}
            </Button>
            <Button variant="destructive" disabled={busy} onClick={() => void remove(id)}>
              <Trash2 aria-hidden="true" />
              {t.removeKey}
            </Button>
          </>
        );
      else if (mode === 'keyed' && present)
        actions = (
          <>
            {testButton(t.test)}
            <Button variant="outline" onClick={() => openEditor(id)}>
              <Pencil aria-hidden="true" />
              {t.change}
            </Button>
            <Button
              variant="ghost"
              className="text-destructive hover:text-destructive"
              onClick={() => {
                close();
                setNotice(null);
                setRemoving(id);
              }}
            >
              <Trash2 aria-hidden="true" />
              {t.remove}
            </Button>
          </>
        );
      else if (mode === 'keyed')
        actions = (
          <Button variant={primaryId === id ? 'default' : 'outline'} onClick={() => openEditor(id)}>
            <Plus aria-hidden="true" />
            {t.add}
          </Button>
        );
    }

    const strip =
      isRemoving && info ? (
        <Strip tone="danger" role="alert">
          {fmt(t.confirmRemove, { last4: info.last4, effect: names.effect })}
        </Strip>
      ) : view && view.message && !isEditing ? (
        <Strip tone={view.tone === 'busy' ? 'info' : view.tone}>{t[view.message]}</Strip>
      ) : null;

    return (
      <li key={id} className="@container min-w-0">
        <article
          aria-labelledby={`prov-${id}`}
          className={cn(
            'bg-surface overflow-hidden rounded-[var(--radius)] border',
            { danger: 'border-destructive', accent: 'border-accent', default: 'border-border' }[
              border
            ],
          )}
        >
          <div className="flex flex-wrap items-start gap-x-3.5 gap-y-3 p-5">
            <span
              aria-hidden="true"
              className="bg-surface-2 font-display flex size-11 shrink-0 items-center justify-center rounded-lg text-lg font-medium"
            >
              {names.name.charAt(0)}
            </span>
            <div className="min-w-0 flex-1 basis-40">
              <h4 className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
                <span id={`prov-${id}`} className="font-display text-base font-medium">
                  {names.name}
                </span>
                <span className="data-mono text-fg-muted text-xs">
                  {meta?.site}
                  {meta?.free ? ` · ${t.free}` : ''}
                </span>
              </h4>
              <p className="text-fg-muted mt-1 text-sm">{description}</p>
            </div>
            <StatusBadge tone={badge.tone} glyph={badge.glyph} className="@max-lg:order-last">
              {badge.text}
            </StatusBadge>
          </div>

          {strip}

          {isEditing ? (
            <form
              className="border-border border-t"
              onSubmit={(event) => {
                event.preventDefault();
                void save(id);
              }}
            >
              <div className="flex flex-col gap-3 p-5 pb-4 @lg:flex-row">
                <div
                  className={cn(
                    'bg-bg flex h-11 min-w-0 flex-1 items-center gap-2 rounded-md border-[1.5px] pr-1 pl-3',
                    error ? 'border-destructive' : 'border-accent',
                  )}
                >
                  <KeyRound className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
                  <input
                    // biome-ignore lint/a11y/noAutofocus: the field opens on an explicit click
                    autoFocus
                    type={visible ? 'text' : 'password'}
                    autoComplete="off"
                    spellCheck={false}
                    aria-label={fmt(t.fieldLabel, { provider: names.name })}
                    aria-invalid={error ? true : undefined}
                    aria-describedby={`key-help-${id}`}
                    placeholder={fmt(t.placeholder, { provider: names.name })}
                    value={value}
                    onChange={(event) => {
                      setValue(event.target.value);
                      setError(null);
                    }}
                    className="data-mono placeholder:text-fg-muted min-w-0 flex-1 bg-transparent text-sm outline-none"
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-9"
                    aria-label={visible ? t.hide : t.show}
                    aria-pressed={visible}
                    onClick={() => setVisible((v) => !v)}
                  >
                    {visible ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
                  </Button>
                </div>
                <Button type="submit" disabled={busy || value.trim() === ''}>
                  <Check aria-hidden="true" />
                  {t.saveKey}
                </Button>
              </div>
              {error ? <Strip tone="danger">{error}</Strip> : null}
              <div className="border-border flex items-center justify-between gap-3 border-t px-5 py-3.5">
                <p
                  id={`key-help-${id}`}
                  className="text-fg-muted flex items-start gap-1.5 text-[0.8125rem]"
                >
                  <Lock className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                  {error ? t.errorFoot : t.help}
                </p>
                <Button type="button" variant="ghost" onClick={close}>
                  {copy.common.cancel}
                </Button>
              </div>
            </form>
          ) : (
            <div className="border-border flex flex-col gap-3 border-t px-5 py-3.5 @lg:flex-row @lg:items-center @lg:justify-between">
              <p
                className={cn(
                  'text-fg-muted min-w-0 text-[0.8125rem] leading-snug',
                  mono && 'data-mono',
                )}
              >
                {footText}
              </p>
              {actions ? (
                <div className="flex shrink-0 flex-wrap gap-2 @max-lg:w-full @max-lg:[&>*]:flex-1">
                  {actions}
                </div>
              ) : null}
            </div>
          )}
        </article>
      </li>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      {!isOwner ? (
        <div className="bg-surface-2 flex items-start gap-3 rounded-[var(--radius)] px-5 py-4">
          <Lock className="text-fg-muted mt-0.5 size-[1.125rem] shrink-0" aria-hidden="true" />
          <div>
            <p className="text-sm font-medium">{t.readerTitle}</p>
            <p className="text-fg-muted mt-0.5 text-[0.8125rem] leading-snug">{t.readerBody}</p>
          </div>
        </div>
      ) : null}
      {networkEnabled ? null : (
        <div className="border-warn bg-surface flex items-start gap-3 rounded-[var(--radius)] border px-5 py-4">
          <WifiOff className="text-warn mt-0.5 size-[1.125rem] shrink-0" aria-hidden="true" />
          <div>
            <p className="text-sm font-medium">{t.networkOffTitle}</p>
            <p className="text-fg-muted mt-0.5 text-[0.8125rem] leading-snug">{t.networkOffBody}</p>
          </div>
        </div>
      )}

      {groups.instance.length > 0 ? (
        <section aria-labelledby="keys-instance" className="flex flex-col gap-3">
          <div>
            <h3 id="keys-instance" className="font-display text-base font-medium">
              {t.groupInstance}
            </h3>
            <p className="text-fg-muted text-[0.8125rem]">{t.groupInstanceHint}</p>
          </div>
          <ul className="flex flex-col gap-3">{groups.instance.map(card)}</ul>
        </section>
      ) : null}

      {groups.keyed.length > 0 ? (
        <section aria-labelledby="keys-keyed" className="flex flex-col gap-3">
          <div>
            <h3 id="keys-keyed" className="font-display text-base font-medium">
              {groups.instance.length > 0 ? t.groupKeyed : t.groupKeyedAll}
            </h3>
            <p className="text-fg-muted text-[0.8125rem]">{t.groupKeyedHint}</p>
          </div>
          <ul className="flex flex-col gap-3">{groups.keyed.map(card)}</ul>
        </section>
      ) : null}

      {notice ? (
        <p role="status" className="text-ok flex items-center gap-2 text-sm">
          <CircleCheck className="size-4 shrink-0" aria-hidden="true" />
          {notice}
        </p>
      ) : null}
    </div>
  );
}
