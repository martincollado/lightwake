// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  activateOnUpload,
  activeVersion,
  type BudgetedGeneration,
  defaultComparison,
  type FrameVersion,
  frameFileProblem,
  fullPrompt,
  generationPrompt,
  type NewVersionStep,
  newestFirst,
  nextStep,
  previewed,
  runAllowed,
  toSpendRow,
  validComparison,
} from './frames.ts';

const v = (version: number, patch: Partial<FrameVersion> = {}): FrameVersion => ({
  version,
  asset: `a${version}`,
  active: false,
  shot_prompt: 'A train',
  style_prompt: 'Film still',
  origin: 'uploaded',
  generation_id: null,
  note: null,
  created_at: '2026-11-22T10:00:00Z',
  ...patch,
});

const gen: BudgetedGeneration = {
  id: 'g1',
  project_id: 'p1',
  provider: 'gemini',
  model: null,
  kind: 'image',
  target: { shot: '1.1' },
  status: 'budgeted',
  estimated_cost: 0.04,
  actual_cost: null,
  cost_unit: 'USD',
  approved_at: null,
  error: null,
};

test('the strip is newest first and finds the active version', () => {
  const versions = [v(1), v(3), v(2, { active: true })];
  assert.deepEqual(
    newestFirst(versions).map((x) => x.version),
    [3, 2, 1],
  );
  assert.equal(activeVersion(versions)?.version, 2);
  assert.equal(activeVersion([v(1)]), null);
});

test('the preview follows the choice, then the active one, then the latest', () => {
  const versions = [v(1, { active: true }), v(2), v(3)];
  assert.equal(previewed(versions, 2)?.version, 2);
  assert.equal(previewed(versions, null)?.version, 1);
  assert.equal(previewed(versions, 9)?.version, 1); // a version that is gone
  assert.equal(previewed([v(1), v(2)], null)?.version, 2); // nothing active: latest
  assert.equal(previewed([], null), null);
});

test('the prompt is the shot prompt followed by the project style', () => {
  assert.equal(fullPrompt(v(1)), 'A train\n\nFilm still');
  assert.equal(fullPrompt(v(1, { style_prompt: '  ' })), 'A train');
  assert.equal(fullPrompt(v(1, { shot_prompt: '', style_prompt: '' })), '');
  assert.equal(
    generationPrompt({ frame_prompt: 'A train', what: 'x' }, 'Film still'),
    'A train\n\nFilm still',
  );
  assert.equal(generationPrompt({ frame_prompt: '', what: 'A bridge' }, null), 'A bridge');
  assert.equal(generationPrompt({ frame_prompt: null, what: null }, ''), '');
});

test('the default comparison is the active version against the latest other, older first', () => {
  assert.equal(defaultComparison([v(1, { active: true })]), null);
  assert.deepEqual(defaultComparison([v(1, { active: true }), v(2)]), [1, 2]);
  assert.deepEqual(defaultComparison([v(1), v(2, { active: true }), v(3)]), [2, 3]);
  assert.deepEqual(defaultComparison([v(1), v(2), v(3, { active: true })]), [2, 3]);
  assert.deepEqual(defaultComparison([v(1), v(2)]), [1, 2]); // nothing active
});

test('a comparison that points at a missing version is rebuilt', () => {
  const versions = [v(1, { active: true }), v(2)];
  assert.deepEqual(validComparison(versions, [1, 2]), [1, 2]);
  assert.deepEqual(validComparison(versions, [1, 7]), [1, 2]);
  assert.equal(validComparison(versions, null), null);
  assert.equal(validComparison([v(1)], [1, 2]), null);
});

test('only png, jpeg and webp within the ceiling are accepted as a frame', () => {
  assert.equal(frameFileProblem({ type: 'image/png', size: 10 }), null);
  assert.equal(frameFileProblem({ type: 'image/jpeg', size: 10 }), null);
  assert.equal(frameFileProblem({ type: 'image/webp', size: 10 }), null);
  assert.equal(frameFileProblem({ type: 'image/svg+xml', size: 10 }), 'type');
  assert.equal(frameFileProblem({ type: 'video/mp4', size: 10 }), 'type');
  assert.equal(frameFileProblem({ type: 'image/png', size: 0 }), 'empty');
  assert.equal(frameFileProblem({ type: 'image/png', size: 50 * 1024 * 1024 + 1 }), 'size');
});

test('a new upload is active only when it is the first or the person ticked it', () => {
  assert.equal(activateOnUpload(false, false), undefined); // the API makes the first one active
  assert.equal(activateOnUpload(false, true), undefined);
  assert.equal(activateOnUpload(true, false), false); // explicit: never silently
  assert.equal(activateOnUpload(true, true), true);
});

test('the menu leads to upload or to a budget, and nothing runs without a click', () => {
  let step: NewVersionStep = { kind: 'closed' };
  step = nextStep(step, { type: 'open-menu' });
  assert.equal(step.kind, 'menu');
  assert.equal(nextStep(step, { type: 'choose-upload' }).kind, 'upload');
  assert.equal(nextStep(step, { type: 'close' }).kind, 'closed');

  step = nextStep(step, { type: 'choose-generate' });
  assert.equal(step.kind, 'estimating');
  assert.equal(nextStep(step, { type: 'estimate-failed' }).kind, 'closed');

  step = nextStep(step, { type: 'budgeted', generation: gen });
  assert.equal(step.kind, 'budget');
  // approving the budget does not run it
  assert.equal(nextStep(step, { type: 'run' }).kind, 'budget');

  step = nextStep(step, { type: 'approved', generation: { ...gen, status: 'approved' } });
  assert.equal(step.kind, 'approved');
  step = nextStep(step, { type: 'run' });
  assert.equal(step.kind, 'running');
  assert.equal(nextStep(step, { type: 'close' }).kind, 'running'); // cannot walk away mid-run
  assert.equal(nextStep(step, { type: 'run-finished' }).kind, 'closed');
});

test('a dropdown that closes after a choice does not undo the choice', () => {
  const menu: NewVersionStep = { kind: 'menu' };
  assert.equal(nextStep(menu, { type: 'menu-dismissed' }).kind, 'closed');
  const upload = nextStep(menu, { type: 'choose-upload' });
  assert.equal(nextStep(upload, { type: 'menu-dismissed' }).kind, 'upload');
});

test('events out of order are ignored', () => {
  const closed: NewVersionStep = { kind: 'closed' };
  assert.equal(nextStep(closed, { type: 'choose-generate' }).kind, 'closed');
  assert.equal(nextStep(closed, { type: 'approved', generation: gen }).kind, 'closed');
  assert.equal(nextStep(closed, { type: 'run' }).kind, 'closed');
  const upload: NewVersionStep = { kind: 'upload' };
  assert.equal(nextStep(upload, { type: 'open-menu' }).kind, 'upload');
});

test('run is allowed only when approved and the API says the network is on', () => {
  const approved: NewVersionStep = { kind: 'approved', generation: gen };
  assert.equal(runAllowed(approved, true), true);
  assert.equal(runAllowed(approved, false), false);
  assert.equal(runAllowed({ kind: 'budget', generation: gen }, true), false);
  assert.equal(runAllowed({ kind: 'closed' }, true), false);
});

test('the budget dialog gets a spend row for this project', () => {
  const row = toSpendRow(gen, { slug: 'marea-baja', title: 'Marea baja' });
  assert.equal(row.project_title, 'Marea baja');
  assert.equal(row.target.shot, '1.1');
  assert.equal(row.estimated_cost, 0.04);
  assert.equal(row.external, false);
});
