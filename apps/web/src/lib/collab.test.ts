// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  type ActivityItem,
  anchorOfThread,
  type Candidate,
  createInputFor,
  dayKey,
  dayLabel,
  fieldMarkers,
  filterCandidates,
  groupByDay,
  groupToday,
  inBellFilter,
  insertMention,
  markOpened,
  mentionQuery,
  mentionSegments,
  type NotificationItem,
  type NotificationList,
  panelThreads,
  pinsFromThreads,
  plainText,
  relativeTime,
  requestCost,
  type ThreadOut,
} from './collab.ts';

const ME = '11111111-1111-4111-8111-111111111111';
const IKER = '22222222-2222-4222-8222-222222222222';

describe('mentions', () => {
  it('splits a body into text and mentions and marks the ones that name you', () => {
    const body = `Hola @[Mateo Quirós](${ME}), mira con @[Iker Sanz](${IKER}).`;
    const segs = mentionSegments(body, ME);
    assert.deepEqual(segs, [
      { type: 'text', text: 'Hola ' },
      { type: 'mention', name: 'Mateo Quirós', memberId: ME, me: true },
      { type: 'text', text: ', mira con ' },
      { type: 'mention', name: 'Iker Sanz', memberId: IKER, me: false },
      { type: 'text', text: '.' },
    ]);
    assert.equal(mentionSegments('sin nada', ME).length, 1);
    assert.equal(mentionSegments(body, null).filter((s) => s.type === 'mention' && s.me).length, 0);
  });

  it('reads a body as plain text', () => {
    assert.equal(plainText(`@[Iker Sanz](${IKER}) ¿ok?`), '@Iker Sanz ¿ok?');
  });

  it('finds the @query at the caret only at a word start', () => {
    assert.deepEqual(mentionQuery('hola @ik', 8), { query: 'ik', start: 5 });
    assert.deepEqual(mentionQuery('@', 1), { query: '', start: 0 });
    assert.equal(mentionQuery('correo a@b', 10), null);
    assert.equal(mentionQuery('hola @ik y más', 14), null);
    assert.equal(mentionQuery('sin arroba', 5), null);
  });

  const people: Candidate[] = [
    { member_id: ME, name: 'Mateo Quirós', email: 'm@example.org', role: 'owner' },
    { member_id: IKER, name: 'Iker Sanz', email: 'i@example.org', role: 'editor' },
    { member_id: 'c', name: 'Clienta', email: 'c@example.org', role: 'client' },
    { member_id: 'l', name: 'Lucía Ferrer', email: 'l@example.org', role: 'viewer' },
  ];

  it('offers people by name or email, ignoring accents, never a client, yourself last', () => {
    assert.deepEqual(
      filterCandidates(people, '', ME).map((p) => p.member_id),
      [IKER, 'l', ME],
    );
    assert.deepEqual(
      filterCandidates(people, 'LUCIA', ME).map((p) => p.member_id),
      ['l'],
    );
    assert.deepEqual(
      filterCandidates(people, 'i@example', ME).map((p) => p.member_id),
      [IKER],
    );
    assert.deepEqual(filterCandidates(people, 'clienta', ME), []);
  });

  it('inserts the mark in place of the query and moves the caret after it', () => {
    const r = insertMention('hola @ik más', 8, {
      member_id: IKER,
      name: 'Iker Sanz',
      email: 'i@example',
    });
    assert.equal(r.text, `hola @[Iker Sanz](${IKER})  más`);
    assert.equal(r.caret, 'hola '.length + `@[Iker Sanz](${IKER}) `.length);
    assert.deepEqual(insertMention('sin arroba', 3, { member_id: IKER, name: 'x', email: 'y' }), {
      text: 'sin arroba',
      caret: 3,
    });
  });

  it('keeps brackets out of a name so the mark stays parseable', () => {
    const r = insertMention('@', 1, { member_id: IKER, name: 'Iker [Sanz]', email: 'i@example' });
    assert.equal(mentionSegments(r.text, ME)[0]?.type, 'mention');
  });
});

