// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  addableTeams,
  buildAccessRows,
  colorSlot,
  daysLeft,
  effectiveRole,
  elapsedSince,
  initialsOf,
  invitationLink,
  invitePayload,
  isCapped,
  isEmail,
  memberByEmail,
  minRole,
  spendFormChanged,
  spendFormFrom,
  validateSpendForm,
} from './access.ts';
import type { Invitation, ProjectAccess, Team } from './types.ts';

test('the effective role is the lower of the space role and the project role', () => {
  assert.equal(minRole('viewer', 'editor'), 'viewer');
  assert.equal(effectiveRole('editor', 'viewer'), 'viewer');
  assert.equal(effectiveRole('viewer', 'editor'), 'viewer');
  assert.equal(effectiveRole('client', 'editor'), 'client');
  assert.equal(isCapped('editor', 'viewer'), true);
  assert.equal(isCapped('editor', 'editor'), false);
});

const access: ProjectAccess = {
  project: 'faro',
  entries: [
    {
      id: 'e1',
      role: 'editor',
      kind: 'member',
      member_id: 'm-lucia',
      email: 'lucia@example.com',
      name: 'Lucía Ferrer',
      effective_role: 'editor',
    },
    {
      id: 'e2',
      role: 'editor',
      kind: 'member',
      member_id: 'm-nora',
      email: 'nora@example.com',
      name: 'Nora Vidal',
      effective_role: 'viewer',
    },
    {
      id: 'e3',
      role: 'editor',
      kind: 'team',
      team_id: 't-rodaje',
      team: 'Rodaje',
      members: [
        { id: 'm-iker', email: 'iker@example.com', name: 'Iker Sanz', effective_role: 'editor' },
        {
          id: 'm-lucia',
          email: 'lucia@example.com',
          name: 'Lucía Ferrer',
          effective_role: 'editor',
        },
      ],
    },
  ],
  people: [
    { member_id: 'm-mateo', email: 'mateo@example.com', name: 'Mateo Quirós', role: 'owner' },
    { member_id: 'm-lucia', email: 'lucia@example.com', name: 'Lucía Ferrer', role: 'editor' },
    { member_id: 'm-nora', email: 'nora@example.com', name: 'Nora Vidal', role: 'viewer' },
    { member_id: 'm-iker', email: 'iker@example.com', name: 'Iker Sanz', role: 'editor' },
  ],
};
const pending: Invitation[] = [
  {
    id: 'i1',
    email: 'pablo@example.com',
    role: 'client',
    team_id: null,
    project_id: 'p-faro',
    project_role: 'client',
    expires_at: '2026-11-29T00:00:00Z',
  },
  {
    id: 'i2',
    email: 'otra@example.com',
    role: 'viewer',
    team_id: null,
    project_id: 'p-otro',
    project_role: 'viewer',
    expires_at: '2026-11-29T00:00:00Z',
  },
];

test('the access list: owner first, people, teams, then this project invitations', () => {
  const rows = buildAccessRows(access, pending, 'p-faro');
  assert.deepEqual(
    rows.map((r) => `${r.kind}:${r.name}`),
    [
      'owner:Mateo Quirós',
      'person:Lucía Ferrer',
      'person:Nora Vidal',
      'person:Iker Sanz',
      'team:Rodaje',
      'invitation:pablo@example.com',
    ],
  );
});

test('a person with a direct entry and a team is direct and via the team', () => {
  const lucia = buildAccessRows(access, [], 'p-faro').find((r) => r.refId === 'm-lucia');
  assert.equal(lucia?.direct, true);
  assert.deepEqual(lucia?.viaTeams, ['Rodaje']);
  assert.equal(lucia?.entryId, 'e1');
});

test('a person only in through a team has no entry of their own to edit', () => {
  const iker = buildAccessRows(access, [], 'p-faro').find((r) => r.refId === 'm-iker');
  assert.equal(iker?.entryId, null);
  assert.equal(iker?.role, 'editor');
});

