// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type ExportRow,
  formatAgo,
  guideExports,
  latestReadyGuide,
  minutesSince,
  type PackageRow,
  parseShotsParam,
  runnerState,
  shouldPollGuides,
  shouldPollPackage,
  stepViews,
} from './exports.ts';

const guide = (patch: Partial<ExportRow>): ExportRow => ({
  id: 'e',
  kind: 'guide_html',
  status: 'done',
  asset_id: 'a',
  error: null,
  created_at: '2026-11-22T10:00:00Z',
  ...patch,
});

const pkg = (patch: Partial<PackageRow> = {}): PackageRow => ({
  package_id: 'p1',
  status: 'pending',
  created_at: '2026-11-22T10:00:00Z',
  version: 1,
  project_name: 'x',
  fps: 25,
  content_end_s: 60,
  counts: { shots: 3, voice_blocks: 1, cues: 0, music_segments: 0, stock_uses: 0 },
  report: null,
  reported_at: null,
  ...patch,
});

test('parseShotsParam keeps valid codes, deduplicated', () => {
  assert.deepEqual(parseShotsParam('1.1, 1.2,1.1,x,,2.10'), ['1.1', '1.2', '2.10']);
  assert.deepEqual(parseShotsParam(null), []);
  assert.deepEqual(parseShotsParam(''), []);
});

test('guide list ignores other kinds and polls only while something is pending', () => {
  const rows = [
    guide({ id: 'old', created_at: '2026-11-21T10:00:00Z' }),
    guide({ id: 'new' }),
    guide({ id: 'json', kind: 'project_json' }),
  ];
  assert.deepEqual(
    guideExports(rows).map((r) => r.id),
    ['new', 'old'],
  );
  assert.equal(shouldPollGuides(rows), false);
  assert.equal(shouldPollGuides([...rows, guide({ status: 'running' })]), true);
  assert.equal(shouldPollGuides([guide({ kind: 'project_json', status: 'pending' })]), false);
});

test('latestReadyGuide needs a finished export with a file', () => {
  assert.equal(latestReadyGuide([guide({ status: 'pending', asset_id: null })]), null);
  assert.equal(latestReadyGuide([guide({ id: 'ok' })])?.id, 'ok');
});

test('runner state comes from the report, never assumed', () => {
  assert.equal(runnerState(null), 'none');
  assert.equal(runnerState(pkg()), 'waiting');
  assert.equal(runnerState(pkg({ report: { dry_run: true, steps: [] } })), 'dryrun');
  assert.equal(
    runnerState(pkg({ report: { dry_run: false, steps: [{ id: '1', status: 'done' }] } })),
    'done',
  );
  assert.equal(
    runnerState(pkg({ report: { dry_run: false, steps: [{ id: '3', status: 'failed' }] } })),
    'failed',
  );
  assert.equal(
    runnerState(pkg({ report: { dry_run: false, steps: [{ id: '3', status: 'running' }] } })),
    'running',
  );
});

test('polling stops once the package is done or failed', () => {
  assert.equal(shouldPollPackage(pkg()), true);
  assert.equal(shouldPollPackage(null), false);
  assert.equal(
    shouldPollPackage(pkg({ report: { dry_run: false, steps: [{ id: '9', status: 'done' }] } })),
    false,
  );
});

test('stepViews lists every step and marks the ones the report is silent about as pending', () => {
  const views = stepViews({
    dry_run: false,
    steps: [
      { id: '1', status: 'done', actions: 4 },
      { id: '3', status: 'failed', error: 'boom' },
    ],
  });
  assert.equal(views.length, 11);
  assert.deepEqual(views[1], { id: '1', state: 'done', actions: 4, message: null });
  assert.equal(views.find((v) => v.id === '3')?.message, 'boom');
  assert.equal(views.find((v) => v.id === '9')?.state, 'pending');
  assert.ok(stepViews(null).every((v) => v.state === 'pending'));
});

test('time helpers', () => {
  const now = new Date('2026-11-22T10:10:00Z');
  assert.equal(minutesSince('2026-11-22T10:07:00Z', now), 3);
  assert.equal(minutesSince('2026-11-22T10:20:00Z', now), 0);
  assert.equal(minutesSince(null, now), null);
  assert.equal(minutesSince('nope', now), null);
  assert.match(formatAgo('es', 3), /3 min/);
  assert.match(formatAgo('en', 120), /2 hr/);
});