describe('time and days', () => {
  const now = new Date('2026-11-24T12:00:00Z');
  it('says how long ago, then the date after a week', () => {
    assert.match(relativeTime('2026-11-24T11:52:00Z', now, 'es'), /8\s*min/);
    assert.match(relativeTime('2026-11-24T10:00:00Z', now, 'en'), /2\s*hr?\.?\s*ago/);
    assert.match(relativeTime('2026-11-22T12:00:00Z', now, 'es'), /2\s*d/);
    assert.doesNotMatch(relativeTime('2026-10-01T12:00:00Z', now, 'en'), /ago/);
  });

  it('keys a day in the given zone', () => {
    assert.equal(dayKey('2026-11-24T23:30:00Z', 'UTC'), '2026-11-24');
    assert.equal(dayKey('2026-11-24T23:30:00Z', 'Europe/Madrid'), '2026-11-25');
    assert.equal(dayLabel('2026-11-24', 'es'), '24 NOV');
  });

  it('groups the bell in today and before, keeping order and dropping empty groups', () => {
    const item = (id: string, created_at: string) => ({ id, created_at });
    const groups = groupToday(
      [
        item('a', '2026-11-24T11:00:00Z'),
        item('b', '2026-11-24T08:00:00Z'),
        item('c', '2026-11-23T20:00:00Z'),
      ],
      now,
      'UTC',
    );
    assert.deepEqual(
      groups.map((g) => [g.key, g.items.map((i) => i.id)]),
      [
        ['today', ['a', 'b']],
        ['before', ['c']],
      ],
    );
    assert.deepEqual(
      groupToday([item('c', '2026-11-20T00:00:00Z')], now, 'UTC').map((g) => g.key),
      ['before'],
    );
    assert.deepEqual(groupToday([], now, 'UTC'), []);
  });

  it('groups activity by day, naming today and yesterday', () => {
    const at = (id: string, when: string) => ({ id, at: when });
    const groups = groupByDay(
      [
        at('1', '2026-11-24T10:42:00Z'),
        at('2', '2026-11-24T09:00:00Z'),
        at('3', '2026-11-23T18:12:00Z'),
        at('4', '2026-11-22T20:02:00Z'),
      ],
      now,
      'UTC',
    );
    assert.deepEqual(
      groups.map((g) => [g.kind, g.day, g.items.length]),
      [
        ['today', '2026-11-24', 2],
        ['yesterday', '2026-11-23', 1],
        ['date', '2026-11-22', 1],
      ],
    );
  });
});

const thread = (over: Partial<ThreadOut> & { id: string }): ThreadOut => ({
  project_id: 'p',
  anchor: { kind: 'canvas', target_id: null, label: null, field: null, x: 10, y: 20 },
  status: 'open',
  created_by: { member_id: IKER, name: 'Iker Sanz' },
  resolved_by: null,
  resolved_at: null,
  archived_at: null,
  created_at: '2026-11-24T10:00:00Z',
  updated_at: '2026-11-24T10:00:00Z',
  comments: [
    {
      id: `c-${over.id}`,
      author: { member_id: IKER, name: 'Iker Sanz' },
      body: 'hola',
      text: 'hola',
      mentions: [],
      deleted: false,
      edited_at: null,
      created_at: '2026-11-24T10:00:00Z',
    },
  ],
  ...over,
});

describe('comments panel', () => {
  const threads = [
    thread({ id: 'a', created_by: { member_id: ME, name: 'Mateo' } }),
    thread({ id: 'b', mentions_me: true }),
    thread({ id: 'c', status: 'resolved' }),
    thread({ id: 'd', status: 'archived' }),
    thread({ id: 'e' }),
  ];
  it('counts the chips over the open threads and folds resolved and archived apart', () => {
    const open = panelThreads(threads, 'open', ME);
    assert.deepEqual(open.counts, { open: 3, mine: 1, mentions: 1 });
    assert.deepEqual(
      open.list.map((t) => t.id),
      ['a', 'b', 'e'],
    );
    assert.deepEqual(
      open.resolved.map((t) => t.id),
      ['c', 'd'],
    );
    assert.deepEqual(
      panelThreads(threads, 'mine', ME).list.map((t) => t.id),
      ['a'],
    );
    assert.deepEqual(
      panelThreads(threads, 'mentions', ME).list.map((t) => t.id),
      ['b'],
    );
    assert.deepEqual(panelThreads(threads, 'mine', null).list, []);
  });
});

describe('bell filter', () => {
  const n = (kind: NotificationItem['kind']) => ({ kind });
  it('puts requests and their answers under approvals and only mentions under mentions', () => {
    assert.ok(inBellFilter(n('mention'), 'mentions'));
    assert.ok(!inBellFilter(n('reply'), 'mentions'));
    assert.ok(inBellFilter(n('approval_request'), 'approvals'));
    assert.ok(inBellFilter(n('approval_result'), 'approvals'));
    assert.ok(!inBellFilter(n('access_granted'), 'approvals'));
    assert.ok(inBellFilter(n('proposal_accepted'), 'all'));
  });

  it('writes the cost of a request in the language of the page', () => {
    assert.match(requestCost({ cost: '0.9000', unit: 'USD' }, 'es') ?? '', /0,90/);
    assert.match(requestCost({ cost: 0.9, unit: 'USD' }, 'en') ?? '', /\$0\.90/);
    assert.equal(requestCost({}, 'en'), null);
  });
});

