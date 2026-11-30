// SPDX-License-Identifier: AGPL-3.0-or-later

import { browser } from 'wxt/browser';
import type { KeyValue } from './store';

type Area = typeof browser.storage.local;

function wrap(area: Area): KeyValue {
  return {
    async get<T>(key: string) {
      const found = await area.get(key);
      return found[key] as T | undefined;
    },
    async set(key, value) {
      await area.set({ [key]: value });
    },
    async remove(key) {
      await area.remove(key);
    },
  };
}

/** Survives restarts. Holds the grant (tokens) and the settings; never `storage.sync`. */
export const localStore = (): KeyValue => wrap(browser.storage.local);

/** Cleared when the browser closes, and not readable by content scripts: a sign-in in flight and
 * the hand-off from the context menu. */
export const sessionStore = (): KeyValue => wrap(browser.storage.session);
