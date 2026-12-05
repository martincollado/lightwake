// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { BYOK_GUIDE_HREF, BYOK_TERMS_VERSION } from './byok.ts';
import { helpEn } from './i18n/help.en.ts';
import { helpEs } from './i18n/help.es.ts';
import { settingsEn } from './i18n/settings.en.ts';
import { settingsEs } from './i18n/settings.es.ts';

test('the notice version is the one the API requires', () => {
  const py = readFileSync(
    new URL('../../../../packages/shared-domain/src/lightwake_domain/byok.py', import.meta.url),
    'utf8',
  );
  const match = /BYOK_TERMS_VERSION\s*=\s*"([^"]+)"/.exec(py);
  assert.equal(match?.[1], BYOK_TERMS_VERSION);
});

test('the notice names its version and has a spend-cap guide in both languages', () => {
  for (const [settings, help] of [
    [settingsEs, helpEs],
    [settingsEn, helpEn],
  ] as const) {
    const byok = settings.keys.byok;
    assert.ok(byok.accept.includes('{version}'));
    assert.equal(byok.steps.length, 3);
    const [section, id] = BYOK_GUIDE_HREF.replace('/ayuda/', '').split('#');
    const articles = (help.sections as Record<string, { articles: Record<string, unknown> }>)[
      section ?? ''
    ]?.articles;
    assert.ok(articles && id && id in articles, 'the guide article exists');
  }
});