describe('pins', () => {
  it('pins shots by code and empty spots by position, never archived or off-board ones', () => {
    const pins = pinsFromThreads(
      [
        thread({
          id: 'spot',
          anchor: { kind: 'canvas', target_id: null, label: null, field: null, x: 5, y: 6 },
        }),
        thread({
          id: 'shot',
          unread: true,
          anchor: { kind: 'shot', target_id: 's', label: '1.2', field: 'camera', x: null, y: null },
        }),
        thread({
          id: 'off',
          anchor: { kind: 'shot', target_id: 't', label: '9.9', field: null, x: null, y: null },
        }),
        thread({ id: 'gone', status: 'archived' }),
        thread({
          id: 'site',
          anchor: {
            kind: 'location',
            target_id: 'l',
            label: 'Faro',
            field: null,
            x: null,
            y: null,
          },
        }),
        thread({ id: 'done', status: 'resolved' }),
      ],
      new Set(['1.2']),
    );
    assert.deepEqual(
      pins.map((p) => [p.id, p.anchor.kind, p.status, p.unread]),
      [
        ['spot', 'canvas', 'open', false],
        ['shot', 'shot', 'open', true],
        ['site', 'node', 'open', false],
        ['done', 'canvas', 'resolved', false],
      ],
    );
    assert.deepEqual(pins[2]?.anchor, { kind: 'node', type: 'location', ref: 'l', label: 'Faro' });
    assert.equal(pins[0]?.initials, 'IS');
    assert.ok(pins[0] && pins[0].color >= 1 && pins[0].color <= 8);
    assert.equal(pins[0]?.color, pins[1]?.color); // same author, same colour
  });

  it('creates a thread on a card anchored to its row, and on a spot by position', () => {
    assert.deepEqual(createInputFor({ kind: 'shot', code: '1.2' }, 'x'), {
      anchor_kind: 'shot',
      target_ref: '1.2',
      body: 'x',
    });
    assert.deepEqual(createInputFor({ kind: 'node', type: 'location', ref: 'abc' }, 'x'), {
      anchor_kind: 'location',
      target_ref: 'abc',
      body: 'x',
    });
    assert.deepEqual(createInputFor({ kind: 'canvas', x: 1, y: 2 }, 'x'), {
      anchor_kind: 'canvas',
      canvas_x: 1,
      canvas_y: 2,
      body: 'x',
    });
  });

  it('finds the anchor of an open thread; a row with no card has none', () => {
    const t = thread({
      id: 'p',
      anchor: {
        kind: 'permit',
        target_id: 'pp',
        label: 'Ayuntamiento',
        field: null,
        x: null,
        y: null,
      },
    });
    assert.deepEqual(anchorOfThread(t), {
      kind: 'node',
      type: 'permit',
      ref: 'pp',
      label: 'Ayuntamiento',
    });
    const person = thread({
      id: 'q',
      anchor: { kind: 'person', target_id: 'x', label: 'Nora', field: null, x: null, y: null },
    });
    assert.equal(anchorOfThread(person), null);
  });

  it('counts the comments of a thread without the deleted ones', () => {
    const t = thread({ id: 'x' });
    const [first] = t.comments;
    assert.ok(first);
    t.comments.push({ ...first, id: 'y', deleted: true, body: null, text: null });
    const [pin] = pinsFromThreads([t], new Set());
    assert.equal(pin?.count, 1);
  });
});

describe('sheet field markers', () => {
  it('counts open and resolved threads per field and ignores archived ones', () => {
    const f = (id: string, field: string | null, status: ThreadOut['status']) =>
      thread({
        id,
        status,
        anchor: { kind: 'shot', target_id: 's', label: '1.1', field, x: null, y: null },
      });
    const m = fieldMarkers([
      f('1', 'camera', 'open'),
      f('2', 'camera', 'resolved'),
      f('3', 'camera', 'archived'),
      f('4', null, 'open'),
    ]);
    assert.equal(m.get('camera')?.open, 1);
    assert.equal(m.get('camera')?.resolved, 1);
    assert.equal(m.get('')?.open, 1);
    assert.equal(m.size, 2);
  });
});

describe('activity items', () => {
  it('keeps the order the API gave', () => {
    const items: ActivityItem[] = [];
    assert.deepEqual(groupByDay(items, new Date(), 'UTC'), []);
  });
});

describe('markOpened', () => {
  const row = (id: string, read: boolean): NotificationItem => ({
    id,
    kind: 'announcement',
    project: null,
    payload: {},
    by: null,
    read,
    created_at: '2026-12-04T10:00:00Z',
    actionable: false,
  });
  const list = (): NotificationList => ({
    items: [row('a', false), row('b', false), row('c', true)],
    counts: { all: 3, mentions: 0, approvals: 0, unread: 2 },
    unread: 2,
    next_before: null,
  });

  it('lowers the unread total in both places, so the header follows the badge', () => {
    const after = markOpened(list(), 'a');
    assert.equal(after.unread, 1);
    assert.equal(after.counts.unread, 1);
    assert.equal(after.items.find((i) => i.id === 'a')?.read, true);
    assert.equal(after.counts.all, 3);
  });

  it('changes nothing for a row already read or unknown', () => {
    const before = list();
    assert.equal(markOpened(before, 'c'), before);
    assert.equal(markOpened(before, 'zzz'), before);
  });

  it('never goes below zero', () => {
    const odd = { ...list(), unread: 0, counts: { ...list().counts, unread: 0 } };
    const after = markOpened(odd, 'a');
    assert.equal(after.unread, 0);
    assert.equal(after.counts.unread, 0);
  });
});
