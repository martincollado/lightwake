// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError } from './api.ts';
import { Autosave, type AutosaveOptions } from './useAutosave.ts';

interface Row {
  name: string;
  note: string;
  rev: string;
}
type Draft = { name: string; note: string };
type Patch = Partial<Draft>;

const staleError = () =>
  new ApiError({
    status: 409,
    title: 'stale',
    code: 'stale',
    current: { updated_at: '9' },
  });

function setup(over: Partial<AutosaveOptions<Draft, Row, Patch>> = {}) {
  const calls: (Patch & { expected_updated_at?: string })[] = [];
  const saved: Row[] = [];
  let stored: Row = { name: 'Patio', note: '', rev: '1' };
  const fail: unknown[] = [];
  const save = new Autosave<Draft, Row, Patch>({
    row: stored,
    delay: 5,
    draftOf: ({ name, note }) => ({ name, note }),
    patchOf: (field, draft, row) =>
      field === 'name' && !draft.name
        ? { ok: false, message: 'name' }
        : { ok: true, patch: draft[field] === row[field] ? {} : { [field]: draft[field] } },
    revisionOf: (row) => row.rev,
    save: async (patch) => {
      calls.push(patch);
      const error = fail.shift();
      if (error) throw error;
      const { expected_updated_at: _at, ...changes } = patch;
      stored = { ...stored, ...changes, rev: String(Number(stored.rev) + 1) };
      return stored;
    },
    reload: async () => ({ name: 'Theirs', note: 'x', rev: '9' }),
    describe: () => 'failed',
    onSaved: (row) => saved.push(row),
    ...over,
  });
  return { save, calls, saved, fail };
}

const pause = () => new Promise((resolve) => setTimeout(resolve, 20));

test('text is saved once after a pause, with the revision it was read at', async () => {
  const { save, calls } = setup();
  save.set('name', 'P');
  save.set('name', 'Pa');
  assert.equal(save.snapshot().status, 'pending');
  assert.equal(calls.length, 0);
  await pause();
  assert.deepEqual(calls, [{ name: 'Pa', expected_updated_at: '1' }]);
  assert.equal(save.snapshot().status, 'saved');
  save.set('note', 'n', true);
  await save.flush();
  assert.deepEqual(calls[1], { note: 'n', expected_updated_at: '2' });
});

test('a choice saves at once and flush saves waiting text; no change sends nothing', async () => {
  const { save, calls } = setup();
  save.set('note', 'now', true);
  assert.equal(calls.length, 1);
  await save.flush();
  save.set('name', 'Huerta');
  assert.equal(await save.flush(), true);
  assert.equal(calls.length, 2);
  save.set('name', 'x');
  save.set('name', 'Huerta');
  await save.flush();
  assert.equal(calls.length, 2);
});

test('what is typed while a save runs goes out after it, against the new revision', async () => {
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const sent: unknown[] = [];
  let rev = 1;
  const { save } = setup({
    save: async (patch) => {
      sent.push(patch);
      if (sent.length === 1) await gate;
      rev += 1;
      return { name: 'a', note: '', ...patch, rev: String(rev) };
    },
  });
  save.set('name', 'a', true);
  save.set('name', 'ab', true);
  release();
  assert.equal(await save.flush(), true);
  assert.deepEqual(sent, [
    { name: 'a', expected_updated_at: '1' },
    { name: 'ab', expected_updated_at: '2' },
  ]);
});

test('a failure keeps what was typed and retry sends it', async () => {
  const { save, calls, fail } = setup();
  fail.push(new Error('down'));
  save.set('name', 'Huerta', true);
  assert.equal(await save.flush(), false);
  assert.equal(save.snapshot().status, 'error');
  assert.equal(save.snapshot().draft.name, 'Huerta');
  assert.equal(save.dirty, true);
  await save.retry();
  assert.equal(save.snapshot().status, 'saved');
  assert.equal(calls.length, 2);
});

test('text that cannot be saved is reported and does not hold back other fields', async () => {
  const { save, calls } = setup();
  save.set('name', '');
  save.set('note', 'n');
  assert.equal(await save.flush(), false);
  assert.deepEqual(calls, [{ note: 'n', expected_updated_at: '1' }]);
  assert.equal(save.snapshot().invalid.name, 'name');
  assert.equal(save.snapshot().status, 'idle');
});

test('a stale answer overwrites nothing until the person chooses', async () => {
  const { save, calls, fail } = setup();
  fail.push(staleError());
  save.set('note', 'mine', true);
  await save.flush();
  assert.equal(save.snapshot().status, 'stale');
  save.set('name', 'also mine', true);
  await save.flush();
  assert.equal(calls.length, 1);
  await save.keepMine();
  assert.deepEqual(calls[1], { note: 'mine', name: 'also mine', expected_updated_at: '9' });
  assert.equal(save.snapshot().status, 'saved');
});

test('«use theirs» shows the stored row and drops what was pending', async () => {
  const { save, calls, fail } = setup();
  fail.push(staleError());
  save.set('note', 'mine', true);
  await save.flush();
  await save.takeTheirs();
  assert.deepEqual(save.snapshot().draft, { name: 'Theirs', note: 'x' });
  assert.equal(save.dirty, false);
  assert.equal(calls.length, 1);
});

test("a 'blur' field waits for the flush, however long the pause", async () => {
  const { save, calls } = setup();
  save.set('name', 'Hu', 'blur');
  await pause();
  assert.equal(calls.length, 0);
  assert.equal(save.dirty, true);
  await save.flush();
  assert.equal(calls.length, 1);
});

test('adopting a fresh row keeps what is waiting and shows the rest', async () => {
  const { save, calls } = setup();
  save.set('name', 'Mine', 'blur');
  save.adopt({ name: 'Patio', note: 'their note', rev: '5' });
  assert.deepEqual(save.snapshot().draft, { name: 'Mine', note: 'their note' });
  await save.flush();
  assert.deepEqual(calls, [{ name: 'Mine', expected_updated_at: '5' }]);
});

test('adopting a row that moved a waiting field keeps the old revision', async () => {
  const { save, calls } = setup();
  save.set('name', 'Mine', 'blur');
  save.adopt({ name: 'Theirs', note: '', rev: '5' });
  await save.flush();
  assert.deepEqual(calls, [{ name: 'Mine', expected_updated_at: '1' }]);
});

test('rebase drops the fields given up and saves the rest; discard drops everything', async () => {
  const { save, calls } = setup();
  save.set('name', 'Mine', 'blur');
  save.set('note', 'n', 'blur');
  await save.rebase({ name: 'Theirs', note: '', rev: '7' }, '7', ['name']);
  assert.deepEqual(calls, [{ note: 'n', expected_updated_at: '7' }]);
  assert.equal(save.snapshot().draft.name, 'Theirs'); // the draft is never rewritten by a save
  save.set('name', '');
  await save.flush();
  save.discard();
  assert.equal(save.dirty, false);
  assert.equal(save.snapshot().draft.name, 'Patio');
});
