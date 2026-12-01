// SPDX-License-Identifier: AGPL-3.0-or-later
// E97 · Plan dialogs: change plan (month or year, from the Cloud catalogue) and buy credits. Names,
// prices and amounts are drawn only from the service's answer. Choosing one asks the service for a
// Stripe Checkout address and goes there; a failure stays inside the dialog.
import { useEffect, useState } from 'react';
import {
  CloudError,
  type CloudPlan,
  type CreditPack,
  displayCents,
  errorKind,
  formatCents,
  type Interval,
  type PlansPayload,
  planPrice,
  type TaxView,
  taxView,
} from '../../lib/billing.ts';
import { creditsCheckout, subscriptionCheckout } from '../../lib/cloudApi.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';

export type PlanCopy = Pick<Messages, 'account' | 'common'>;

interface Shared {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The catalogue, or null while it is not loaded (a failed load shows the error and a retry). */
  plans: PlansPayload | null;
  plansError: boolean;
  onRetryPlans: () => void;
  workspaceId: string;
  locale: Locale;
  copy: PlanCopy;
}

/** The tax's name: the service's own wording, else the locale's default. */
export function taxName(plans: PlansPayload, copy: PlanCopy): string {
  return taxView(plans).label ?? copy.account.billing.plan.taxName;
}

function useCheckout(copy: PlanCopy) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const messages = copy.account.billing.error;
  // Coming back from Stripe with the back button restores this page as it was left: unlock it.
  useEffect(() => {
    const unlock = (event: PageTransitionEvent) => {
      if (event.persisted) setBusy(null);
    };
    window.addEventListener('pageshow', unlock);
    return () => window.removeEventListener('pageshow', unlock);
  }, []);
  async function go(id: string, start: () => Promise<string>) {
    setBusy(id);
    setError(null);
    try {
      window.location.assign(await start());
    } catch (e) {
      setError(messages[e instanceof CloudError ? errorKind(e.status) : 'generic']);
      setBusy(null);
    }
  }
  return { busy, error, go };
}

function Status({
  plans,
  plansError,
  onRetryPlans,
  copy,
}: Pick<Shared, 'plans' | 'plansError' | 'onRetryPlans' | 'copy'>) {
  if (plansError) {
    return (
      <div className="mt-4 flex flex-col items-start gap-3">
        <p role="alert" className="text-destructive text-sm">
          {copy.account.billing.error.generic}
        </p>
        <Button type="button" variant="outline" onClick={onRetryPlans}>
          {copy.common.retry}
        </Button>
      </div>
    );
  }
  if (!plans) return <p className="text-fg-muted mt-4 text-sm">{copy.common.loading}</p>;
  return null;
}

function TaxNote({
  tax,
  taxName,
  copy,
}: {
  tax: TaxView;
  taxName: string;
  copy: { taxIncluded: string; taxExcluded: string; taxFinal: string };
}) {
  return (
    <p className="text-fg-muted mt-3 text-[0.8125rem]">
      {tax.mode === 'none' ? copy.taxExcluded : fmt(copy.taxIncluded, { tax: taxName })}
      {tax.mode === 'gross' ? ` ${copy.taxFinal}` : ''}
    </p>
  );
}

