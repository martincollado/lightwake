// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { keyPaths } from './i18n/index.ts';
import { OPEN_EXPORTS, openExportUrl } from './openExports.ts';

test('both languages of the open exports copy have the same keys, none empty', () => {
  assert.deepEqual(keyPaths(OPEN_EXPORTS.en), keyPaths(OPEN_EXPORTS.es));
  for (const copy of Object.values(OPEN_EXPORTS)) {
    for (const block of [copy.canvas, copy.otio]) {
      for (const text of Object.values(block)) assert.notEqual(text.trim(), '');
    }
  }
});

test('the download URL goes through the proxy and encodes the slug', () => {
  assert.equal(openExportUrl('marea-baja', 'otio'), '/api/v1/projects/marea-baja/exports/otio');
  assert.equal(openExportUrl('a b', 'json-canvas'), '/api/v1/projects/a%20b/exports/json-canvas');
});
