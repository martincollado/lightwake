// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE, LOCALES } from './i18n/index.ts';
import {
  canWriteSupport,
  fromPath,
  listBadge,
  messageWhen,
  returnsAfterSignIn,
  SUPPORT_KINDS,
  type SupportThread,
  threadBadge,
} from './support.ts';

const ticket = {
  id: 't1',
  kind: 'problem' as const,
  subject: 'No se guarda el orden',
  status: 'new' as const,
  created_at: '2026-12-03T17:20:00Z',
  last_activity_at: '2026-12-04T09:05:00Z',
  messages: 2,
  unread: false,
};

test('the list badge: an unread answer outranks the status, but not a resolved one', () => {
  assert.equal(listBadge({ status: 'in_progress', unread: true }), 'answered');
  assert.equal(listBadge({ status: 'new', unread: false }), 'new');
  assert.equal(listBadge({ status: 'resolved', unread: true }), 'resolved');
});

test('the thread badge reads the last message: the GET has just marked it read', () => {
  const thread = (
    sender: 'user' | 'staff',
    status: 'new' | 'in_progress' | 'resolved',
  ): SupportThread => ({
    ticket: { ...ticket, status, unread: false },
    messages: [
      { id: 'm1', sender: 'user', body: 'hola', created_at: ticket.created_at },
      { id: 'm2', sender, body: 'respuesta', created_at: ticket.last_activity_at },
    ],
  });
  assert.equal(threadBadge(thread('staff', 'in_progress')), 'answered');
  assert.equal(threadBadge(thread('user', 'in_progress')), 'in_progress');
  assert.equal(threadBadge(thread('staff', 'resolved')), 'resolved');
});

test('the page a ticket was written from is a studio path, never a URL or support itself', () => {
  assert.equal(fromPath('/p/faro/montaje'), '/p/faro/montaje');
  assert.equal(fromPath('/ayuda/contacto'), '/ayuda/contacto');
  assert.equal(fromPath('https://evil.example'), null);
  assert.equal(fromPath('//evil.example'), null);
  assert.equal(fromPath('/cuenta/soporte/nueva'), null);
  assert.equal(fromPath(''), null);
  assert.equal(fromPath(null), null);
});

test('only support pages bring a signed-out person back after Entrar', () => {
  assert.equal(returnsAfterSignIn('/cuenta/soporte'), true);
  assert.equal(returnsAfterSignIn('/cuenta/soporte/nueva'), true);
  assert.equal(returnsAfterSignIn('/cuenta/soportes'), false);
  assert.equal(returnsAfterSignIn('/cuenta'), false);
  assert.equal(returnsAfterSignIn('/p/faro'), false);
});

test('a client cannot write to support (no bell for the answer)', () => {
  assert.equal(canWriteSupport({ role: 'client' }), false);
  assert.equal(canWriteSupport({ role: 'viewer' }), true);
  assert.equal(canWriteSupport(null), true);
});

test('a message says «hoy» for today and the day otherwise', () => {
  const now = new Date('2026-12-04T12:00:00Z');
  assert.equal(messageWhen('2026-12-04T10:05:00Z', now, 'es', 'hoy', 'UTC'), 'hoy · 10:05');
  assert.equal(messageWhen('2026-12-03T18:20:00Z', now, 'es', 'hoy', 'UTC'), '3 dic · 18:20');
});

test('every kind and badge has words in every locale', () => {
  for (const locale of LOCALES) {
    const s = CATALOGUE[locale].support;
    for (const kind of SUPPORT_KINDS) {
      assert.notEqual(s.kinds[kind].trim(), '');
      assert.notEqual(s.shortKinds[kind].trim(), '');
    }
    for (const badge of ['answered', 'in_progress', 'new', 'resolved'] as const)
      assert.notEqual(s.badges[badge].trim(), '');
  }
});
