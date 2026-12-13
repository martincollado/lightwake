// SPDX-License-Identifier: AGPL-3.0-or-later
// F5b · Settings → Integrations → «Keys for other products». English block; the shape comes from
// spaceKeys.es.ts.
import type { spaceKeysEs } from './spaceKeys.es.ts';

export const spaceKeysEn: typeof spaceKeysEs = {
  title: 'Keys for other products',
  intro:
    'A key lets another product, such as Aerset, create projects in this space from a brief. It only creates new projects: it reads nothing of what you already have. Only the owner manages them.',
  createTitle: 'Create a key',
  name: 'Name',
  namePlaceholder: 'Aerset',
  quota: 'Projects a month',
  create: 'Create key',
  listTitle: 'Keys in this space',
  activeCount: { one: '{n} active', other: '{n} active' },
  colName: 'Name',
  colPrefix: 'Prefix',
  colQuota: 'This month',
  colLastUsed: 'Last used',
  quotaOf: '{used} of {limit}',
  resetsOn: 'Renews on {date}',
  neverUsed: 'Never',
  usedOn: '{date}',
  revoke: 'Revoke',
  revokeLabel: 'Revoke the key {name}',
  revokeConfirm:
    'The key «{name}» stops working right now and the other product cannot create more projects with it. The projects it already created stay.',
  revokeKey: 'Revoke key',
  cancel: 'Cancel',
  freshTitle: 'Key «{name}» created',
  freshBody:
    'Paste it into Aerset now: it is not shown again. If you lose it, revoke it and create another.',
  keyField: 'Key',
  copyKey: 'Copy key',
  copied: 'Copied',
  copyByHand: 'Copy it by hand',
  done: "I've saved it",
  emptyTitle: 'No keys yet',
  emptyBody: 'Create one to connect Aerset to this space.',
  tooManyTitle: 'Ten keys are already active',
  tooMany: 'Revoke one you do not use to create another.',
};
