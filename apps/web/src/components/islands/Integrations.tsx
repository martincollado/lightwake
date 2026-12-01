// SPDX-License-Identifier: AGPL-3.0-or-later
// E96a · Integrations of the workspace (ADR-047). One card per integration of the registry, and
// every action resolves in its own card, with no dialogs: the switch (owner only; off keeps the
// key, idle), test (the card says what happened), add or change (the field opens in the card and
// stays open on an error), remove (confirmed in the card, saying what stops working). What the
// instance serves (LiteLLM gateway or Vertex) has no key to put and says so; an integration with
// no client yet is listed as unavailable, with the reason. Stored encrypted by the API, only the
// last four characters ever come back (and only to the owner).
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
import { keyProblem, managedVia, type TestState, testView } from '../../lib/aiKeys.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { FormatLocale } from '../../lib/format.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import {
  cardMode,
  groupIntegrations,
  groupIsInstance,
  INTEGRATION_META,
  missingKeyIds,
  primaryAddId,
  replaceIntegration,
  switchable,
} from '../../lib/integrations.ts';
import type { BadgeTone } from '../../lib/statusBadge.ts';
import type { AiBackend, IntegrationInfo } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { StatusBadge } from '../StatusBadge.tsx';
import { Button } from '../ui/button.tsx';
import { Switch } from '../ui/switch.tsx';

