// SPDX-License-Identifier: AGPL-3.0-or-later
// E97 · Cuenta → Plan y facturación (Cloud, workspace owner): the current plan and its status, what
// the plan's limits allow and how much is used, and the AI credits. Everything is read in the
// browser from the Cloud service (same origin, session cookie, workspace header); the numbers,
// names and prices are the service's. The buttons go to Stripe: change plan and buy credits through
// Checkout, manage payment and invoices through the customer portal (another tab).
import {
  CircleAlert,
  CircleCheck,
  CircleHelp,
  CirclePause,
  Clock,
  ExternalLink,
  Info,
  Plus,
  Repeat,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  type CheckoutReturn,
  CloudError,
  displayCents,
  errorKind,
  formatCents,
  formatCount,
  formatGb,
  hasPaidSubscription,
  meterView,
  type PlansPayload,
  percentOf,
  type StatusTone,
  subscriptionStatus,
  taxView,
  type UsageMeter,
  type UsagePayload,
} from '../../lib/billing.ts';
import { cloudRequest, portalUrl } from '../../lib/cloudApi.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Panel } from '../settings/Panel.tsx';
import { Button } from '../ui/button.tsx';
import { BuyCreditsDialog, ChangePlanDialog, taxName } from './PlanDialogs.tsx';

export type PlanBillingCopy = Pick<Messages, 'account' | 'common'>;

/** After a successful checkout the webhook needs a moment: look again once, a few seconds later. */
const REFRESH_AFTER_SUCCESS_MS = 4000;

const TONE_BADGE: Record<StatusTone, string> = {
  ok: 'border-accent text-accent',
  warn: 'border-warn text-warn',
  bad: 'border-destructive text-destructive',
  neutral: 'border-border text-fg-muted',
};
const TONE_ICON = { ok: CircleCheck, warn: Clock, bad: CircleAlert, neutral: CircleHelp } as const;

function Meter({
  label,
  value,
  text,
  warn,
}: {
  label: string;
  value: number;
  text: string;
  warn: boolean;
}) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span>{label}</span>
        <span className="text-fg-muted data-mono text-[0.8125rem]">{text}</span>
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(value)}
        aria-valuetext={text}
        className="bg-surface-2 mt-2 h-1.5 overflow-hidden rounded-full"
      >
        <div
          className={cn('h-full rounded-full', warn ? 'bg-warn' : 'bg-accent')}
          style={{ width: `${value}%` }}
        />
      </div>
    </div>
  );
}

