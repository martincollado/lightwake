// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { blockSaid, scriptBlocks, scriptPosition, splitSentences } from './soundScript.ts';

const block = (
  code: string,
  text: string,
  placed: [number, number] | null,
  alternative_of: string | null = null,
) => ({
  id: code,
  code,
  text,
  placed: placed ? { start_s: placed[0], end_s: placed[1] } : null,
  alternative_of,
});

describe('splitSentences', () => {
  it('keeps the marks and the closing quotes', () => {
    assert.deepEqual(splitSentences('Aquí aprendimos. ¿Y luego?  «Nada…» Fin'), [
      'Aquí aprendimos.',
      '¿Y luego?',
      '«Nada…»',
      'Fin',
    ]);
  });
  it('is empty for blank text', () => {
    assert.deepEqual(splitSentences('   '), []);
  });
});

describe('scriptBlocks', () => {
  it('orders placed blocks by start, then unplaced by code, and drops alternatives', () => {
    const blocks = scriptBlocks([
      block('V3', 'Tres.', null),
      block('V2', 'Dos.', [20, 30]),
      block('V1', 'Uno.', [5, 10]),
      block('V4', 'Cuatro.', [40, 50], 'V2'),
      block('V5', '  ', [60, 70]),
    ]);
    assert.deepEqual(
      blocks.map((b) => b.code),
      ['V1', 'V2', 'V3'],
    );
  });
  it('orders an unplaced block by its hole and jumps there', () => {
    const blocks = scriptBlocks([
      { ...block('V2', 'Dos.', [40, 50]) },
      { ...block('V1', 'Uno.', null), hole: { start_s: 12, end_s: 30 }, author: 'Narradora' },
    ]);
    assert.deepEqual(
      blocks.map((b) => [b.code, b.at, b.who]),
      [
        ['V1', 12, 'Narradora'],
        ['V2', 40, null],
      ],
    );
  });
  it('spreads the sentences by their share of characters', () => {
    const [b] = scriptBlocks([block('V1', 'Abcd. Ef.', [0, 10])]);
    assert.ok(b);
    assert.equal(b.sentences.length, 2);
    assert.equal(b.sentences[0]?.from, 0);
    assert.equal(b.sentences[1]?.to, 1);
    assert.ok((b.sentences[0]?.to ?? 0) > 0.5);
  });
});

describe('scriptPosition', () => {
  const blocks = scriptBlocks([
    block('V1', 'Primera frase larga. Segunda.', [10, 20]),
    block('V2', 'Otra.', [30, 40]),
  ]);
  it('finds the block and the sentence under the playhead', () => {
    assert.deepEqual(scriptPosition(blocks, 11), { active: 'V1', sentence: 0, focus: 'V1' });
    assert.deepEqual(scriptPosition(blocks, 19.5), { active: 'V1', sentence: 1, focus: 'V1' });
  });
  it('in a gap keeps the next block in view', () => {
    assert.deepEqual(scriptPosition(blocks, 25), { active: null, sentence: 0, focus: 'V2' });
  });
  it('after the end keeps the last block in view', () => {
    assert.deepEqual(scriptPosition(blocks, 45), { active: null, sentence: 0, focus: 'V2' });
    assert.equal(blockSaid(blocks[0] as (typeof blocks)[number], 25), true);
  });
});
