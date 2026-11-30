// SPDX-License-Identifier: AGPL-3.0-or-later
// "Topes de hoy por persona" (E90e): who is under which daily limit and what each has spent today.
// The API has one daily limit for the whole workspace (`per_user_daily_usd`, ADR-038 §2) and what
// each person committed today (`/v1/spend/today`, UTC); this joins them with the member list.
// Readers and clients never spend. Pure, so the status of each row is tested without a browser.
import { type CapState, capMeter } from './capMeter.ts';
import type { Member, Role, SpendPolicyKind } from './types.ts';

export type PersonStatus = 'spends' | 'near' | 'full' | 'readonly' | 'free' | 'noLimit';

export interface PersonRow {
  key: string;
  name: string;
  email: string;
  role: Role;
  /** The daily limit that applies to this person; null when there is none. */
  cap: number | null;
  spent: number;
  status: PersonStatus;
}

const STATE_TO_STATUS: Record<CapState, PersonStatus> = {
  nocap: 'noLimit',
  ok: 'spends',
  near: 'near',
  full: 'full',
};

/** Editors and readers (the owner is limited by the month, not per person), by name. */
export function personRows(
  members: Member[],
  today: { member_id: string | null; spent: number }[],
  policy: SpendPolicyKind,
  dailyCap: number | null,
): PersonRow[] {
  const spentBy = new Map(today.map((row) => [row.member_id, row.spent]));
  return members
    .filter((m) => m.role !== 'owner')
    .map((m): PersonRow => {
      const spent = (m.id ? spentBy.get(m.id) : undefined) ?? 0;
      const base = {
        key: m.id ?? m.user_id ?? m.email,
        name: m.name ?? m.email,
        email: m.email,
        role: m.role,
        spent,
      };
      if (m.role !== 'editor') return { ...base, cap: null, status: 'readonly' };
      if (policy === 'open') return { ...base, cap: null, status: 'free' };
      if (policy === 'owner_only') return { ...base, cap: null, status: 'noLimit' };
      return { ...base, cap: dailyCap, status: STATE_TO_STATUS[capMeter(spent, dailyCap).state] };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}
