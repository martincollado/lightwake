// SPDX-License-Identifier: AGPL-3.0-or-later
// An account or workspace suspended by an operator (ADR-054). Provisional wording: the owner reviews it.
import type { suspendedEs } from './suspended.es.ts';

export const suspendedEn: typeof suspendedEs = {
  account: {
    title: 'Account suspended',
    body: 'An administrator has suspended this account. Your data is kept, but you cannot sign in for now.',
  },
  workspace: {
    title: 'Workspace suspended',
    body: 'An administrator has suspended this workspace. Its data is kept, but nobody can get in for now.',
  },
  contact: 'If you think this is a mistake, write to {email}.',
  noContact: 'If you think this is a mistake, contact whoever runs this instance.',
  retry: 'Try again',
  signIn: 'Sign in with another account',
  switchTitle: 'Switch to another workspace',
  suspendedTag: 'Suspended',
  switchFailed: 'Could not switch workspace. Try again.',
};
