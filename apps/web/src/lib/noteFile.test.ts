// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { freeTitle, NOTE_FILE_MAX_BYTES, readNoteFile } from './noteFile.ts';

const file = (name: string, content: string | number[]) => {
  const bytes =
    typeof content === 'string' ? new TextEncoder().encode(content) : new Uint8Array(content);
  return {
    name,
    size: bytes.byteLength,
    arrayBuffer: async () => bytes.buffer as ArrayBuffer,
  };
};

test('the title is the first heading, else the file name', async () => {
  assert.deepEqual(
    await readNoteFile(file('a.md', '\uFEFFintro\r\n\r\n## Ritmo ##\r\nlento\r\n')),
    {
      ok: true,
      title: 'Ritmo',
      body: 'intro\n\n## Ritmo ##\nlento',
    },
  );
  const plain = await readNoteFile(file('Ideas sueltas.TXT', 'sin título'));
  assert.equal(plain.ok && plain.title, 'Ideas sueltas');
});

test('only UTF-8 .md and .txt files with text, up to the limit', async () => {
  const error = async (name: string, content: string | number[]) => {
    const read = await readNoteFile(file(name, content));
    return read.ok ? null : read.error;
  };
  assert.equal(await error('a.pdf', 'x'), 'type');
  assert.equal(await error('a.txt', 'x'.repeat(NOTE_FILE_MAX_BYTES + 1)), 'size');
  assert.equal(await error('a.txt', [0xff, 0xfe, 0x41]), 'encoding');
  assert.equal(await error('a.txt', [0x41, 0x00]), 'encoding');
  assert.equal(await error('a.md', ' \n'), 'empty');
});

test('a used title gets a number', () => {
  assert.equal(freeTitle('Idea', []), 'Idea');
  assert.equal(freeTitle('Idea', ['Idea', 'Idea (2)']), 'Idea (3)');
  const long = 'x'.repeat(300);
  assert.equal(freeTitle(long, [long]).length, 300);
});
