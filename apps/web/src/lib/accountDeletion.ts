// SPDX-License-Identifier: AGPL-3.0-or-later
// Deleting your own account (docs/account-deletion.md): what the API answers and the two
// decisions the dialog takes. Relative imports carry `.ts` so the node test runner can load it.

export interface DeletionBlocker {
  /** `sole_owner`, `instance_workspace`, `subscription_active`, `billing_unchecked`, or a newer one. */
  code: string;
  workspace_id: string | null;
  workspace_name: string | null;
}

export interface DeletionPreview {
  email: string;
  blockers: DeletionBlocker[];
  /** Workspaces that go with the account: the person is alone in them. */
  deletes: { id: string; name: string }[];
  /** Workspaces the person only leaves. */
  leaves: { id: string; name: string }[];
}

export const BLOCKER_KEYS = [
  'sole_owner',
  'instance_workspace',
  'subscription_active',
  'billing_unchecked',
] as const;
export type BlockerKey = (typeof BLOCKER_KEYS)[number] | 'other';

/** The catalogue entry of a blocker: an edition may answer a code this web does not know. */
export const blockerKey = (code: string): BlockerKey =>
  (BLOCKER_KEYS as readonly string[]).includes(code) ? (code as BlockerKey) : 'other';

/** The typed confirmation: the account's own email, ignoring case and stray spaces. */
export const confirmsAccount = (typed: string, email: string): boolean =>
  email.trim() !== '' && typed.trim().toLowerCase() === email.trim().toLowerCase();

/** Only a workspace the person can act on gets a «go to its team» button. */
export const teamTarget = (blocker: DeletionBlocker): string | null =>
  blocker.code === 'sole_owner' ? blocker.workspace_id : null;

/** What a failed deletion means. A refusal (409, 422) changed nothing. Anything else (a lost
 * connection, a gateway error) may have happened after the commit: only the API can tell, by
 * refusing the session that went with the account. */
export type DeletionFailure = 'refused' | 'deleted' | 'unknown';

export async function afterFailedDeletion(
  status: number,
  whoAmI: () => Promise<unknown>,
  statusOf: (error: unknown) => number,
): Promise<DeletionFailure> {
  if (status === 409 || status === 422) return 'refused';
  if (status === 401) return 'deleted';
  try {
    await whoAmI();
    return 'refused';
  } catch (error) {
    return statusOf(error) === 401 ? 'deleted' : 'unknown';
  }
}