test('a person the space caps is flagged', () => {
  const rows = buildAccessRows(access, [], 'p-faro');
  const nora = rows.find((r) => r.refId === 'm-nora');
  assert.equal(nora?.role, 'editor');
  assert.equal(nora?.effective, 'viewer');
  assert.equal(nora?.capped, true);
  assert.equal(rows.find((r) => r.refId === 'm-lucia')?.capped, false);
});

test('the owner row has no project role and cannot be edited', () => {
  const owner = buildAccessRows(access, [], 'p-faro')[0];
  assert.equal(owner?.kind, 'owner');
  assert.equal(owner?.role, null);
  assert.equal(owner?.entryId, null);
});

test('teams already on the project are not offered again', () => {
  const teams: Team[] = [
    { id: 't-rodaje', name: 'Rodaje', members: [] },
    { id: 't-foto', name: 'Fotografía', members: [] },
  ];
  assert.deepEqual(
    addableTeams(teams, access).map((t) => t.id),
    ['t-foto'],
  );
});

test('an email finds the member who already has an account, ignoring case and spaces', () => {
  const members = [{ id: 'm1', email: 'Lucia@Example.com', name: null, role: 'editor' as const }];
  assert.equal(memberByEmail(members, '  lucia@example.com ')?.id, 'm1');
  assert.equal(memberByEmail(members, 'otra@example.com'), null);
});

test('email check and the invitation link', () => {
  assert.equal(isEmail('pablo.rey@example.com'), true);
  assert.equal(isEmail('pablo.rey@'), false);
  assert.equal(isEmail('a b@example.com'), false);
  assert.equal(
    invitationLink('https://lightwake.example/', 'ab-_c'),
    'https://lightwake.example/invitacion/ab-_c',
  );
  assert.equal(
    invitationLink('http://localhost:4321', 'a/b'),
    'http://localhost:4321/invitacion/a%2Fb',
  );
});

test('days left and time elapsed', () => {
  const now = new Date('2026-11-24T12:00:00Z');
  assert.equal(daysLeft('2026-11-29T12:00:00Z', now), 5);
  assert.equal(daysLeft('2026-11-24T13:00:00Z', now), 1);
  assert.equal(daysLeft('2026-11-20T00:00:00Z', now), 0);
  assert.equal(daysLeft(null, now), null);
  assert.deepEqual(elapsedSince('2026-11-24T11:59:30Z', now), { unit: 'minutes', n: 1 });
  assert.deepEqual(elapsedSince('2026-11-24T06:00:00Z', now), { unit: 'hours', n: 6 });
  assert.deepEqual(elapsedSince('2026-11-22T12:00:00Z', now), { unit: 'days', n: 2 });
  assert.equal(elapsedSince(undefined, now), null);
});

test('initials and a stable colour slot', () => {
  assert.equal(initialsOf('Lucía Ferrer'), 'LF');
  assert.equal(initialsOf('Mateo'), 'MA');
  assert.equal(initialsOf(null, 'nora.vidal@example.com'), 'NV');
  assert.equal(initialsOf('', ''), '?');
  assert.equal(colorSlot('m-lucia'), colorSlot('m-lucia'));
  for (const id of ['a', 'b', 'm-iker', 'zzzz']) {
    const slot = colorSlot(id);
    assert.ok(slot >= 1 && slot <= 8);
  }
});

test('spend form: owner only and open send no limits', () => {
  const owner = validateSpendForm({ policy: 'owner_only', dailyUsd: '5', assistantDaily: '3' });
  assert.deepEqual(owner.body, {
    policy: 'owner_only',
    per_user_daily_usd: null,
    assistant_per_user_daily: null,
  });
  assert.equal(validateSpendForm({ policy: 'open', dailyUsd: 'x', assistantDaily: '' }).ok, true);
});

test('spend form: a daily cap needs a number and accepts a comma', () => {
  const none = validateSpendForm({ policy: 'per_user_cap', dailyUsd: '', assistantDaily: '  ' });
  assert.deepEqual(none.problems, ['cap_needed']);
  const ok = validateSpendForm({ policy: 'per_user_cap', dailyUsd: '2,5', assistantDaily: '' });
  assert.deepEqual(ok.body, {
    policy: 'per_user_cap',
    per_user_daily_usd: 2.5,
    assistant_per_user_daily: null,
  });
  const both = validateSpendForm({ policy: 'per_user_cap', dailyUsd: '0', assistantDaily: '20' });
  assert.deepEqual(both.body, {
    policy: 'per_user_cap',
    per_user_daily_usd: 0,
    assistant_per_user_daily: 20,
  });
});