export default function PlanBilling({
  workspaceId,
  locale,
  checkout,
  copy,
}: {
  workspaceId: string;
  locale: Locale;
  /** Where Stripe sent the person back from, if they just came back. */
  checkout: CheckoutReturn | null;
  copy: PlanBillingCopy;
}) {
  const t = copy.account.billing;
  const [usage, setUsage] = useState<UsagePayload | null>(null);
  const [failure, setFailure] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [plans, setPlans] = useState<PlansPayload | null>(null);
  const [plansError, setPlansError] = useState(false);
  const [changeOpen, setChangeOpen] = useState(false);
  const [creditsOpen, setCreditsOpen] = useState(false);
  const [portalBusy, setPortalBusy] = useState(false);
  const [portalError, setPortalError] = useState<string | null>(null);
  const [banner, setBanner] = useState<CheckoutReturn | null>(checkout);
  const alive = useRef(true);

  const loadPlans = useCallback(async () => {
    setPlansError(false);
    try {
      const next = await cloudRequest<PlansPayload>('/cloud/plans', workspaceId);
      if (alive.current) setPlans(next);
    } catch {
      if (alive.current) setPlansError(true);
    }
  }, [workspaceId]);

  const loadUsage = useCallback(
    async (quiet = false) => {
      if (!quiet) {
        setLoading(true);
        setFailure(null);
      }
      try {
        const next = await cloudRequest<UsagePayload>('/cloud/usage', workspaceId);
        if (alive.current) setUsage(next);
      } catch (e) {
        if (alive.current && !quiet) setFailure(e instanceof CloudError ? e.status : 0);
      } finally {
        if (alive.current && !quiet) setLoading(false);
      }
    },
    [workspaceId],
  );

  useEffect(() => {
    alive.current = true;
    void loadUsage();
    void loadPlans();
    const timer =
      checkout === 'success'
        ? setTimeout(() => void loadUsage(true), REFRESH_AFTER_SUCCESS_MS)
        : null;
    return () => {
      alive.current = false;
      if (timer) clearTimeout(timer);
    };
  }, [checkout, loadUsage, loadPlans]);

  async function openPortal() {
    setPortalBusy(true);
    setPortalError(null);
    // The tab opens now, in the click, so a popup blocker lets it; it is pointed at Stripe after.
    const tab = window.open('', '_blank');
    if (tab) tab.opener = null;
    try {
      const url = await portalUrl(workspaceId);
      if (tab) tab.location.href = url;
      else window.location.assign(url);
    } catch (e) {
      tab?.close();
      setPortalError(t.error[e instanceof CloudError ? errorKind(e.status) : 'generic']);
    } finally {
      if (alive.current) setPortalBusy(false);
    }
  }

  if (loading) return <p className="text-fg-muted text-sm">{t.loading}</p>;
  if (!usage) {
    const kind = failure === null ? 'generic' : errorKind(failure);
    return (
      <div className="flex flex-col items-start gap-3" role="alert">
        <p className="text-sm">{t.error[kind]}</p>
        {kind === 'signin' ? (
          <a href="/entrar" className="text-fg text-sm underline underline-offset-4">
            {t.signIn}
          </a>
        ) : kind === 'owner' ? null : (
          <Button type="button" variant="outline" onClick={() => void loadUsage()}>
            {copy.common.retry}
          </Button>
        )}
      </div>
    );
  }

  const status = subscriptionStatus(usage.subscription_status, usage.trial_ends_at, new Date());
  const StatusIcon = TONE_ICON[status.tone];
  const days =
    status.daysLeft === null
      ? null
      : status.daysLeft === 0
        ? t.status.endsToday
        : plural(locale, t.status.daysLeft, status.daysLeft);
  const statusText = [t.status.label[status.id], days].filter(Boolean).join(' · ');
  const plan = plans?.plans.find((p) => p.id === usage.plan) ?? null;
  const subscribed = hasPaidSubscription(usage.subscription_status);
  // The service does not say whether a paid subscription is monthly or yearly, so a price is shown
  // only while there is none.
  const tax = plans ? taxView(plans) : null;
  const price =
    !subscribed && plan && plans && tax && plan.price_monthly_cents !== null
      ? fmt(t.plan.perMonth, {
          price: formatCents(locale, displayCents(plan.price_monthly_cents, tax), plans.currency),
        })
      : null;
  const credits = usage.ai_credits;
  const cap = credits.monthly_cap;
  const capMeter = cap === null ? null : meterView(credits.used_this_month, cap);
  const meterText = (meter: UsageMeter, format: (n: number) => string) =>
    meter.limit === null
      ? fmt(t.usage.unlimited, { used: format(meter.used) })
      : fmt(t.usage.of, { used: format(meter.used), limit: format(meter.limit) });
  const rows: { label: string; meter: UsageMeter; format: (n: number) => string }[] = [
    { label: t.usage.editors, meter: usage.editor_seats, format: (n) => formatCount(locale, n) },
    {
      label: t.usage.projects,
      meter: usage.active_projects,
      format: (n) => formatCount(locale, n),
    },
    { label: t.usage.storage, meter: usage.storage_bytes, format: (n) => formatGb(locale, n) },
  ];
  const reason = (
    credits.pause_reason === 'no_credits' || credits.pause_reason === 'cap_reached'
      ? t.credits.pausedReason[credits.pause_reason]
      : t.credits.pausedReason.other
  ) as string;

  return (
    <div className="flex flex-col gap-5">
      {banner && (
        <div
          role="status"
          className={cn(
            'flex items-start gap-2.5 rounded-[var(--radius)] border p-3 text-sm',
            banner === 'success' ? 'border-accent' : 'border-border text-fg-muted',
          )}
        >
          {banner === 'success' ? (
            <CircleCheck className="text-accent mt-0.5 size-4 shrink-0" aria-hidden="true" />
          ) : (
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          )}
          <p className="min-w-0 flex-1">{t.returned[banner]}</p>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-fg-muted hover:text-fg focus-visible:ring-accent rounded-sm text-[0.8125rem] outline-none focus-visible:ring-2"
          >
            {copy.common.close}
          </button>
        </div>
      )}
      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 @3xl:grid-cols-[minmax(0,1fr)_17.6rem]">
        <div className="flex min-w-0 flex-col gap-5">
          <Panel>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="label-mono">{t.plan.eyebrow}</p>
                <h3 className="font-display mt-1 text-2xl break-words">
                  {plan?.name ?? usage.plan ?? t.plan.noPlan}
                </h3>
              </div>
              <span
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[0.8125rem] font-medium',
                  TONE_BADGE[status.tone],
                )}
              >
                <StatusIcon className="size-3.5 shrink-0" aria-hidden="true" />
                {statusText}
              </span>
            </div>
            {price && (
              <p className="text-fg-muted mt-1 text-sm">
                {price}
                {plans && tax && tax.mode !== 'none'
                  ? ` · ${fmt(t.plan.taxIncluded, { tax: taxName(plans, copy) })}`
                  : ''}
              </p>
            )}
            <p className="text-fg-muted mt-4 max-w-3xl text-sm">{t.status.explain[status.id]}</p>
            <div className="mt-4 flex flex-wrap gap-3">
              <Button type="button" onClick={() => setChangeOpen(true)}>
                <Repeat aria-hidden="true" />
                {t.plan.change}
              </Button>
              <Button
                type="button"
                variant="outline"
                disabled={portalBusy}
                onClick={() => void openPortal()}
              >
                <ExternalLink aria-hidden="true" />
                {t.plan.portal}
              </Button>
            </div>
            {portalError && (
              <p role="alert" className="text-destructive mt-3 text-sm">
                {portalError}
              </p>
            )}
            <p className="text-fg-muted mt-4 text-[0.8125rem]">{t.plan.portalNote}</p>
          </Panel>
          <Panel title={t.usage.title}>
            <div className="flex flex-col gap-4">
              {rows.map((row) => {
                const view = meterView(row.meter.used, row.meter.limit);
                return (
                  <Meter
                    key={row.label}
                    label={row.label}
                    value={view.pct}
                    warn={view.warn}
                    text={meterText(row.meter, row.format)}
                  />
                );
              })}
            </div>
          </Panel>
        </div>
        <aside className="flex min-w-0 flex-col gap-4">
          <Panel title={t.credits.title}>
            {credits.paused && (
              <div className="border-warn text-warn mb-4 flex items-start gap-2 rounded-md border p-3 text-[0.8125rem]">
                <CirclePause className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <p role="status">{fmt(t.credits.paused, { reason })}</p>
              </div>
            )}
            {!credits.paused && credits.warning && (
              <div className="border-warn text-warn mb-4 flex items-start gap-2 rounded-md border p-3 text-[0.8125rem]">
                <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                <p>{t.credits.warning}</p>
              </div>
            )}
            <p className="text-fg-muted text-sm">{t.credits.balance}</p>
            <p className="font-display text-3xl">
              {plural(locale, t.credits.amount, credits.balance)}
            </p>
            <dl className="divide-border mt-4 divide-y text-sm">
              <div className="flex items-baseline justify-between gap-3 py-2">
                <dt className="text-fg-muted">{t.credits.used}</dt>
                <dd className="data-mono">{formatCount(locale, credits.used_this_month)}</dd>
              </div>
              <div className="flex items-baseline justify-between gap-3 py-2">
                <dt className="text-fg-muted">{t.credits.cap}</dt>
                <dd className="data-mono">
                  {cap === null ? t.credits.noCap : plural(locale, t.credits.amount, cap)}
                </dd>
              </div>
            </dl>
            {cap !== null && capMeter && (
              <div className="mt-1">
                <Meter
                  label={t.credits.capUse}
                  value={capMeter.pct}
                  warn={capMeter.warn}
                  text={`${percentOf(credits.used_this_month, cap)} %`}
                />
              </div>
            )}
            <Button type="button" className="mt-4" onClick={() => setCreditsOpen(true)}>
              <Plus aria-hidden="true" />
              {t.credits.buy}
            </Button>
            <p className="text-fg-muted mt-4 text-[0.8125rem]">
              {t.credits.noteBefore}{' '}
              <a
                href="/ajustes?s=spend"
                className="text-fg focus-visible:ring-accent rounded-sm underline underline-offset-4 outline-none focus-visible:ring-2"
              >
                {t.credits.noteLink}
              </a>
              .
            </p>
          </Panel>
        </aside>
      </div>
      <ChangePlanDialog
        open={changeOpen}
        onOpenChange={setChangeOpen}
        plans={plans}
        plansError={plansError}
        onRetryPlans={() => void loadPlans()}
        workspaceId={workspaceId}
        locale={locale}
        copy={copy}
        currentPlanId={usage.plan ?? null}
        subscribed={subscribed}
      />
      <BuyCreditsDialog
        open={creditsOpen}
        onOpenChange={setCreditsOpen}
        plans={plans}
        plansError={plansError}
        onRetryPlans={() => void loadPlans()}
        workspaceId={workspaceId}
        locale={locale}
        copy={copy}
      />
    </div>
  );
}
