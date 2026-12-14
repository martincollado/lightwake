// SPDX-License-Identifier: AGPL-3.0-or-later
// E96b-f, M96a-e · Integrations of the workspace (ADR-047). One card per integration of the
// registry with its switch (owner only). Switching one on opens its field in the card with
// «Probar conexión», which checks the pasted key with the provider BEFORE storing it: accepted,
// it is stored encrypted and the card says «Conectada · probada hoy a las 12:41»; refused or
// unanswered, nothing is stored and a strip says why (with the provider's status) while the field
// keeps what was pasted. Off keeps the key, idle; «Quitar» is a separate action. What the instance
// serves reads «Lo pone tu instancia», read only. Only the last four characters of a key ever come
// back, and only to the owner.
import {
  Eye,
  EyeOff,
  Hourglass,
  KeyRound,
  Loader,
  Lock,
  Pencil,
  PlugZap,
  RotateCw,
  Trash2,
  WifiOff,
  X,
} from 'lucide-react';
import { type ReactNode, useState } from 'react';
import { keyProblem, managedVia } from '../../lib/aiKeys.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { BYOK_GUIDE_HREF, BYOK_TERMS_VERSION } from '../../lib/byok.ts';
import { type FormatLocale, formatClock } from '../../lib/format.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { logoOf } from '../../lib/integrationLogos.ts';
import {
  cardMode,
  forecastAware,
  groupIntegrations,
  HEALTH_BADGE,
  type Health,
  healthOf,
  INTEGRATION_META,
  instanceParts,
  isFailure,
  isForecast,
  noneSwitchedOn,
  replaceIntegration,
  testedWhen,
} from '../../lib/integrations.ts';
import type { BadgeGlyph, BadgeTone } from '../../lib/statusBadge.ts';
import type { AiBackend, IntegrationInfo, IntegrationTestResult } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { StatusBadge } from '../StatusBadge.tsx';
import { Button } from '../ui/button.tsx';
import { Switch } from '../ui/switch.tsx';

/** A text that reads one way on the desktop card and shorter on the phone card (M96a-e). The phone
 *  is the settings shell's own phone width (`@container/shell`), not the card's, so a narrow card
 *  beside the side column on a desktop keeps its desktop texts. */
function Both({ wide, phone }: { wide: ReactNode; phone: ReactNode }) {
  return (
    <>
      <span className="@max-xl/shell:hidden">{wide}</span>
      <span className="@xl/shell:hidden">{phone}</span>
    </>
  );
}

/** First letter up: «probada hoy…» starts the phone's line «Probada hoy…». */
const capitalised = (text: string) => text.charAt(0).toLocaleUpperCase() + text.slice(1);

/** `23 nov 2026`: a day, no weekday. */
function dayOf(locale: FormatLocale, iso: string): string {
  return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', year: 'numeric' })
    .format(new Date(iso))
    .replace(/\./g, '');
}

export type IntegrationsCopy = Pick<Messages, 'settings' | 'common' | 'errors'>;

interface CardCopy {
  name: string;
  use: string;
  /** The phone's one line (M96). */
  short?: string;
  missing: string;
  effect: string;
  notUsed?: string;
  /** The phone's line when the instance does not use it (the other forecast provider). */
  notUsedShort?: string;
  /** The forecast's credit in the card's footer. */
  credit?: string;
  /** Why the forecast provider refused the instance (it has no key of the workspace). */
  rejected?: string;
}

/** What a test of a key just pasted found; nothing was stored unless it was `ok`. */
interface Attempt {
  result: IntegrationTestResult;
  status: number | null;
}

const STRIP: Record<'danger' | 'warn' | 'neutral', { rule: string; text: string }> = {
  danger: { rule: 'border-t-destructive', text: 'text-destructive' },
  warn: { rule: 'border-t-warn', text: 'text-warn' },
  neutral: { rule: 'border-t-control-border', text: 'text-fg-muted' },
};

