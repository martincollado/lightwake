// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  currentStep,
  deriveSteps,
  type FirstStepsInput,
  hiddenKey,
  inputFrom,
  isComplete,
  isHidden,
  progress,
} from './firstSteps.ts';

const fresh: FirstStepsInput = {
  parts: 5,
  shots: 24,
  examples: 24,
  documents: 2,
  locations: 0,
  briefDone: false,
  collaborators: 0,
  guideDone: false,
};
const byKey = (input: FirstStepsInput) =>
  Object.fromEntries(deriveSteps(input).map((s) => [s.key, s]));

test('a fresh template project: template done, brief next', () => {
  const steps = deriveSteps(fresh);
  assert.deepEqual(
    steps.map((s) => s.done),
    [true, false, false, false, false, false],
  );
  assert.equal(currentStep(steps)?.key, 'brief');
  assert.deepEqual(progress(steps), { done: 1, total: 6 });
});

test('example shots keep the shots step open and count them', () => {
  const s = byKey({ ...fresh, briefDone: true }).shots;
  assert.equal(s?.done, false);
  assert.deepEqual(s?.detail, { kind: 'examples', n: 24 });
});

test('the shots step is done once the examples are gone and real shots remain', () => {
  assert.equal(byKey({ ...fresh, examples: 0 }).shots?.done, true);
  // a blank project with no shots at all is not «done»
  const blank = byKey({ ...fresh, parts: 0, shots: 0, examples: 0, documents: 0 });
  assert.equal(blank.shots?.done, false);
  assert.equal(blank.shots?.detail.kind, 'noShots');
  assert.equal(blank.template?.done, false);
});

test('sites and guide come from locations and the chain', () => {
  const s = byKey({ ...fresh, locations: 3, guideDone: true });
  assert.equal(s.sites?.done, true);
  assert.deepEqual(s.sites?.detail, { kind: 'sites', n: 3 });
  assert.equal(s.guide?.done, true);
});

test('the team step is optional: it never blocks completion', () => {
  const allButTeam: FirstStepsInput = {
    ...fresh,
    examples: 0,
    briefDone: true,
    locations: 1,
    guideDone: true,
    collaborators: 0,
  };
  const steps = deriveSteps(allButTeam);
  assert.equal(steps.find((s) => s.key === 'team')?.optional, true);
  assert.equal(isComplete(steps), true);
  // but it still shows as the step to look at when everything else is done
  assert.equal(currentStep(steps)?.key, 'team');
  assert.equal(isComplete(deriveSteps({ ...allButTeam, guideDone: false })), false);
});

test('an unreadable collaborator count counts as nobody invited', () => {
  assert.equal(byKey({ ...fresh, collaborators: null }).team?.done, false);
  assert.equal(byKey({ ...fresh, collaborators: 2 }).team?.done, true);
});

test('inputFrom reads the project document and the chain stages', () => {
  const input = inputFrom(
    {
      parts: [{}, {}],
      shots: [{ is_example: true }, { is_example: false }, {}],
      documents: [{}],
      locations: [],
    },
    [
      { stage: 'vision', status: 'done' },
      { stage: 'guide', status: 'in_progress' },
    ],
    1,
  );
  assert.deepEqual(input, {
    parts: 2,
    shots: 3,
    examples: 1,
    documents: 1,
    locations: 0,
    briefDone: true,
    collaborators: 1,
    guideDone: false,
  });
});

test('«Ocultar» is stored per person and project', () => {
  assert.notEqual(hiddenKey('u1', 'faro'), hiddenKey('u2', 'faro'));
  assert.notEqual(hiddenKey('u1', 'faro'), hiddenKey('u1', 'otro'));
  assert.equal(isHidden('1'), true);
  assert.equal(isHidden(null), false);
});