/** `23 nov 2026`: the day the key was stored, no weekday. */
function savedOn(locale: FormatLocale, iso: string): string {
  return new Intl.DateTimeFormat(locale, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(new Date(iso));
}

export type IntegrationsCopy = Pick<Messages, 'settings' | 'common' | 'errors'>;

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

interface CardCopy {
  name: string;
  use: string;
  missing: string;
  effect: string;
  notUsed?: string;
}

export default function Integrations({
  initial,
  isOwner,
  networkEnabled,
  backend,
  locale,
  copy,
}: {
  /** `GET /v1/integrations`; the key ending in it is the owner's only. */
  initial: IntegrationInfo[];
  isOwner: boolean;
  networkEnabled: boolean;
  /** How the instance serves AI (gateway or Vertex), for the text of the instance's cards. */
  backend: AiBackend | null;
  locale: FormatLocale;
  copy: IntegrationsCopy;
}) {
  const t = copy.settings.keys;
  const [list, setList] = useState<IntegrationInfo[]>(initial);
  const [editing, setEditing] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [value, setValue] = useState('');
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [tests, setTests] = useState<Record<string, TestState>>({});

  const copyOf = (id: string): CardCopy => {
    const known = (t.providers as Record<string, CardCopy>)[id];
    return known ?? { name: id, use: '', missing: '', effect: '' };
  };
  const groups = groupIntegrations(list);
  const missing = missingKeyIds(list, backend);
  const primaryId = primaryAddId(missing, isOwner);
  const via = managedVia(backend);
  const put = (next: IntegrationInfo) => setList((all) => replaceIntegration(all, next));

  const close = () => {
    setEditing(null);
    setValue('');
    setVisible(false);
    setError(null);
  };

  async function save(id: string) {
    if (keyProblem(value)) {
      setError(t.tooShort);
      return;
    }
    setBusy(id);
    setError(null);
    try {
      put(await browserApi().setIntegrationCredential(id, value.trim()));
      close();
      setNotice(fmt(t.savedOk, { provider: copyOf(id).name }));
      void test(id); // a fresh key is checked straight away
    } catch (cause) {
      const kind = cause instanceof ApiError ? cause.kind : 'unknown';
      setError(
        kind === 'validation' ? t.tooShort : (copy.errors[kind] ?? copy.settings.saveFailed),
      );
    } finally {
      setBusy(null);
    }
  }

  async function test(id: string) {
    setTests((all) => ({ ...all, [id]: 'testing' }));
    try {
      const { result } = await browserApi().testProviderKey(id);
      setTests((all) => ({ ...all, [id]: result }));
    } catch {
      setTests((all) => ({ ...all, [id]: 'unreachable' }));
    }
  }

  async function remove(id: string) {
    setBusy(id);
    setProblem(null);
    try {
      put(await browserApi().removeIntegrationCredential(id));
      setTests(({ [id]: _gone, ...rest }) => rest);
      setRemoving(null);
      setNotice(fmt(t.removedOk, { provider: copyOf(id).name }));
    } catch (cause) {
      const kind = cause instanceof ApiError ? cause.kind : 'unknown';
      setProblem(copy.errors[kind] ?? copy.settings.saveFailed);
    } finally {
      setBusy(null);
    }
  }

  async function toggle(id: string, enabled: boolean) {
    setBusy(id);
    setNotice(null);
    setProblem(null);
    try {
      put(await browserApi().setIntegrationEnabled(id, enabled));
      if (!enabled) {
        close();
        setRemoving(null);
      }
      setNotice(fmt(enabled ? t.switchedOn : t.switchedOff, { provider: copyOf(id).name }));
    } catch (cause) {
      const kind = cause instanceof ApiError ? cause.kind : 'unknown';
      setProblem(copy.errors[kind] ?? copy.settings.saveFailed);
    } finally {
      setBusy(null);
    }
  }

  const openEditor = (id: string) => {
    setRemoving(null);
    setNotice(null);
    setProblem(null);
    setValue('');
    setError(null);
    setEditing(id);
  };

  function card(info: IntegrationInfo) {
    const id = info.id;
    const meta = INTEGRATION_META[id];
    const mode = cardMode(info, backend);
    const names = copyOf(id);
    const isEditing = editing === id && (mode === 'needs_key' || mode === 'ready');
    const isRemoving = removing === id && mode === 'ready';
    const present = info.configured;
    const state = tests[id];
    const view = state ? testView(state, mode === 'instance') : null;
    const testing = state === 'testing';
    const paused = !info.network_allowed && (mode === 'instance' || mode === 'ready');

    // Badge: the state of the card, replaced by what a test just found.
    let badge: { tone: BadgeTone; glyph?: 'pause'; text: string };
    if (isRemoving) badge = { tone: 'ok', text: isOwner ? t.badge.saved : t.badge.configured };
    else if (view && !isEditing && mode !== 'off')
      badge = { tone: view.tone, text: t.badge[view.badge] };
    else if (mode === 'instance')
      badge = paused
        ? { tone: 'neutral', glyph: 'pause', text: t.badge.paused }
        : { tone: 'info', text: t.badge.managed };
    else if (mode === 'not_used') badge = { tone: 'neutral', text: t.badge.notUsed };
    else if (mode === 'unavailable') badge = { tone: 'neutral', text: t.badge.unavailable };
    else if (mode === 'off') badge = { tone: 'neutral', text: t.badge.off };
    else if (isEditing)
      badge = present
        ? { tone: 'warn', text: t.badge.changing }
        : { tone: 'warn', text: t.badge.adding };
    else if (paused) badge = { tone: 'neutral', glyph: 'pause', text: t.badge.paused };
    else if (mode === 'ready')
      badge = { tone: 'ok', text: isOwner ? t.badge.saved : t.badge.configured };
    else badge = { tone: 'warn', text: t.badge.none };

    const description = mode === 'not_used' && names.notUsed ? names.notUsed : names.use;
    const border = isRemoving || (isEditing && error) ? 'danger' : isEditing ? 'accent' : 'default';
    const keptKey = present
      ? info.last4
        ? fmt(t.offKeptLast4, { last4: info.last4 })
        : t.offKept
      : '';

    // The footer's left text.
    let footText: ReactNode;
    if (mode === 'instance') {
      const base =
        via === 'litellm'
          ? t.managedLitellm
          : fmt(t.managedVertex, {
              project: backend?.vertex?.project ?? '',
              location: backend?.vertex?.location ?? '',
            });
      footText = `${base} · ${paused ? t.pausedSuffix : t.alwaysOn}`;
    } else if (mode === 'not_used') footText = t.notUsedLine;
    else if (mode === 'unavailable')
      footText = (t.unavailable as Record<string, string>)[id] ?? t.unavailableGeneric;
    else if (mode === 'off' && !present)
      footText = isOwner ? fmt(t.offNoKey, { provider: names.name }) : t.offReader;
    else if (mode === 'off')
      footText = `${fmt(t.offLine, { provider: names.name })}${keptKey ? ` ${keptKey}` : ''}`;
    else if (isRemoving) footText = t.removeFoot;
    else if (mode === 'ready' && paused) footText = t.pausedLine;
    else if (mode === 'ready' && !isOwner) footText = t.readyLine;
    else if (mode === 'ready' && info.last4)
      footText = testing
        ? fmt(t.testingLine, { last4: info.last4 })
        : info.updated_at
          ? fmt(t.savedLine, { last4: info.last4, date: savedOn(locale, info.updated_at) })
          : fmt(t.savedLineNoDate, { last4: info.last4 });
    else if (!isOwner) footText = fmt(t.askOwner, { provider: names.name });
    else footText = names.missing;
    const mono = mode === 'instance' || (mode === 'ready' && isOwner && !isRemoving && !paused);

    const testButton = (label: string) => (
      <Button variant="outline" disabled={testing} onClick={() => void test(id)}>
        {testing ? (
          <Loader className="animate-spin" aria-hidden="true" />
        ) : mode === 'instance' ? (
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
      if (mode === 'instance') actions = testButton(view?.problem ? t.probeAgain : t.probe);
      else if (mode === 'ready' && isRemoving)
        actions = (
          <>
            <Button variant="ghost" onClick={() => setRemoving(null)}>
              {copy.common.cancel}
            </Button>
            <Button variant="destructive" disabled={busy === id} onClick={() => void remove(id)}>
              <Trash2 aria-hidden="true" />
              {t.removeKey}
            </Button>
          </>
        );
      else if (mode === 'ready')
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
      else if (mode === 'needs_key')
        actions = (
          <Button variant={primaryId === id ? 'default' : 'outline'} onClick={() => openEditor(id)}>
            <Plus aria-hidden="true" />
            {t.add}
          </Button>
        );
    }

    const strip =
      isRemoving && info.last4 ? (
        <Strip tone="danger" role="alert">
          {fmt(t.confirmRemove, { last4: info.last4, effect: names.effect })}
        </Strip>
      ) : view?.message && !isEditing && mode !== 'off' ? (
        <Strip tone={view.tone === 'busy' ? 'info' : view.tone}>{t[view.message]}</Strip>
      ) : null;

    const showSwitch = isOwner && (switchable(mode) || mode === 'unavailable');
    const capabilityNames = t.capabilities as Record<string, string>;
    const dim = mode === 'off' || mode === 'unavailable' || mode === 'not_used';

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
              className={cn(
                'bg-surface-2 font-display flex size-11 shrink-0 items-center justify-center rounded-lg text-lg font-medium',
                dim && 'text-fg-muted',
              )}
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
              {info.capabilities.length > 0 ? (
                <ul aria-label={t.capabilitiesLabel} className="mt-2 flex flex-wrap gap-1.5">
                  {info.capabilities.map((capability) => (
                    <li
                      key={capability}
                      className="data-mono border-border text-fg-muted rounded-sm border px-1.5 py-0.5 text-[0.6875rem] uppercase tracking-wide"
                    >
                      {capabilityNames[capability] ?? capability}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
            <div className="flex items-center gap-3 @max-lg:order-last">
              <StatusBadge tone={badge.tone} glyph={badge.glyph}>
                {badge.text}
              </StatusBadge>
              {showSwitch ? (
                <Switch
                  checked={info.enabled}
                  disabled={mode === 'unavailable' || busy === id}
                  aria-label={fmt(t.switchLabel, { provider: names.name })}
                  aria-describedby={isEditing ? undefined : `foot-${id}`}
                  onCheckedChange={(next) => void toggle(id, next)}
                />
              ) : null}
            </div>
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
                <Button type="submit" disabled={busy === id || value.trim() === ''}>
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
                id={`foot-${id}`}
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

      {groups.map((group) => (
        <section
          key={group.id}
          aria-labelledby={`group-${group.id}`}
          className="flex flex-col gap-3"
        >
          <div>
            <h3
              id={`group-${group.id}`}
              className="data-mono text-fg-muted text-xs uppercase tracking-wide"
            >
              {t.groups[group.id]}
            </h3>
            <p className="text-fg-muted mt-1 text-[0.8125rem]">
              {groupIsInstance(group, backend) ? t.groupInstanceHint : t.groupKeyedHint}
            </p>
          </div>
          <ul className="flex flex-col gap-3">{group.items.map(card)}</ul>
        </section>
      ))}

      {problem ? (
        <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
          <CircleAlert className="size-4 shrink-0" aria-hidden="true" />
          {problem}
        </p>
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
