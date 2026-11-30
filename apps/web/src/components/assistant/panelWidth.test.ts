// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  clampWidth,
  DEFAULT_WIDTH,
  dockedWidth,
  isOverlay,
  isWide,
  KEY_STEP,
  KEY_STEP_BIG,
  loadWidth,
  MIN_WIDTH,
  maxWidth,
  OVERLAY_BELOW,
  parseStoredWidth,
  saveWidth,
  toggledWidth,
  WIDTH_STORAGE_KEY,
  wideTarget,
  widthAfterKey,
  widthFromDrag,
} from './panelWidth.ts';

test('the width stays between 320 px and 60 % of the viewport', () => {
  assert.equal(maxWidth(1280), 768);
  assert.equal(maxWidth(1024), 614);
  assert.equal(clampWidth(100, 1280), MIN_WIDTH);
  assert.equal(clampWidth(5000, 1280), 768);
  assert.equal(clampWidth(500, 1280), 500);
  // A small viewport never makes the maximum smaller than the minimum.
  assert.equal(maxWidth(400), MIN_WIDTH);
  assert.equal(clampWidth(Number.NaN, 1280), DEFAULT_WIDTH);
});

test('the saved width is re-clamped when the window shrinks', () => {
  assert.equal(clampWidth(700, 1280), 700);
  assert.equal(clampWidth(700, 1000), 600);
  assert.equal(clampWidth(700, 1280), 700); // and the choice itself is not lost
});

test('overlay below 1024 px, a column from there; the column takes its clamped width', () => {
  assert.equal(OVERLAY_BELOW, 1024);
  assert.equal(isOverlay(375), true);
  assert.equal(isOverlay(1023), true);
  assert.equal(isOverlay(1024), false);
  assert.equal(dockedWidth(true, 480, 1280), 480);
  assert.equal(dockedWidth(false, 480, 1280), 0);
  assert.equal(dockedWidth(true, 480, 800), 0);
  assert.equal(dockedWidth(true, 900, 1100), maxWidth(1100));
});

test('dragging the left edge: left is wider, right is narrower, always clamped', () => {
  assert.equal(widthFromDrag(400, 800, 700, 1280), 500);
  assert.equal(widthFromDrag(400, 800, 900, 1280), 320);
  assert.equal(widthFromDrag(400, 800, 0, 1280), 768);
});

test('keyboard: arrows step, Shift takes the big step, Home and End go to the ends', () => {
  assert.equal(widthAfterKey('ArrowLeft', false, 400, 1280), 400 + KEY_STEP);
  assert.equal(widthAfterKey('ArrowRight', false, 400, 1280), 400 - KEY_STEP);
  assert.equal(widthAfterKey('ArrowLeft', true, 400, 1280), 400 + KEY_STEP_BIG);
  assert.equal(widthAfterKey('ArrowRight', true, 400, 1280), 400 - KEY_STEP_BIG);
  assert.equal(widthAfterKey('ArrowRight', true, 330, 1280), MIN_WIDTH);
  assert.equal(widthAfterKey('Home', false, 500, 1280), MIN_WIDTH);
  assert.equal(widthAfterKey('End', false, 500, 1280), 768);
  assert.equal(widthAfterKey('ArrowUp', false, 500, 1280), null);
  assert.equal(widthAfterKey('a', false, 500, 1280), null);
});

test('the wide toggle goes wide and back to the default', () => {
  assert.equal(wideTarget(1600), 760);
  assert.equal(wideTarget(1100), maxWidth(1100));
  assert.equal(isWide(400, 1600), false);
  assert.equal(toggledWidth(400, 1600), 760);
  assert.equal(isWide(760, 1600), true);
  assert.equal(toggledWidth(760, 1600), DEFAULT_WIDTH);
});

test('a saved width must be a sane number', () => {
  assert.equal(parseStoredWidth('480'), 480);
  assert.equal(parseStoredWidth('480.4'), 480);
  for (const bad of [null, undefined, '', 'abc', '-3', '50', '999999', 'NaN', 'Infinity']) {
    assert.equal(parseStoredWidth(bad), null, String(bad));
  }
});

test('persistence: loads clamped, saves rounded, and survives a store that throws', () => {
  const data = new Map<string, string>();
  const storage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
  assert.equal(loadWidth(storage, 1280), DEFAULT_WIDTH);
  saveWidth(storage, 512.6);
  assert.equal(data.get(WIDTH_STORAGE_KEY), '513');
  assert.equal(loadWidth(storage, 1280), 513);
  assert.equal(loadWidth(storage, 700), 420); // 60 % of 700
  data.set(WIDTH_STORAGE_KEY, 'garbage');
  assert.equal(loadWidth(storage, 1280), DEFAULT_WIDTH);

  // Private mode: reading and writing throw; nothing breaks.
  const blocked = {
    getItem: () => {
      throw new Error('denied');
    },
    setItem: () => {
      throw new Error('denied');
    },
  };
  assert.equal(loadWidth(blocked, 1280), DEFAULT_WIDTH);
  assert.doesNotThrow(() => saveWidth(blocked, 500));
  assert.equal(loadWidth(null, 1280), DEFAULT_WIDTH);
  assert.doesNotThrow(() => saveWidth(null, 500));
});
