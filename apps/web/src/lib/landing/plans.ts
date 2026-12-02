// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · Precios: what the pricing cards say, from the Cloud service's public catalogue
// (`GET /cloud/plans`). Every name and figure comes from that answer; nothing about plans or prices
// is written here, and an answer this code cannot read draws no section at all. Pure.
import {
  type CloudPlan,
  type CreditPack,
  displayCents,
  formatCents,
  formatCount,
  type PlansPayload,
  taxView,
} from '../billing.ts';
import type { FormatLocale } from '../format.ts';
import { fmt, type Messages, plural } from '../i18n/index.ts';

type Copy = Messages['landing']['pricing'];

/** What the catalogue adds to the fields the plan tab already reads. All optional. */
interface LandingPlan extends CloudPlan {
  one_time_ai_credits?: number | null;
  features?: string[] | null;
  audit_retention_days?: number | null;
  extra_editor_monthly_cents?: number | null;
}

interface LandingPayload extends PlansPayload {
  plans: LandingPlan[];
  trial?: { plan?: string | null; days?: number | null } | null;
  /** True when the service takes waitlist sign-ups right now. Absent: it does not. */
  waitlist?: boolean;
}

export interface PlanCard {
  id: string;
  name: string;
  /** The monthly price as shown, with its currency, or the word for free. */
  price: string;
  period: string;
  badge: string | null;
  highlight: boolean;
  lines: string[];
}

export interface PricingView {
  /** Section label: says the tax is included only when the shown prices do include it. */
  kicker: string;
  cards: PlanCard[];
  fine: string[];
}

const isCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0;

const limit = (value: unknown): boolean => value == null || isCount(value);

function isPlan(value: unknown): value is LandingPlan {
  if (typeof value !== 'object' || value === null) return false;
  const plan = value as Record<string, unknown>;
  return (
    typeof plan.id === 'string' &&
    typeof plan.name === 'string' &&
    plan.name.trim() !== '' &&
    limit(plan.price_monthly_cents) &&
    limit(plan.price_yearly_cents) &&
    // A plan billed only by the year has no monthly figure to show: it is left out, never drawn free.
    !(
      !plan.price_monthly_cents &&
      isCount(plan.price_yearly_cents) &&
      plan.price_yearly_cents > 0
    ) &&
    // The limits must be stated: a number, or null for "no limit". A missing one is not a promise.
    'editor_seats' in plan &&
    limit(plan.editor_seats) &&
    'active_projects' in plan &&
    limit(plan.active_projects) &&
    'storage_gb' in plan &&
    limit(plan.storage_gb) &&
    (plan.features == null ||
      (Array.isArray(plan.features) && plan.features.every((id) => typeof id === 'string')))
  );
}

function isPack(value: unknown): value is CreditPack {
  if (typeof value !== 'object' || value === null) return false;
  const pack = value as Record<string, unknown>;
  return isCount(pack.credits) && isCount(pack.price_cents);
}

/** The catalogue as the landing reads it, or null when the answer is not one. */
export function readCatalogue(raw: unknown): LandingPayload | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const body = raw as Record<string, unknown>;
  if (typeof body.currency !== 'string' || !/^[a-z]{3}$/i.test(body.currency)) return null;
  if (!Array.isArray(body.plans)) return null;
  const plans = body.plans.filter(isPlan);
  if (plans.length === 0) return null;
  const packs = Array.isArray(body.credit_packs) ? body.credit_packs.filter(isPack) : [];
  return { ...(body as unknown as LandingPayload), plans, credit_packs: packs };
}

function storage(gb: number, locale: FormatLocale, t: Copy): string {
  return gb >= 1000 && gb % 1000 === 0
    ? fmt(t.storageTb, { n: formatCount(locale, gb / 1000) })
    : fmt(t.storageGb, { n: formatCount(locale, gb) });
}

/** Whether the catalogue says the service takes waitlist sign-ups. */
export function waitlistOpen(raw: unknown): boolean {
  return readCatalogue(raw)?.waitlist === true;
}

/** The pricing section, or null when the catalogue cannot be read (the section is then left out). */
export function pricingView(raw: unknown, t: Copy, locale: FormatLocale): PricingView | null {
  const payload = readCatalogue(raw);
  if (!payload) return null;
  const tax = taxView(payload);
  const taxed = tax.mode !== 'none';
  const taxName = tax.label ?? t.taxFallback;
  const money = (cents: number) =>
    formatCents(locale, displayCents(cents, tax), payload.currency.toUpperCase());
  const trial = payload.trial ?? null;
  const features = t.features as Record<string, string>;

  const cards = payload.plans.map((plan): PlanCard => {
    const cents = plan.price_monthly_cents ?? 0;
    const free = cents === 0;
    const lines: string[] = [];
    const seats =
      plan.editor_seats == null ? t.editorsUnlimited : plural(locale, t.editors, plan.editor_seats);
    lines.push(
      isCount(plan.extra_editor_monthly_cents)
        ? `${seats} · ${fmt(t.extraEditor, { price: money(plan.extra_editor_monthly_cents) })}`
        : seats,
    );
    lines.push(
      plan.active_projects == null
        ? t.projectsUnlimited
        : plural(locale, t.projects, plan.active_projects),
    );
    lines.push(plan.storage_gb == null ? t.storageUnlimited : storage(plan.storage_gb, locale, t));
    if (isCount(plan.monthly_ai_credits) && plan.monthly_ai_credits > 0)
      lines.push(plural(locale, t.creditsMonthly, plan.monthly_ai_credits));
    else if (isCount(plan.one_time_ai_credits) && plan.one_time_ai_credits > 0)
      lines.push(plural(locale, t.creditsOnce, plan.one_time_ai_credits));
    for (const id of plan.features ?? []) {
      const label = Object.hasOwn(features, id) ? features[id] : undefined;
      if (label) lines.push(label);
    }
    if (isCount(plan.audit_retention_days) && plan.audit_retention_days > 0)
      lines.push(plural(locale, t.audit, plan.audit_retention_days));
    const onTrial = trial?.plan === plan.id && isCount(trial.days) && trial.days > 0;
    return {
      id: plan.id,
      name: plan.name,
      price: free ? t.free : money(cents),
      period: free ? t.forever : taxed ? fmt(t.perMonthTax, { tax: taxName }) : t.perMonth,
      badge: onTrial ? plural(locale, t.trialBadge, trial.days as number) : null,
      highlight: onTrial,
      lines,
    };
  });

  const fine = [t.fineViewers];
  if (taxed) fine.push(fmt(t.fineTax, { tax: taxName }));
  if (payload.credit_packs.length > 0) {
    const packs = payload.credit_packs
      .map((pack) =>
        fmt(t.packItem, {
          credits: formatCount(locale, pack.credits),
          price: money(pack.price_cents),
        }),
      )
      .join(', ');
    const months = payload.credit_packs.map((pack) => pack.expires_months);
    const same = months.every((value) => value === months[0]) ? months[0] : null;
    fine.push(
      isCount(same) && same > 0
        ? plural(locale, t.finePacksExpire, same, { packs })
        : fmt(t.finePacks, { packs }),
    );
  }
  fine.push(t.fineOpen);

  return { kicker: taxed ? fmt(t.kickerTax, { tax: taxName }) : t.kicker, cards, fine };
}