export function ChangePlanDialog({
  currentPlanId,
  subscribed,
  ...shared
}: Shared & { currentPlanId: string | null; subscribed: boolean }) {
  const { open, onOpenChange, plans, workspaceId, locale, copy } = shared;
  const t = copy.account.billing.changeDialog;
  const [interval, setInterval] = useState<Interval>('month');
  const { busy, error, go } = useCheckout(copy);
  return (
    <Dialog open={open} onOpenChange={(next) => (busy ? undefined : onOpenChange(next))}>
      <DialogContent closeLabel={copy.common.close} className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>{t.title}</DialogTitle>
        <DialogDescription>{t.body}</DialogDescription>
        <Status {...shared} />
        {plans && subscribed && (
          <p className="border-border mt-4 rounded-md border p-3 text-[0.8125rem]">
            {t.subscribed}
          </p>
        )}
        {plans && (
          <>
            <div role="radiogroup" aria-label={t.interval} className="mt-4 flex gap-2">
              {(['month', 'year'] as const).map((value) => (
                <Button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={interval === value}
                  variant={interval === value ? 'default' : 'outline'}
                  size="sm"
                  disabled={busy !== null}
                  onClick={() => setInterval(value)}
                >
                  {t[value]}
                </Button>
              ))}
            </div>
            {plans.plans.length === 0 ? (
              <p className="text-fg-muted mt-4 text-sm">{t.empty}</p>
            ) : (
              <ul className="mt-4 flex flex-col gap-3">
                {plans.plans.map((plan) => (
                  <PlanRow
                    key={plan.id}
                    plan={plan}
                    interval={interval}
                    currency={plans.currency}
                    tax={taxView(plans)}
                    current={subscribed && plan.id === currentPlanId}
                    locked={subscribed}
                    busy={busy}
                    locale={locale}
                    copy={copy}
                    onChoose={() =>
                      go(plan.id, () => subscriptionCheckout(workspaceId, plan.id, interval))
                    }
                  />
                ))}
              </ul>
            )}
            <TaxNote tax={taxView(plans)} taxName={taxName(plans, copy)} copy={t} />
          </>
        )}
        {error && (
          <p role="alert" className="text-destructive mt-3 text-sm">
            {error}
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}

function PlanRow({
  plan,
  interval,
  currency,
  tax,
  current,
  locked,
  busy,
  locale,
  copy,
  onChoose,
}: {
  plan: CloudPlan;
  interval: Interval;
  currency: string;
  tax: TaxView;
  current: boolean;
  locked: boolean;
  busy: string | null;
  locale: Locale;
  copy: PlanCopy;
  onChoose: () => void;
}) {
  const t = copy.account.billing.changeDialog;
  const cents = planPrice(plan, interval);
  const parts = [
    plan.editor_seats !== null ? plural(locale, t.seats, plan.editor_seats) : null,
    plan.active_projects !== null ? plural(locale, t.projects, plan.active_projects) : null,
  ].filter((part): part is string => part !== null);
  const working = busy === plan.id;
  return (
    <li className="border-border flex items-center gap-3 rounded-md border p-3">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium break-words">{plan.name}</p>
        {parts.length > 0 && <p className="text-fg-muted text-[0.8125rem]">{parts.join(' · ')}</p>}
        <p className="text-sm">
          {cents === null
            ? t.unavailable
            : fmt(interval === 'year' ? t.perYear : t.perMonth, {
                price: formatCents(locale, displayCents(cents, tax), currency),
              })}
        </p>
      </div>
      <Button
        type="button"
        variant={current ? 'outline' : 'default'}
        disabled={current || locked || cents === null || busy !== null}
        onClick={onChoose}
      >
        {working ? t.working : current ? t.current : t.choose}
      </Button>
    </li>
  );
}

export function BuyCreditsDialog(shared: Shared) {
  const { open, onOpenChange, plans, workspaceId, locale, copy } = shared;
  const t = copy.account.billing.creditsDialog;
  const { busy, error, go } = useCheckout(copy);
  return (
    <Dialog open={open} onOpenChange={(next) => (busy ? undefined : onOpenChange(next))}>
      <DialogContent closeLabel={copy.common.close} className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>{t.title}</DialogTitle>
        <DialogDescription>{t.body}</DialogDescription>
        <Status {...shared} />
        {plans &&
          (plans.credit_packs.length === 0 ? (
            <p className="text-fg-muted mt-4 text-sm">{t.empty}</p>
          ) : (
            <ul className="mt-4 flex flex-col gap-3">
              {plans.credit_packs.map((pack) => (
                <PackRow
                  key={pack.id}
                  pack={pack}
                  currency={plans.currency}
                  tax={taxView(plans)}
                  busy={busy}
                  locale={locale}
                  copy={copy}
                  onChoose={() => go(pack.id, () => creditsCheckout(workspaceId, pack.id))}
                />
              ))}
            </ul>
          ))}
        {plans && <TaxNote tax={taxView(plans)} taxName={taxName(plans, copy)} copy={t} />}
        {error && (
          <p role="alert" className="text-destructive mt-3 text-sm">
            {error}
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}

function PackRow({
  pack,
  currency,
  tax,
  busy,
  locale,
  copy,
  onChoose,
}: {
  pack: CreditPack;
  currency: string;
  tax: TaxView;
  busy: string | null;
  locale: Locale;
  copy: PlanCopy;
  onChoose: () => void;
}) {
  const t = copy.account.billing.creditsDialog;
  const credits = copy.account.billing.credits;
  return (
    <li className="border-border flex items-center gap-3 rounded-md border p-3">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium break-words">{pack.name}</p>
        <p className="text-fg-muted text-[0.8125rem]">
          {plural(locale, credits.amount, pack.credits)}
          {pack.expires_months ? ` · ${plural(locale, t.expires, pack.expires_months)}` : ''}
        </p>
        <p className="text-sm">
          {formatCents(locale, displayCents(pack.price_cents, tax), currency)}
        </p>
      </div>
      <Button type="button" disabled={busy !== null} onClick={onChoose}>
        {busy === pack.id ? t.working : t.buy}
      </Button>
    </li>
  );
}