/** The strip under a card's header that says why a test failed and what to do (E96f). */
function Strip({
  tone,
  glyph,
  title,
  body,
  action,
}: {
  tone: 'danger' | 'warn' | 'neutral';
  glyph: ReactNode;
  title: ReactNode;
  body: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div
      role={tone === 'danger' ? 'alert' : 'status'}
      className={cn(
        'bg-surface-2 flex flex-wrap items-start gap-3 border-t-2 px-5 py-3.5 @max-xl/shell:px-4',
        STRIP[tone].rule,
      )}
    >
      <span className={cn('mt-0.5 shrink-0', STRIP[tone].text)} aria-hidden="true">
        {glyph}
      </span>
      <div className="min-w-0 flex-1 basis-56">
        <p className={cn('text-sm font-medium', STRIP[tone].text)}>{title}</p>
        <p className="mt-0.5 text-[0.8125rem] leading-snug">{body}</p>
      </div>
      {action}
    </div>
  );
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
  /** Cards whose field is open with what was typed in it. */
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [visible, setVisible] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [testing, setTesting] = useState<string | null>(null);
  const [attempts, setAttempts] = useState<Record<string, Attempt>>({});
  /** Cards whose BYOK notice is ticked: nothing is pasted, tested or stored without it. */
  const [accepted, setAccepted] = useState<Record<string, boolean>>({});
  const [problem, setProblem] = useState<string | null>(null);

  const copyOf = (id: string): CardCopy =>
    (t.providers as Record<string, CardCopy>)[id] ?? { name: id, use: '', missing: '', effect: '' };
  const groups = groupIntegrations(list);
  const via = managedVia(backend);
  const put = (next: IntegrationInfo) => setList((all) => replaceIntegration(all, next));
  const failed = (cause: unknown) => {
    if (cause instanceof ApiError && cause.code === 'byok_terms_required') {
      setProblem(t.byok.stale); // a tab from before the notice changed: not a rejected key
      return;
    }
    const kind = cause instanceof ApiError ? cause.kind : 'unknown';
    setProblem(copy.errors[kind] ?? copy.settings.saveFailed);
  };
  const forget = (id: string) => {
    setDrafts(({ [id]: _d, ...rest }) => rest);
    setAttempts(({ [id]: _a, ...rest }) => rest);
    setAccepted(({ [id]: _t, ...rest }) => rest);
    setVisible(false);
  };

  // Every card switched on without a key has its field open (E96c). The one primary button goes
  // to the first open field (DESIGN.md: one primary per screen).
  const openIds = groups
    .flatMap((g) => g.items)
    .filter((i) => {
      const mode = cardMode(i, backend);
      return mode === 'needs_key' || (mode === 'ready' && drafts[i.id] !== undefined);
    })
    .map((i) => i.id);
  const primaryId = isOwner ? (openIds[0] ?? null) : null;

  async function toggle(id: string, enabled: boolean) {
    setBusy(id);
    setProblem(null);
    try {
      put(await browserApi().setIntegrationEnabled(id, enabled));
      if (!enabled) {
        forget(id);
        setRemoving(null);
      }
    } catch (cause) {
      failed(cause);
    } finally {
      setBusy(null);
    }
  }

  /** «Probar conexión»: a pasted key (checked first, stored only if accepted) or the stored one. */
  async function test(id: string, secret?: string) {
    setTesting(id);
    setProblem(null);
    try {
      const out = await browserApi().testIntegration(
        id,
        secret,
        secret === undefined ? undefined : BYOK_TERMS_VERSION,
      );
      put(out.integration);
      if (secret === undefined || out.saved) forget(id);
      else setAttempts((all) => ({ ...all, [id]: { result: out.result, status: out.status } }));
    } catch (cause) {
      if (
        cause instanceof ApiError &&
        cause.kind === 'validation' &&
        cause.code !== 'byok_terms_required'
      )
        setAttempts((all) => ({ ...all, [id]: { result: 'invalid', status: null } }));
      else failed(cause);
    } finally {
      setTesting(null);
    }
  }

  /** With the instance network off nothing can be tested: the key is stored as it is (E90c). */
  async function saveUntested(id: string) {
    const value = (drafts[id] ?? '').trim();
    setBusy(id);
    setProblem(null);
    try {
      put(await browserApi().setIntegrationCredential(id, value, BYOK_TERMS_VERSION));
      forget(id);
    } catch (cause) {
      failed(cause);
    } finally {
      setBusy(null);
    }
  }

  async function remove(id: string) {
    setBusy(id);
    setProblem(null);
    try {
      put(await browserApi().removeIntegrationCredential(id));
      setRemoving(null);
      forget(id);
    } catch (cause) {
      failed(cause);
    } finally {
      setBusy(null);
    }
  }

  /** «probada hoy a las 12:41» / «probada el 1 dic 2026». */
  const tested = (iso: string) =>
    testedWhen(iso) === 'today'
      ? fmt(t.testedToday, { time: formatClock(locale, iso) })
      : fmt(t.testedOn, { date: dayOf(locale, iso) });

  function card(info: IntegrationInfo) {
    const id = info.id;
    const site = INTEGRATION_META[id]?.site ?? '';
    const free = INTEGRATION_META[id]?.free ?? false;
    // The keyless forecast the instance serves (E99a): its own lines, with its plan. Only one
    // provider is in use; the other says which one the instance works with.
    const forecast = isForecast(info);
    const lines = forecastAware(info);
    const logo = logoOf(id);
    const mode = cardMode(info, backend);
    const names = copyOf(id);
    const planText = !forecast
      ? ''
      : mode === 'not_used'
        ? t.weatherPlan.alternative
        : t.weatherPlan[info.plan ?? 'free'];
    const forecastUsed = forecast
      ? list.find((i) => isForecast(i) && i.in_use !== false && i.id !== id)
      : undefined;
    const usedName = forecastUsed ? copyOf(forecastUsed.id).name : '';
    const rejectedForecast = names.rejected ?? t[lines.rejectedBody];
    const draft = drafts[id];
    const fieldOpen =
      isOwner && (mode === 'needs_key' || (mode === 'ready' && draft !== undefined));
    const value = draft ?? '';
    const attempt = attempts[id];
    const isTesting = testing === id;
    const isRemoving = removing === id && mode === 'ready';
    const paused = !info.network_allowed && (mode === 'instance' || mode === 'ready');
    // The stored credential's health; a pasted key's attempt speaks for the open field instead.
    const stored: Health = healthOf(info.last_test);
    const shown: Health | null = fieldOpen ? (attempt ? healthOf(attempt) : null) : stored;
    // Served in part by the instance (ElevenLabs voice through LiteLLM): «Lo pone tu instancia»
    // for that part while there is no key, and the key is still asked for the rest.
    const parts = instanceParts(info);
    // The switch and the key only govern the rest: the instance's part works even with it off.
    const partCopy =
      mode === 'off'
        ? t.partlyInstanceOffLine
        : info.last4
          ? t.partlyInstanceKeyLine
          : t.partlyInstanceLine;
    const partLine = parts.length
      ? fmt(partCopy, {
          what: parts
            .map((c) => t.capabilityNames[c as keyof typeof t.capabilityNames] ?? c)
            .join(', '),
          provider: names.name,
        })
      : '';
    const partNoKey = parts.length > 0 && !info.last4 && mode === 'needs_key';

    let badge: { tone: BadgeTone; glyph: BadgeGlyph; text: string };
    if (isTesting) badge = { tone: 'busy', glyph: 'loader', text: t.badge.probing };
    else if (mode === 'instance' && !(shown && isFailure(shown)))
      badge = paused
        ? { tone: 'neutral', glyph: 'pause', text: t.badge.paused }
        : { tone: 'info', glyph: 'server', text: t.badge.managed };
    else if (mode === 'not_used')
      badge = { tone: 'neutral', glyph: 'circle-slash', text: t.badge.notUsed };
    else if (mode === 'unavailable')
      badge = { tone: 'neutral', glyph: 'hourglass', text: t.badge.unavailable };
    else if (partNoKey && !attempt && !paused)
      badge = { tone: 'info', glyph: 'server', text: t.badge.managed };
    else if (mode === 'off') badge = { tone: 'neutral', glyph: 'power-off', text: t.badge.off };
    else if (paused && !fieldOpen)
      badge = { tone: 'neutral', glyph: 'pause', text: t.badge.paused };
    else {
      const h = HEALTH_BADGE[shown ?? 'untested'];
      badge = { tone: h.tone, glyph: h.glyph, text: t.badge[h.word] };
    }

    // Why a test failed, under the header (E96f): the pasted key's attempt, or the stored one's.
    const failure = shown && isFailure(shown) && !isTesting && mode !== 'off' ? shown : null;
    const status = (fieldOpen ? attempt?.status : info.last_test?.status) ?? null;
    let strip: ReactNode = null;
    if (failure === 'rejected')
      strip = (
        <Strip
          tone="danger"
          glyph={<KeyRound className="size-[1.125rem]" />}
          title={
            // a forecast with no key at all (MET Norway) is refused, not its «clave»
            status ? (
              <Both
                wide={fmt(names.rejected ? t.refusedStatus : t.rejectedStatus, {
                  provider: names.name,
                  status,
                })}
                phone={fmt(names.rejected ? t.phone.refusedStatus : t.phone.rejectedStatus, {
                  status,
                })}
              />
            ) : (
              fmt(names.rejected ? t.refusedPlain : t.rejectedPlain, { provider: names.name })
            )
          }
          body={
            <Both
              wide={forecast ? rejectedForecast : fmt(t.rejectedBody, { site })}
              phone={
                forecast
                  ? rejectedForecast
                  : fmt(t.phone.rejectedBody, { provider: names.name, site })
              }
            />
          }
        />
      );
    else if (failure === 'no_answer')
      strip = (
        <Strip
          tone="warn"
          glyph={<Hourglass className="size-[1.125rem]" />}
          title={
            status
              ? fmt(t.noAnswerStatus, { provider: names.name, status })
              : fmt(t.noAnswerPlain, { provider: names.name })
          }
          body={
            fieldOpen ? (
              t.noAnswerNothing
            ) : (
              <Both
                wide={t[lines.noAnswerKept]}
                phone={forecast ? t[lines.noAnswerKept] : t.phone.noAnswerKept}
              />
            )
          }
          action={
            fieldOpen || !isOwner ? undefined : (
              <Button variant="outline" disabled={paused} onClick={() => void test(id)}>
                <RotateCw aria-hidden="true" />
                {t.probeAgain}
              </Button>
            )
          }
        />
      );
    else if (failure === 'network_off')
      strip = (
        <Strip
          tone="neutral"
          glyph={<WifiOff className="size-[1.125rem]" />}
          title={t.badge.networkOff}
          body={t.networkOffCandidate}
        />
      );
    else if (failure)
      strip = (
        <Strip
          tone={failure === 'vertex_quota' ? 'warn' : 'danger'}
          glyph={<KeyRound className="size-[1.125rem]" />}
          title={
            t.badge[
              failure === 'vertex_quota'
                ? 'noQuota'
                : failure === 'vertex_model'
                  ? 'noModel'
                  : 'noPermission'
            ]
          }
          body={
            t[
              failure === 'vertex_quota'
                ? 'testVertexQuota'
                : failure === 'vertex_model'
                  ? 'testVertexModel'
                  : 'testVertexPermission'
            ]
          }
        />
      );
    if (isRemoving && info.last4)
      strip = (
        <Strip
          tone="danger"
          glyph={<Trash2 className="size-[1.125rem]" />}
          title={fmt(t.confirmRemove, { last4: info.last4, effect: '' }).trim()}
          body={names.effect}
        />
      );

    const viaText =
      via === 'vertex'
        ? fmt(t.viaVertexWhere, {
            project: backend?.vertex?.project ?? '',
            location: backend?.vertex?.location ?? '',
          })
        : t.viaLitellm;

    let footText: string;
    let mono = true;
    const instanceLine = forecast
      ? fmt(t.weatherLine, { credit: names.credit ?? '' })
      : fmt(t.instanceLine, { via: viaText });
    if (mode === 'instance')
      footText = paused
        ? `${instanceLine} · ${t[lines.pausedSuffix]}`
        : `${instanceLine}${info.last_test?.result === 'ok' && info.last_test.at ? ` · ${tested(info.last_test.at)}` : ''}`;
    else if (mode === 'not_used') {
      footText = forecast
        ? fmt(t.weatherNotUsedLine, { used: usedName, name: names.name })
        : t.notUsedLine;
      mono = false;
    } else if (mode === 'unavailable') {
      footText = (t.unavailable as Record<string, string>)[id] ?? t.unavailableGeneric;
      mono = false;
    } else if (mode === 'off')
      footText = !isOwner
        ? t.offReader
        : info.configured && info.last4
          ? fmt(t.offKeyLine, { last4: info.last4 })
          : t.offNoKeyLine;
    else if (isRemoving) {
      footText = t.removeFoot;
      mono = false;
    } else if (paused) {
      footText = t[lines.pausedLine];
      mono = false;
    } else if (!isOwner) {
      footText = mode === 'ready' ? t.readyLine : fmt(t.askOwner, { provider: names.name });
      mono = false;
    } else if (isTesting && info.last4) footText = fmt(t.testingLine, { last4: info.last4 });
    else if (info.last4 && info.last_test?.at)
      footText = fmt(t.readyTested, { last4: info.last4, tested: tested(info.last_test.at) });
    else if (info.last4)
      footText = info.updated_at
        ? fmt(t.readyUntested, { last4: info.last4, date: dayOf(locale, info.updated_at) })
        : fmt(t.savedLineNoDate, { last4: info.last4 });
    else footText = names.missing;
    if (partLine && !isRemoving && (mode === 'needs_key' || mode === 'off' || mode === 'ready')) {
      footText = partNoKey || mode === 'off' ? partLine : `${footText} · ${partLine}`;
      mono = false;
    }

    // The phone card (M96) says the state in a few words beside its badge, and keeps a footer only
    // for the actions on a stored key: «Probada hoy a las 12:41 · Probar · Cambiar · Quitar».
    let phoneMeta = '';
    if (mode === 'instance')
      phoneMeta = paused ? t[lines.pausedSuffix] : forecast ? t.phone.weather : t.phone.instance;
    else if (mode === 'not_used')
      phoneMeta = forecast ? fmt(t.phone.weatherNotUsed, { used: usedName }) : t.phone.notUsed;
    else if (mode === 'off' && isOwner)
      phoneMeta =
        info.configured && info.last4
          ? fmt(t.phone.offKey, { last4: info.last4 })
          : t.phone.offNoKey;
    else if (mode === 'ready' && isOwner && info.last4 && !fieldOpen)
      phoneMeta = `····${info.last4}`;
    else if (partNoKey) phoneMeta = t.phone.partlyInstance;
    // A reader keeps the footer, whose words say what they may do («Pídele al propietario…»).
    const phoneFoot =
      !isOwner || isRemoving || mode === 'ready'
        ? isOwner && !isRemoving && !isTesting && !paused && info.last_test?.at
          ? capitalised(tested(info.last_test.at))
          : footText
        : null;

    let actions: ReactNode = null;
    if (isOwner && !fieldOpen) {
      if (mode === 'instance')
        actions = (
          <Button variant="outline" disabled={isTesting || paused} onClick={() => void test(id)}>
            {isTesting ? (
              <Loader className="animate-spin" aria-hidden="true" />
            ) : (
              <PlugZap aria-hidden="true" />
            )}
            {isTesting ? t.probing : t.probe}
          </Button>
        );
      else if (isRemoving)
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
            <Button variant="outline" disabled={isTesting || paused} onClick={() => void test(id)}>
              {isTesting ? (
                <Loader className="animate-spin" aria-hidden="true" />
              ) : (
                <PlugZap aria-hidden="true" />
              )}
              {isTesting ? t.probing : <Both wide={t.probe} phone={t.phone.probe} />}
            </Button>
            <Button
              variant="outline"
              onClick={() => {
                setRemoving(null);
                setDrafts((all) => ({ ...all, [id]: '' }));
              }}
            >
              <Pencil aria-hidden="true" />
              <Both wide={t.changeKey} phone={t.phone.change} />
            </Button>
            <Button
              variant="ghost"
              className="text-destructive hover:text-destructive"
              onClick={() => {
                forget(id);
                setRemoving(id);
              }}
            >
              <Trash2 aria-hidden="true" />
              {t.remove}
            </Button>
          </>
        );
    }

    const ticked = accepted[id] === true;
    const tooShort = keyProblem(value) !== null || !ticked;
    const rejected = attempt?.result === 'invalid';
    // Nothing can be tested with the instance network off: the key is stored as it is (E90c).
    const networkOff = !info.network_allowed || attempt?.result === 'network_off';
    const hint = isTesting ? (
      <Both wide={t.fieldTesting} phone={t.phone.fieldTesting} />
    ) : rejected ? (
      t.fieldKept
    ) : (
      <Both wide={fmt(t.fieldHint, { site })} phone={fmt(t.phone.fieldHint, { site })} />
    );
    const field = fieldOpen ? (
      <form
        className="flex flex-col gap-3.5 px-5 pt-1 pb-5 @max-xl/shell:px-4 @max-xl/shell:pb-4 @lg:pl-20"
        onSubmit={(event) => {
          event.preventDefault();
          if (!tooShort && !isTesting) void test(id, value.trim());
        }}
      >
        <div
          role="note"
          className="border-border bg-surface-2 flex flex-col gap-2 rounded-md border p-3.5 text-[0.8125rem] leading-snug"
        >
          <p className="font-medium">{t.byok.title}</p>
          <p className="text-fg-muted">{t.byok.body}</p>
          <p className="text-fg-muted">{t.byok.before}</p>
          <ol className="text-fg-muted list-decimal space-y-1 pl-5">
            {t.byok.steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          <label htmlFor={`terms-${id}`} className="flex cursor-pointer items-start gap-2.5">
            <input
              id={`terms-${id}`}
              type="checkbox"
              checked={ticked}
              disabled={isTesting}
              onChange={(event) => {
                const next = event.target.checked;
                setAccepted((all) => ({ ...all, [id]: next }));
              }}
              className="accent-accent mt-0.5 size-4 shrink-0"
            />
            <span>{fmt(t.byok.accept, { version: BYOK_TERMS_VERSION })}</span>
          </label>
          <a
            href={BYOK_GUIDE_HREF}
            target="_blank"
            rel="noopener"
            className="text-fg focus-visible:ring-accent w-fit rounded-sm underline underline-offset-2 outline-none focus-visible:ring-2"
          >
            {t.byok.guide}
          </a>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={`key-${id}`} className="text-[0.8125rem] font-medium">
            {t.fieldTitle}
          </label>
          <div
            className={cn(
              'bg-bg flex h-11 min-w-0 items-center gap-2 rounded-md border pr-1 pl-3',
              rejected ? 'border-destructive border-2' : 'border-control-border',
              isTesting && 'opacity-60',
            )}
          >
            <KeyRound className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
            <input
              id={`key-${id}`}
              type={visible ? 'text' : 'password'}
              autoComplete="off"
              spellCheck={false}
              disabled={isTesting}
              aria-invalid={rejected ? true : undefined}
              aria-describedby={`key-help-${id}`}
              placeholder={fmt(t.placeholder, { provider: names.name })}
              value={value}
              onChange={(event) => {
                const next = event.target.value;
                setDrafts((all) => ({ ...all, [id]: next }));
                setAttempts(({ [id]: _a, ...rest }) => rest);
              }}
              className="data-mono placeholder:text-fg-muted placeholder:font-sans min-w-0 flex-1 bg-transparent text-sm outline-none"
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
          <p
            id={`key-help-${id}`}
            className={cn('text-xs leading-snug', rejected ? 'text-destructive' : 'text-fg-muted')}
          >
            {hint}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 @max-lg:flex-col @max-lg:items-stretch">
          {networkOff ? (
            <Button
              type="button"
              variant={primaryId === id ? 'default' : 'outline'}
              disabled={busy === id || tooShort}
              onClick={() => void saveUntested(id)}
            >
              <Lock aria-hidden="true" />
              {t.saveUntested}
            </Button>
          ) : (
            <Button
              type="submit"
              variant={primaryId === id ? 'default' : 'outline'}
              disabled={tooShort || isTesting}
            >
              {isTesting ? (
                <Loader className="animate-spin" aria-hidden="true" />
              ) : attempt ? (
                <RotateCw aria-hidden="true" />
              ) : (
                <PlugZap aria-hidden="true" />
              )}
              {isTesting ? t.probing : attempt ? t.probeAgain : t.probe}
            </Button>
          )}
          {isTesting ? null : (
            <Button
              type="button"
              variant="ghost"
              onClick={() => (mode === 'needs_key' ? void toggle(id, false) : forget(id))}
            >
              <X aria-hidden="true" />
              {copy.common.cancel}
            </Button>
          )}
        </div>
      </form>
    ) : null;

    const showSwitch = isOwner;
    const switchLocked = mode === 'instance' || mode === 'not_used' || mode === 'unavailable';
    const capabilityNames = t.capabilities as Record<string, string>;
    const dim = mode === 'off' || mode === 'unavailable' || mode === 'not_used';
    const description = mode === 'not_used' && names.notUsed ? names.notUsed : names.use;
    const short =
      mode === 'not_used' && names.notUsedShort
        ? names.notUsedShort
        : `${names.short ?? names.use}${free && (mode !== 'instance' || (forecast && info.plan !== 'commercial')) ? ` · ${t.free}` : ''}`;

    return (
      <li key={id} className="@container min-w-0">
        <article
          aria-labelledby={`prov-${id}`}
          className={cn(
            'bg-surface overflow-hidden rounded-[var(--radius)] border',
            fieldOpen || isRemoving ? 'border-control-border' : 'border-border',
          )}
        >
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3 p-5 @max-xl/shell:gap-x-3 @max-xl/shell:p-4">
            {logo ? (
              <img
                data-slot="integration-logo"
                src={logo}
                alt=""
                aria-hidden="true"
                width={44}
                height={44}
                decoding="async"
                className={cn(
                  'ring-border size-11 shrink-0 rounded-[22%] ring-1 @max-xl/shell:size-10',
                  dim && 'opacity-60',
                )}
              />
            ) : (
              <span
                aria-hidden="true"
                className={cn(
                  'bg-surface-2 border-border font-display flex size-11 shrink-0 items-center justify-center rounded-md border text-lg font-semibold @max-xl/shell:size-10',
                  dim && 'text-fg-muted',
                )}
              >
                {names.name.charAt(0)}
              </span>
            )}
            <div className="min-w-0 flex-1 basis-40">
              <h4 className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
                <span id={`prov-${id}`} className="font-display text-base font-semibold">
                  {names.name}
                </span>
                <span className="data-mono text-fg-muted text-xs @max-xl/shell:hidden">
                  {forecast
                    ? `${site} · ${planText}`
                    : mode === 'instance'
                      ? viaText.split(' · ')[0]
                      : site}
                  {free && mode !== 'instance' && !forecast ? ` · ${t.free}` : ''}
                </span>
              </h4>
              <p className="text-fg-muted mt-1 text-sm @max-xl/shell:mt-0.5 @max-xl/shell:text-[0.8125rem]">
                <Both wide={description} phone={short} />
              </p>
              {info.capabilities.length > 0 ? (
                <ul
                  aria-label={t.capabilitiesLabel}
                  className="mt-2 flex flex-wrap gap-1.5 @max-xl/shell:hidden"
                >
                  {info.capabilities.map((capability) => (
                    <li
                      key={capability}
                      className="data-mono border-border text-fg-muted rounded-sm border px-2 py-0.5 text-[0.625rem] uppercase tracking-wider"
                    >
                      {capabilityNames[capability] ?? capability}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
            {/* On the phone the badge goes to its own line under the name, with a few words of state,
                and the switch stays on the right of the name (M96a). */}
            <div className="flex items-center gap-3 @max-lg:order-last @max-lg:w-full @max-xl/shell:contents">
              <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 @max-xl/shell:order-last @max-xl/shell:w-full">
                <StatusBadge tone={badge.tone} glyph={badge.glyph}>
                  {badge.text}
                </StatusBadge>
                {phoneMeta ? (
                  <span className="data-mono text-fg-muted min-w-0 truncate text-xs @xl/shell:hidden">
                    {phoneMeta}
                  </span>
                ) : null}
              </div>
              {showSwitch ? (
                <Switch
                  className="shrink-0 @max-lg:ml-auto"
                  checked={
                    mode === 'instance'
                      ? true
                      : mode === 'not_used' || mode === 'unavailable'
                        ? false
                        : info.enabled
                  }
                  disabled={switchLocked || busy === id || isTesting}
                  aria-label={fmt(t.switchLabel, { provider: names.name })}
                  aria-describedby={fieldOpen ? `key-help-${id}` : `foot-${id}`}
                  onCheckedChange={(next) => void toggle(id, next)}
                />
              ) : null}
            </div>
          </div>

          {strip}
          {field}

          {fieldOpen ? null : (
            <div
              className={cn(
                'border-border flex flex-col gap-3 border-t px-5 py-3 @max-xl/shell:px-4 @lg:flex-row @lg:flex-wrap @lg:items-center @lg:justify-between',
                phoneFoot === null && '@max-xl/shell:hidden',
              )}
            >
              <p
                id={`foot-${id}`}
                className={cn(
                  'text-fg-muted min-w-0 text-[0.8125rem] leading-snug @lg:flex-[1_1_14rem]',
                  mono && 'data-mono',
                )}
              >
                {phoneFoot === null || phoneFoot === footText ? (
                  footText
                ) : (
                  <Both wide={footText} phone={phoneFoot} />
                )}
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
      {isOwner && noneSwitchedOn(list, backend) ? (
        <p className="data-mono text-fg-muted text-xs leading-snug">{t.noneOn}</p>
      ) : null}

      {groups.map((group) => (
        <section
          key={group.id}
          aria-labelledby={`group-${group.id}`}
          className="flex flex-col gap-3"
        >
          <h3
            id={`group-${group.id}`}
            className="data-mono text-fg-muted pt-1 text-[0.6875rem] uppercase tracking-[0.15em]"
          >
            {t.groups[group.id]}
          </h3>
          <ul className="flex flex-col gap-3">{group.items.map(card)}</ul>
        </section>
      ))}

      {problem ? (
        <p role="alert" className="text-destructive text-sm">
          {problem}
        </p>
      ) : null}
    </div>
  );
}
