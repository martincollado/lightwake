// SPDX-License-Identifier: AGPL-3.0-or-later
// E90e/f · Gasto: the month against the cap, who approves (ADR-038 §2), today's limit per person,
// and in the side column the monthly cap and the requests waiting for the owner. One island so
// the cap, the rule and the requests share what changes. The owner edits; everybody else reads
// the rule, the cap and how much of their own day is left.
import {
  ArrowUpRight,
  Check,
  CircleAlert,
  CircleCheck,
  CircleMinus,
  Lock,
  TriangleAlert,
  X,
} from 'lucide-react';
import { type ReactNode, useState } from 'react';
import {
  SPEND_POLICIES,
  type SpendForm,
  spendFormChanged,
  spendFormFrom,
  validateSpendForm,
} from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { capMeter } from '../../lib/capMeter.ts';
import { type NotificationItem, relativeTime, requestCost } from '../../lib/collab.ts';
import { formatMoney } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { formatMonth, parseCapInput } from '../../lib/spend.ts';
import { type PersonStatus, personRows } from '../../lib/spendPeople.ts';
import type { Member, SpendPolicy, SpendPolicyKind, SpendSummary } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { notificationTitle } from '../collab/NotificationBell.tsx';
import { StatusBadge } from '../StatusBadge.tsx';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';
import { CapBar } from './CapBar.tsx';
import { Panel } from './Panel.tsx';
import { Feedback, type Message } from './shared.tsx';

export interface SpendSettingsCopy {
  settings: Messages['settings'];
  access: Messages['access'];
  collab: Messages['collab'];
  common: Messages['common'];
  errors: Messages['errors'];
  roles: Messages['enums']['role'];
}

type Props = {
  isOwner: boolean;
  locale: Locale;
  meMemberId: string | null;
  summary: SpendSummary;
  stored: SpendPolicy;
  effective: SpendPolicyKind;
  members: Member[];
  today: { member_id: string | null; spent: number }[];
  approvals: NotificationItem[];
  /** The project page that lists every generation, or null without a project. */
  projectHref: string | null;
  copy: SpendSettingsCopy;
};

const STATUS_TEXT: Record<
  PersonStatus,
  { tone: 'ok' | 'warn' | 'danger' | 'neutral'; icon: typeof CircleCheck }
> = {
  spends: { tone: 'ok', icon: CircleCheck },
  near: { tone: 'warn', icon: CircleAlert },
  full: { tone: 'danger', icon: CircleAlert },
  readonly: { tone: 'neutral', icon: CircleMinus },
  free: { tone: 'neutral', icon: CircleMinus },
  noLimit: { tone: 'neutral', icon: CircleMinus },
};
const TONE_CLASS = {
  ok: 'text-ok',
  warn: 'text-warn',
  danger: 'text-destructive',
  neutral: 'text-fg-muted',
};

function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: 'warn' }) {
  return (
    <div className="min-w-0">
      <dt className="text-fg-muted text-[0.8125rem]">{label}</dt>
      <dd className={cn('data-mono mt-1 text-base', tone === 'warn' && 'text-warn')}>{value}</dd>
    </div>
  );
}

