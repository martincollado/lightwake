// SPDX-License-Identifier: AGPL-3.0-or-later
// Account · deleting the account. English block; the shape comes from accountDeletion.es.ts so a
// missing key fails the build.
import type { accountDeletionEs } from './accountDeletion.es.ts';

export const accountDeletionEn: typeof accountDeletionEs = {
  title: 'Delete your account',
  body: 'It is deleted at once and cannot be undone.',
  open: 'Delete my account…',
  dialogTitle: 'Delete your account?',
  checking: 'Checking what will be deleted…',
  loadFailed: 'It could not be checked. Try again.',
  goes: 'This deletes your account and sessions, your MCP tokens and connections, your chats with the assistant, your private notes and the invitations sent to your email.',
  deletesWorkspaces:
    'You are the only person in these workspaces, so they are deleted whole, with their projects and files:',
  stays:
    'In shared workspaces, what you made stays for the others: projects and comments, without your name. The activity log is kept without your email.',
  retention:
    'Files are removed within hours. Backups and anything the law requires keeping follow the periods in the privacy policy.',
  confirmLabel: 'Type {email} to confirm',
  confirm: 'Delete my account for good',
  deleting: 'Deleting…',
  failed: 'The account could not be deleted. Nothing was removed.',
  unknown:
    'We cannot tell whether the account was deleted: the session expired or the connection was lost. Reload the page and sign in again if asked, to check.',
  blockedTitle: 'Before you delete your account',
  blockers: {
    sole_owner:
      'You are the only owner of “{workspace}” and other people are in it. Make someone else an owner in Settings › People, or remove the others.',
    instance_workspace:
      '“{workspace}” is the main workspace of this instance and there are other workspaces. Whoever runs the instance has to settle it.',
    subscription_active:
      '“{workspace}” has a subscription that renews. Cancel it in Settings › Plan and billing, then come back.',
    billing_unchecked:
      'Billing could not be checked, so nothing is deleted. Contact whoever runs the instance.',
    other: 'Something is pending in “{workspace}”. Contact whoever runs the instance.',
  },
  goToTeam: 'Go to the team of “{workspace}”',
  contact: 'Need help? Write to {email}.',
  deletedNotice: 'Your account has been deleted.',
  makeOwner: {
    title: 'Make {name} an owner?',
    body: 'They will control the whole workspace: people, settings and projects. It cannot be taken back from this screen.',
    confirm: 'Make owner',
  },
};
