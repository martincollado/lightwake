// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { boxesMeet, edgeShift, isFarJump, linkIsCurrent, pad2, progressAt } from './chapters.ts';

test('progress is 0 at the top, k on an anchor and linear in between', () => {
  const anchors = [0, 1000, 3000, 4000];
  assert.equal(progressAt(anchors, 0), 0);
  assert.equal(progressAt(anchors, 500), 0.5);
  assert.equal(progressAt(anchors, 1000), 1);
  assert.equal(progressAt(anchors, 2000), 1.5);
  assert.equal(progressAt(anchors, 4000), 3);
});

test('progress never leaves the journey', () => {
  const anchors = [0, 1000, 3000];
  assert.equal(progressAt(anchors, -50), 0);
  assert.equal(progressAt(anchors, 99_999), 2);
  assert.equal(progressAt([], 10), 0);
  assert.equal(progressAt([0], 10), 0);
});

test('two chapters at the same height do not divide by zero', () => {
  assert.equal(progressAt([0, 500, 500, 900], 500), 1);
  assert.equal(progressAt([0, 500, 500, 900], 700), 2.5);
});

test('a jump of more than one chapter and a bit is a cut', () => {
  assert.equal(isFarJump(0, 1), false);
  assert.equal(isFarJump(0.4, 1.6), false);
  assert.equal(isFarJump(0, 2), true);
  assert.equal(isFarJump(8, 0), true);
});

test('a menu link is current on its chapter and along its stretch, minus chapters with their own link', () => {
  const how = { jump: 1, until: 5 };
  const owned = [1, 2, 6, 7];
  assert.equal(linkIsCurrent(how, 1, owned), true);
  assert.equal(linkIsCurrent(how, 3, owned), true);
  assert.equal(linkIsCurrent(how, 5, owned), true);
  assert.equal(linkIsCurrent(how, 2, owned), false, 'chapter 2 has its own link');
  assert.equal(linkIsCurrent(how, 6, owned), false);
  assert.equal(linkIsCurrent(how, 0, owned), false);
  assert.equal(linkIsCurrent({ jump: 2 }, 2, owned), true);
  assert.equal(linkIsCurrent({ jump: 2 }, 3, owned), false);
});

test('chapter numbers are two digits', () => {
  assert.equal(pad2(3), '03');
  assert.equal(pad2(12.9), '12');
});

test('a label slides just enough to stay inside the screen', () => {
  assert.equal(edgeShift(500, 80, 1440, 16), 0);
  assert.equal(edgeShift(40, 80, 1440, 16), 56);
  assert.equal(edgeShift(1420, 80, 1440, 16), -76);
  assert.equal(edgeShift(-30, 80, 1440, 16), 126);
  // wider than the screen: centred
  assert.equal(edgeShift(100, 400, 600, 16), 200);
});

test('a label meets the text when it comes within the air kept around it', () => {
  const text = { left: 60, right: 480, top: 300, bottom: 520 };
  assert.equal(boxesMeet({ left: 400, right: 560, top: 280, bottom: 320 }, text, 8), true);
  assert.equal(boxesMeet({ left: 486, right: 640, top: 400, bottom: 440 }, text, 8), true);
  assert.equal(boxesMeet({ left: 490, right: 640, top: 400, bottom: 440 }, text, 8), false);
  assert.equal(boxesMeet({ left: 100, right: 260, top: 240, bottom: 290 }, text, 8), false);
});
