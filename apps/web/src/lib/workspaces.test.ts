// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  cleanName,
  createRow,
  currentWorkspace,
  projectCountLabel,
  rowAction,
  showSwitcher,
  switcherModel,
  type WorkspaceItem,
  workspaceInitials,
} from './workspaces.ts';

const ws = (id: string, active = false, role: WorkspaceItem['role'] = 'owner'): WorkspaceItem => ({
  id,
  name: id,
  role,
  active,
  project_count: 0,
});

test('the switcher needs more than one workspace', () => {
  assert.equal(showSwitcher(null), false);
  assert.equal(showSwitcher([]), false);
  assert.equal(showSwitcher([ws('a', true)]), false);
  assert.equal(showSwitcher([ws('a', true), ws('b')]), true);
});

test('the current workspace is the active one, else the one /me names', () => {
  const list = [ws('a'), ws('b', true)];
  assert.equal(currentWorkspace(list, 'a')?.id, 'b');
  assert.equal(currentWorkspace([ws('a'), ws('b')], 'b')?.id, 'b');
  assert.equal(currentWorkspace([], 'a'), null);
});

test('initials follow the monograms of the design', () => {
  assert.equal(workspaceInitials('Estudio Quirós'), 'EQ');
  assert.equal(workspaceInitials('Fundación Mareas'), 'FM');
  assert.equal(workspaceInitials('Ruta del faro · cliente'), 'RF');
  assert.equal(workspaceInitials('Marea'), 'MA');
  assert.equal(workspaceInitials('  óscar  '), 'ÓS');
  assert.equal(workspaceInitials('   '), '?');
  assert.equal(workspaceInitials('---'), '?');
});

test('the project count picks singular or plural', () => {
  const copy = { one: '{n} proyecto', other: '{n} proyectos' };
  assert.equal(projectCountLabel(1, copy), '1 proyecto');
  assert.equal(projectCountLabel(0, copy), '0 proyectos');
  assert.equal(projectCountLabel(11, copy), '11 proyectos');
});

test('the create row: owners get it, dimmed when the edition cannot; others never', () => {
  const edition = 'community';
  assert.deepEqual(createRow({ role: 'owner', canCreate: true, edition }), { kind: 'available' });
  assert.deepEqual(createRow({ role: 'owner', canCreate: false, edition }), {
    kind: 'locked',
    edition: 'community',
  });
  assert.deepEqual(createRow({ role: 'owner', canCreate: undefined, edition: undefined }), {
    kind: 'locked',
    edition: 'community',
  });
  for (const role of ['editor', 'viewer', 'client'] as const) {
    assert.deepEqual(createRow({ role, canCreate: true, edition }), { kind: 'hidden' });
  }
  assert.deepEqual(createRow({ role: null, canCreate: true, edition }), { kind: 'hidden' });
});

test('cleanName collapses spaces', () => {
  assert.equal(cleanName('  Estudio   Marea '), 'Estudio Marea');
  assert.equal(cleanName('   '), '');
});

test('switcherModel is null for a failed or empty list, or no current one', () => {
  const me = { role: 'owner' as const, workspace: { id: 'a' }, edition: 'community' };
  assert.equal(switcherModel(null, me), null);
  assert.equal(switcherModel([], me), null);
  assert.equal(switcherModel([ws('x'), ws('y')], null), null);
});

test('one workspace still gives a row (single mode); two or more give the selector', () => {
  const me = {
    role: 'owner' as const,
    workspace: { id: 'a' },
    edition: 'enterprise',
    can_create_workspace: true,
  };
  const one = switcherModel([ws('a', true)], me);
  assert.equal(one?.mode, 'single');
  assert.deepEqual(one?.create, { kind: 'available' });
  assert.equal(switcherModel([ws('a', true), ws('b')], me)?.mode, 'multi');
});

test('single mode: no lock row when the edition cannot create or the person is not owner', () => {
  const base = { workspace: { id: 'a' }, edition: 'community' };
  const locked = switcherModel([ws('a', true)], {
    ...base,
    role: 'owner',
    can_create_workspace: false,
  });
  assert.deepEqual(locked?.create, { kind: 'hidden' });
  const editor = switcherModel([ws('a', true, 'editor')], {
    ...base,
    role: 'editor',
    can_create_workspace: true,
  });
  assert.deepEqual(editor?.create, { kind: 'hidden' });
  // with 2+ the locked row stays, as before
  const multi = switcherModel([ws('a', true), ws('b')], {
    ...base,
    role: 'owner',
    can_create_workspace: false,
  });
  assert.deepEqual(multi?.create, { kind: 'locked', edition: 'community' });
});

test('rowAction: menu on desktop, dialog on a phone, none when it cannot create', () => {
  const available = { kind: 'available' } as const;
  const hidden = { kind: 'hidden' } as const;
  const locked = { kind: 'locked', edition: 'community' } as const;
  assert.equal(rowAction('single', available, false), 'menu');
  assert.equal(rowAction('single', available, true), 'dialog');
  assert.equal(rowAction('single', hidden, false), 'none');
  assert.equal(rowAction('single', hidden, true), 'none');
  assert.equal(rowAction('single', locked, false), 'none');
  for (const mobile of [false, true]) {
    assert.equal(rowAction('multi', available, mobile), 'menu');
    assert.equal(rowAction('multi', hidden, mobile), 'menu');
  }
});

test('switcherModel carries the current workspace and the state of the create row', () => {
  const me = {
    role: 'owner' as const,
    workspace: { id: 'b' },
    edition: 'enterprise',
    can_create_workspace: true,
  };
  const model = switcherModel([ws('a'), ws('b', true)], me);
  assert.equal(model?.current.id, 'b');
  assert.equal(model?.items.length, 2);
  assert.deepEqual(model?.create, { kind: 'available' });
  const locked = switcherModel([ws('a'), ws('b', true)], { ...me, can_create_workspace: false });
  assert.deepEqual(locked?.create, { kind: 'locked', edition: 'enterprise' });
});