test('spend form: bad numbers are named', () => {
  assert.deepEqual(
    validateSpendForm({ policy: 'per_user_cap', dailyUsd: 'cinco', assistantDaily: '' }).problems,
    ['usd_invalid'],
  );
  assert.deepEqual(
    validateSpendForm({ policy: 'per_user_cap', dailyUsd: '-1', assistantDaily: '' }).problems,
    ['usd_range'],
  );
  assert.deepEqual(
    validateSpendForm({ policy: 'per_user_cap', dailyUsd: '100001', assistantDaily: '' }).problems,
    ['usd_range'],
  );
  assert.deepEqual(
    validateSpendForm({ policy: 'per_user_cap', dailyUsd: '', assistantDaily: '2,5' }).problems,
    ['assistant_invalid'],
  );
  assert.deepEqual(
    validateSpendForm({ policy: 'per_user_cap', dailyUsd: '1', assistantDaily: '-3' }).problems,
    ['assistant_range'],
  );
});

test('spend form: opens with the stored rule or what is in force, and notices changes', () => {
  assert.deepEqual(spendFormFrom(undefined, 'owner_only'), {
    policy: 'owner_only',
    dailyUsd: '',
    assistantDaily: '',
  });
  const stored = {
    policy: 'per_user_cap' as const,
    per_user_daily_usd: 5,
    assistant_per_user_daily: null,
  };
  const form = spendFormFrom(stored, 'per_user_cap');
  assert.deepEqual(form, { policy: 'per_user_cap', dailyUsd: '5', assistantDaily: '' });
  assert.equal(spendFormChanged(form, stored, 'per_user_cap'), false);
  assert.equal(spendFormChanged({ ...form, dailyUsd: '6' }, stored, 'per_user_cap'), true);
  assert.equal(spendFormChanged({ ...form, policy: 'open' }, stored, 'per_user_cap'), true);
  // limits typed under another rule do not count as a change
  const open = spendFormFrom(
    { policy: 'open', per_user_daily_usd: null, assistant_per_user_daily: null },
    'open',
  );
  assert.equal(
    spendFormChanged(
      { ...open, dailyUsd: '9' },
      { policy: 'open', per_user_daily_usd: null, assistant_per_user_daily: null },
      'open',
    ),
    false,
  );
});

test('colorSlot is the same FNV-1a as the API picks live colours from (pinned vectors)', () => {
  // mirrored in apps/api/tests/test_live_hub.py (index = slot - 1)
  assert.equal(colorSlot('00000000-0000-0000-0000-000000000000'), 2);
  assert.equal(colorSlot('3f2b8c1e-9d4a-4e7b-a1c5-0d6e8f9a2b34'), 8);
  assert.equal(colorSlot('member-1'), 2);
});

test('invitePayload sends the landing only when chosen, and the project role only with a project', () => {
  assert.deepEqual(invitePayload({ email: ' a@example.com ', role: 'viewer' }), {
    email: 'a@example.com',
    role: 'viewer',
  });
  assert.deepEqual(
    invitePayload({
      email: 'a@example.com',
      role: 'editor',
      teamId: '',
      projectId: '',
      projectRole: 'client',
    }),
    { email: 'a@example.com', role: 'editor' },
  );
  assert.deepEqual(
    invitePayload({
      email: 'a@example.com',
      role: 'editor',
      teamId: 't1',
      projectId: 'p1',
      projectRole: 'client',
    }),
    {
      email: 'a@example.com',
      role: 'editor',
      team_id: 't1',
      project_id: 'p1',
      project_role: 'client',
    },
  );
  assert.deepEqual(invitePayload({ email: 'a@example.com', role: 'client', projectId: 'p1' }), {
    email: 'a@example.com',
    role: 'client',
    project_id: 'p1',
    project_role: 'editor',
  });
});
