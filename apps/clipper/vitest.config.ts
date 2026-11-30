// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineConfig } from 'vitest/config';
import { WxtVitest } from 'wxt/testing/vitest-plugin';

// The logic under src/lib takes its browser pieces (fetch, storage, clock) as arguments, so most
// tests run in plain Node. tests/background.test.ts runs the real background worker against
// WXT's fake browser and a fake Lightwake instance.
export default defineConfig({
  plugins: [WxtVitest()],
  test: { environment: 'node', include: ['tests/**/*.test.ts'] },
});