export default function SpendSettings(props: Props) {
  const { isOwner, locale, copy } = props;
  const t = copy.settings.spendPage;
  const a = copy.access.spend;
  const money = (value: number) => formatMoney(locale, value);

  const [summary, setSummary] = useState(props.summary);
  const [saved, setSaved] = useState(props.stored);
  const [form, setForm] = useState<SpendForm>(spendFormFrom(props.stored, props.effective));
  const [capText, setCapText] = useState(
    summary.cap === null ? '' : String(summary.cap).replace('.', ','),
  );
  const [busy, setBusy] = useState(false);
  const [ruleMessage, setRuleMessage] = useState<Message>(null);
  const [capMessage, setCapMessage] = useState<Message>(null);
  const [showProblems, setShowProblems] = useState(false);
  const [approvals, setApprovals] = useState(props.approvals);
  const [deciding, setDeciding] = useState<string | null>(null);
  const [approvalMessage, setApprovalMessage] = useState<Message>(null);

  const result = validateSpendForm(form);
  const changed = spendFormChanged(form, saved, props.effective);
  const caps = form.policy === 'per_user_cap';
  const dailyCap = saved.policy === 'per_user_cap' ? (saved.per_user_daily_usd ?? null) : null;
  const inForce = saved.policy ?? props.effective;
  const people = personRows(props.members, props.today, inForce, dailyCap);

  const options: Record<
    SpendPolicyKind,
    { title: string; tag: string | null; body: string; warn: boolean }
  > = {
    owner_only: { title: a.ownerOnly, tag: a.ownerOnlyTag, body: a.ownerOnlyBody, warn: false },
    per_user_cap: { title: a.perUserCap, tag: null, body: a.perUserCapBody, warn: false },
    open: { title: a.open, tag: a.openTag, body: a.openBody, warn: true },
  };

  const failure = (error: unknown, fallback: string) => {
    const kind = error instanceof ApiError ? error.kind : 'unknown';
    return copy.errors[kind] ?? fallback;
  };

  async function saveRule(event: React.SyntheticEvent) {
    event.preventDefault();
    if (!result.ok || !result.body) {
      setShowProblems(true);
      return;
    }
    setBusy(true);
    setRuleMessage(null);
    try {
      await browserApi().putSpendPolicy(result.body);
      setSaved(result.body);
      setShowProblems(false);
      setRuleMessage({ tone: 'ok', text: a.saved });
    } catch (error) {
      setRuleMessage({ tone: 'error', text: failure(error, a.saveFailed) });
    } finally {
      setBusy(false);
    }
  }

  async function saveCap(next: number | null) {
    setBusy(true);
    setCapMessage(null);
    try {
      const done = await browserApi().setMonthlyCap(next);
      setSummary((s) => ({ ...s, cap: done.monthly_cap_usd }));
      setCapText(
        done.monthly_cap_usd === null ? '' : String(done.monthly_cap_usd).replace('.', ','),
      );
      setCapMessage({ tone: 'ok', text: t.capSaved });
    } catch (error) {
      setCapMessage({ tone: 'error', text: failure(error, copy.settings.saveFailed) });
    } finally {
      setBusy(false);
    }
  }

  const parsedCap = parseCapInput(capText);

  async function decide(item: NotificationItem, approve: boolean) {
    setDeciding(item.id);
    setApprovalMessage(null);
    try {
      const api = browserApi();
      if (!approve) await api.rejectRequest(item.id);
      else {
        const done = await api.approveRequest(item.id);
        const gen =
          typeof item.payload.generation_id === 'string' ? item.payload.generation_id : '';
        let text = copy.collab.bell.noRun;
        if (done.project_slug && gen) {
          try {
            await api.runGeneration(done.project_slug, gen);
            text = copy.collab.bell.ranAfterApproval;
          } catch {
            // The run can be refused (network off); the yes stands.
          }
        }
        setApprovalMessage({ tone: 'ok', text });
        setSummary(await api.spendSummary());
      }
      setApprovals((list) => list.filter((entry) => entry.id !== item.id));
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setApprovalMessage({ tone: 'error', text: copy.errors[kind] ?? copy.settings.saveFailed });
    } finally {
      setDeciding(null);
    }
  }

  const month = new Intl.DateTimeFormat(locale, { month: 'long', timeZone: 'UTC' }).format(
    new Date(`${summary.month}-01T00:00:00Z`),
  );
  const mine = props.today.find((row) => row.member_id === props.meMemberId)?.spent ?? 0;
  const mineMeter = capMeter(mine, dailyCap);
  const rule = options[inForce];

  // ── Main column ─────────────────────────────────────────────────────────
  const monthPanel = (
    <Panel
      title={fmt(t.monthTitle, { month })}
      aside={
        props.projectHref ? (
          <a
            href={props.projectHref}
            className="text-fg-muted hover:text-fg inline-flex items-center gap-1 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent rounded-sm"
          >
            {t.openProject}
            <ArrowUpRight className="size-3.5" aria-hidden="true" />
          </a>
        ) : null
      }
    >
      <CapBar
        spent={summary.committed}
        cap={summary.cap}
        locale={locale}
        copy={copy.settings.meter}
        big
      />
      <dl className="border-border mt-5 grid grid-cols-1 gap-4 border-t pt-4 @xl:grid-cols-3">
        <Stat label={t.estimated} value={money(summary.estimated_total)} />
        <Stat label={t.actual} value={money(summary.actual_total)} />
        <Stat
          label={t.pending}
          value={money(summary.pending_estimated)}
          tone={summary.pending_estimated > 0 ? 'warn' : undefined}
        />
      </dl>
    </Panel>
  );

  const ruleForm = (
    <form onSubmit={saveRule} className="flex flex-col gap-5">
      <Panel title={a.ruleLabel}>
        <fieldset disabled={!isOwner || busy} className="min-w-0 border-0 p-0">
          <legend className="sr-only">{a.ruleLabel}</legend>
          <div className="flex flex-col gap-2.5">
            {SPEND_POLICIES.map((kind) => {
              const option = options[kind];
              const chosen = form.policy === kind;
              return (
                <label
                  key={kind}
                  className={cn(
                    'focus-within:ring-accent flex gap-3.5 rounded-md border px-4 py-3.5 focus-within:ring-2',
                    chosen ? 'border-accent bg-accent-soft' : 'border-border hover:bg-surface-2/60',
                    isOwner ? 'cursor-pointer' : 'cursor-default',
                  )}
                >
                  <input
                    type="radio"
                    name="spend-policy"
                    value={kind}
                    checked={chosen}
                    onChange={() => setForm((f) => ({ ...f, policy: kind }))}
                    className="sr-only"
                  />
                  <span
                    aria-hidden="true"
                    className={cn(
                      'mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full border-2',
                      chosen ? 'border-accent' : 'border-control-border',
                    )}
                  >
                    {chosen ? <span className="bg-accent size-2.5 rounded-full" /> : null}
                  </span>
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
                      <span className="text-sm font-medium">{option.title}</span>
                      {option.tag ? (
                        <span
                          className={cn(
                            'inline-flex items-center gap-1 text-xs',
                            option.warn ? 'text-warn' : 'text-fg-muted',
                          )}
                        >
                          {option.warn ? (
                            <TriangleAlert className="size-3.5" aria-hidden="true" />
                          ) : null}
                          {option.tag}
                        </span>
                      ) : null}
                      {chosen ? (
                        <span className="text-accent inline-flex items-center gap-1 text-xs">
                          <Check className="size-3.5" aria-hidden="true" />
                          {a.chosen}
                        </span>
                      ) : null}
                    </span>
                    <span className="text-fg-muted mt-1 block text-[0.8125rem] leading-snug">
                      {option.body}
                    </span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>
      </Panel>

      <Panel title={t.peopleTitle}>
        <fieldset
          disabled={!isOwner || busy || !caps}
          className={cn('min-w-0 border-0 p-0', !caps && 'opacity-60')}
        >
          <legend className="sr-only">{a.capsLabel}</legend>
          <div className="grid gap-4 @xl:grid-cols-2">
            <div>
              <Label htmlFor="spend-usd" className="normal-case tracking-normal text-[0.8125rem]">
                {a.dailyUsd}
              </Label>
              <div className="relative">
                <Input
                  id="spend-usd"
                  inputMode="decimal"
                  autoComplete="off"
                  className="data-mono pr-8"
                  value={form.dailyUsd}
                  onChange={(event) => setForm((f) => ({ ...f, dailyUsd: event.target.value }))}
                  aria-describedby="spend-usd-hint"
                />
                <span
                  aria-hidden="true"
                  className="text-fg-muted pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-sm"
                >
                  $
                </span>
              </div>
              <p id="spend-usd-hint" className="text-fg-muted mt-1.5 text-xs">
                {a.dailyUsdHint}
              </p>
            </div>
            <div>
              <Label htmlFor="spend-msgs" className="normal-case tracking-normal text-[0.8125rem]">
                {a.assistantDaily}
              </Label>
              <Input
                id="spend-msgs"
                inputMode="numeric"
                autoComplete="off"
                className="data-mono"
                value={form.assistantDaily}
                onChange={(event) => setForm((f) => ({ ...f, assistantDaily: event.target.value }))}
                aria-describedby="spend-msgs-hint"
              />
              <p id="spend-msgs-hint" className="text-fg-muted mt-1.5 text-xs">
                {a.assistantDailyHint}
              </p>
            </div>
          </div>
        </fieldset>

        {isOwner && people.length > 0 ? (
          <div className="mt-5 overflow-x-auto">
            <table className="w-full min-w-[28rem] text-left text-sm">
              <caption className="sr-only">{t.peopleTitle}</caption>
              <thead>
                <tr className="text-fg-muted bg-surface-2 text-[0.8125rem]">
                  <th scope="col" className="rounded-l-md px-3 py-2 font-normal">
                    {t.colPerson}
                  </th>
                  <th scope="col" className="px-3 py-2 font-normal">
                    {t.colRole}
                  </th>
                  <th scope="col" className="px-3 py-2 font-normal">
                    {t.colCap}
                  </th>
                  <th scope="col" className="rounded-r-md px-3 py-2 font-normal">
                    {t.colToday}
                  </th>
                </tr>
              </thead>
              <tbody className="divide-border divide-y">
                {people.map((row) => {
                  const view = STATUS_TEXT[row.status];
                  const Icon = view.icon;
                  const text =
                    row.status === 'readonly'
                      ? t.statusReadonly
                      : row.status === 'near'
                        ? fmt(t.statusNear, { spent: money(row.spent) })
                        : row.status === 'full'
                          ? fmt(t.statusFull, { spent: money(row.spent) })
                          : row.status === 'spends'
                            ? fmt(t.statusToday, { spent: money(row.spent) })
                            : fmt(t.statusToday, { spent: money(row.spent) });
                  return (
                    <tr key={row.key}>
                      <td className="px-3 py-2.5">
                        <span className="flex items-center gap-2.5">
                          <PersonAvatar id={row.key} name={row.name} email={row.email} size={28} />
                          <span className="truncate">{row.name}</span>
                        </span>
                      </td>
                      <td className="text-fg-muted px-3 py-2.5">{copy.roles[row.role]}</td>
                      <td className="data-mono px-3 py-2.5">
                        {row.cap === null ? '—' : money(row.cap)}
                      </td>
                      <td className={cn('px-3 py-2.5', TONE_CLASS[view.tone])}>
                        <span className="inline-flex items-center gap-1.5">
                          <Icon className="size-4 shrink-0" aria-hidden="true" />
                          {text}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        <p className="text-fg-muted mt-4 text-xs leading-relaxed">{a.note}</p>
      </Panel>

      {showProblems && result.problems.length > 0 ? (
        <ul role="alert" className="text-destructive text-sm">
          {result.problems.map((problem) => (
            <li key={problem}>{a.problems[problem]}</li>
          ))}
        </ul>
      ) : null}
      <div className="flex flex-wrap items-center justify-end gap-3">
        <div className="mr-auto min-w-0">
          <Feedback message={ruleMessage} />
        </div>
        <Button
          type="button"
          variant="ghost"
          disabled={!changed || busy}
          onClick={() => {
            setForm(spendFormFrom(saved, props.effective));
            setShowProblems(false);
            setRuleMessage(null);
          }}
        >
          {copy.common.discardChanges}
        </Button>
        <Button type="submit" disabled={busy || !changed}>
          <Check aria-hidden="true" />
          {busy ? a.saving : a.save}
        </Button>
      </div>
    </form>
  );

  const readerMain = (
    <>
      <Panel title={t.mineTitle}>
        {inForce === 'per_user_cap' && dailyCap !== null ? (
          <>
            <p className="font-display flex flex-wrap items-baseline gap-x-2 text-3xl font-medium">
              <span className={mineMeter.state === 'ok' ? '' : 'text-warn'}>
                {money(mine)} / {money(dailyCap)}
              </span>
              {mineMeter.state === 'full' ? (
                <span className="text-warn text-sm font-normal">{t.spentOut}</span>
              ) : null}
            </p>
            <div
              role="progressbar"
              aria-label={t.mineTitle}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(mineMeter.pct)}
              className="bg-surface-2 mt-3 h-1.5 overflow-hidden rounded-full"
            >
              <div
                className={cn(
                  'h-full rounded-full',
                  mineMeter.state === 'ok' ? 'bg-accent' : 'bg-warn',
                )}
                style={{ width: `${mineMeter.pct}%` }}
              />
            </div>
            {mineMeter.state !== 'ok' ? (
              <p className="mt-3 flex items-start gap-2 text-[0.8125rem] leading-relaxed">
                <CircleAlert className="text-warn mt-0.5 size-4 shrink-0" aria-hidden="true" />
                {copy.access.blocked.userCapBody}
              </p>
            ) : null}
          </>
        ) : (
          <p className="text-fg-muted text-sm leading-relaxed">
            {inForce === 'owner_only' ? copy.access.blocked.ownerOnlyBody : t.mineOpen}
          </p>
        )}
      </Panel>
      <Panel title={t.ruleTitle}>
        <p className="text-sm font-medium">{rule.title}</p>
        <p className="text-fg-muted mt-1 text-[0.8125rem] leading-snug">{rule.body}</p>
      </Panel>
    </>
  );

  // ── Side column ─────────────────────────────────────────────────────────
  const capPanel = isOwner ? (
    <Panel title={a.monthly}>
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (parsedCap !== 'invalid') void saveCap(parsedCap);
        }}
      >
        <div className="relative">
          <Label htmlFor="month-cap" className="sr-only">
            {a.monthly}
          </Label>
          <Input
            id="month-cap"
            inputMode="decimal"
            autoComplete="off"
            placeholder={copy.settings.keys.capPlaceholder}
            className="data-mono pr-20"
            aria-invalid={parsedCap === 'invalid' ? true : undefined}
            aria-describedby="month-cap-help"
            value={capText}
            onChange={(event) => {
              setCapText(event.target.value);
              setCapMessage(null);
            }}
          />
          <span
            aria-hidden="true"
            className="text-fg-muted pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-xs"
          >
            {t.perMonth}
          </span>
        </div>
        <p
          id="month-cap-help"
          className={cn(
            'text-[0.8125rem] leading-snug',
            parsedCap === 'invalid' ? 'text-destructive' : 'text-fg-muted',
          )}
        >
          {parsedCap === 'invalid' ? copy.settings.keys.capInvalid : t.capHelp}
        </p>
        <Feedback message={capMessage} />
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" variant="outline" disabled={busy || parsedCap === 'invalid'}>
            <Check aria-hidden="true" />
            {t.capSave}
          </Button>
          {summary.cap !== null ? (
            <Button
              type="button"
              variant="ghost"
              disabled={busy}
              onClick={() => void saveCap(null)}
            >
              {t.capRemove}
            </Button>
          ) : null}
        </div>
      </form>
    </Panel>
  ) : (
    <Panel title={a.monthly}>
      <p className="font-display text-3xl font-medium">
        {summary.cap === null ? copy.settings.meter.noCapTitle : money(summary.cap)}
      </p>
      <p className="text-fg-muted mt-2 text-[0.8125rem]">{t.setByOwner}</p>
    </Panel>
  );

  const approvalsPanel = isOwner ? (
    <Panel
      title={t.approvalsTitle}
      aside={
        approvals.length > 0 ? (
          <StatusBadge tone="warn">{plural(locale, t.requests, approvals.length)}</StatusBadge>
        ) : null
      }
    >
      {approvals.length === 0 ? (
        <p className="text-fg-muted text-[0.8125rem]">{t.noApprovals}</p>
      ) : (
        <ul className="flex flex-col gap-4">
          {approvals.map((item) => {
            const cost = requestCost(item.payload, locale);
            return (
              <li key={item.id}>
                <div className="flex items-start gap-3">
                  <PersonAvatar id={item.by?.member_id ?? item.id} name={item.by?.name} size={32} />
                  <div className="min-w-0">
                    <p className="text-sm leading-snug">
                      {notificationTitle(item, copy.collab, locale, false)}
                    </p>
                    <p className="text-fg-muted mt-0.5 text-xs">
                      {[item.project?.title, relativeTime(item.created_at, new Date(), locale)]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                  </div>
                </div>
                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                  <Button
                    variant="outline"
                    disabled={deciding === item.id}
                    onClick={() => void decide(item, true)}
                  >
                    <Check aria-hidden="true" />
                    {cost ? fmt(t.approve, { cost }) : copy.collab.bell.approveNoCost}
                  </Button>
                  <Button
                    variant="ghost"
                    disabled={deciding === item.id}
                    onClick={() => void decide(item, false)}
                  >
                    <X aria-hidden="true" />
                    {copy.collab.bell.reject}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {approvalMessage ? (
        <div className="mt-3">
          <Feedback message={approvalMessage} />
        </div>
      ) : null}
    </Panel>
  ) : null;

  return (
    <div className="flex flex-col gap-5">
      {!isOwner ? (
        <div className="bg-surface-2 flex items-start gap-3 rounded-[var(--radius)] px-5 py-4">
          <Lock className="text-fg-muted mt-0.5 size-[1.125rem] shrink-0" aria-hidden="true" />
          <div>
            <p className="text-sm font-medium">{t.readerTitle}</p>
            <p className="text-fg-muted mt-0.5 text-[0.8125rem] leading-snug">{t.readerBody}</p>
          </div>
        </div>
      ) : null}
      <div className="grid items-start gap-5 @3xl:grid-cols-[minmax(0,1fr)_17.6rem]">
        <div className="flex min-w-0 flex-col gap-5">
          {isOwner ? (
            <>
              {monthPanel}
              {ruleForm}
            </>
          ) : (
            readerMain
          )}
        </div>
        <aside className="flex min-w-0 flex-col gap-5">
          {capPanel}
          {approvalsPanel}
        </aside>
      </div>
    </div>
  );
}
