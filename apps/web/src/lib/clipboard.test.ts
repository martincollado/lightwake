// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { copyText, selectForManualCopy } from './clipboard.ts';

/** Just enough of a document for the fallback: what it appends and what it ran. */
function fakeDocument({ exec = true, dialog = false } = {}) {
  const log: string[] = [];
  const host = (name: string) => ({
    appendChild: (area: { value: string }) => log.push(`append:${name}:${area.value}`),
  });
  const modal = host('dialog');
  const focused = {
    closest: () => (dialog ? modal : null),
    focus: () => log.push('refocus'),
  };
  const doc = {
    body: host('body'),
    activeElement: focused,
    createElement: () => ({
      value: '',
      style: {},
      setAttribute() {},
      focus() {},
      select() {},
      setSelectionRange() {},
      remove: () => log.push('remove'),
    }),
    execCommand: () => {
      log.push('exec');
      return exec;
    },
  };
  return { log, doc: doc as unknown as Document };
}

test('writes with the clipboard API and touches nothing else', async () => {
  const written: string[] = [];
  const { log, doc } = fakeDocument();
  const clipboard = {
    writeText: async (text: string) => {
      written.push(text);
    },
  };
  assert.equal(await copyText('ak_1', null, { clipboard, document: doc }), true);
  assert.deepEqual(written, ['ak_1']);
  assert.deepEqual(log, []);
});

test('the write is asked for before anything is awaited (Safari)', () => {
  let asked = false;
  void copyText('x', null, {
    clipboard: {
      writeText: async () => {
        asked = true;
      },
    },
  });
  assert.equal(asked, true);
});

test('without the API (plain HTTP) it falls back and cleans up', async () => {
  const { log, doc } = fakeDocument();
  assert.equal(await copyText('abc', null, { document: doc }), true);
  assert.deepEqual(log, ['append:body:abc', 'exec', 'remove', 'refocus']);
});

test('a refused write falls back too', async () => {
  const { log, doc } = fakeDocument();
  const clipboard = { writeText: async () => Promise.reject(new Error('NotAllowedError')) };
  assert.equal(await copyText('abc', null, { clipboard, document: doc }), true);
  assert.ok(log.includes('exec'));
});

test('inside a modal dialog the field goes into the dialog', async () => {
  const { log, doc } = fakeDocument({ dialog: true });
  await copyText('abc', null, { document: doc });
  assert.equal(log[0], 'append:dialog:abc');
});

test('says false when neither way works', async () => {
  const { doc } = fakeDocument({ exec: false });
  assert.equal(await copyText('abc', null, { document: doc }), false);
  assert.equal(await copyText('abc', null, {}), false);
});

test('manual copy selects the field, or the text of any other element', () => {
  const done: string[] = [];
  selectForManualCopy({ focus() {}, select: () => done.push('field') } as unknown as Element);
  selectForManualCopy({
    ownerDocument: { getSelection: () => ({ selectAllChildren: () => done.push('text') }) },
  } as unknown as Element);
  selectForManualCopy(null);
  assert.deepEqual(done, ['field', 'text']);
});
