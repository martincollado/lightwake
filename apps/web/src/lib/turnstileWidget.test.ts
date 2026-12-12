// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mountTurnstile, type TurnstileApi } from './turnstileWidget.ts';

type Options = Record<string, (value?: string) => void>;
const tick = () => new Promise((resolve) => setImmediate(resolve));

function fake() {
  const seen: { options?: Options; resets: number; removed: number } = { resets: 0, removed: 0 };
  const api: TurnstileApi = {
    render: (_holder, options) => {
      seen.options = options as unknown as Options;
      return 'w1';
    },
    reset: () => {
      seen.resets += 1;
    },
    remove: () => {
      seen.removed += 1;
    },
  };
  return { api, seen };
}
const holder = () => ({ dataset: {} }) as unknown as HTMLElement;
const options = { siteKey: '1x00000000000000000000AA', language: 'es' };

test('waits for the token, keeps it, and drops it on reset and expiry', async () => {
  const { api, seen } = fake();
  const widget = mountTurnstile(holder(), options, async () => api);
  const first = widget.token();
  await tick();
  seen.options?.callback?.('t1');
  assert.equal(await first, 't1');
  assert.equal(await widget.token(), 't1');
  widget.reset();
  assert.equal(seen.resets, 1);
  assert.equal(await widget.token(1), null);
  seen.options?.callback?.('t2');
  seen.options?.['expired-callback']?.();
  assert.equal(await widget.token(1), null);
  widget.remove();
  assert.equal(seen.removed, 1);
});

test('a widget error or a script that does not load gives no token', async () => {
  const { api, seen } = fake();
  const widget = mountTurnstile(holder(), options, async () => api);
  await tick();
  const waiting = widget.token();
  seen.options?.['error-callback']?.();
  assert.equal(await waiting, null);
  let loads = 0;
  const blocked = mountTurnstile(holder(), options, async () => {
    loads += 1;
    throw new Error('blocked');
  });
  await tick();
  assert.equal(await blocked.token(5), null);
  assert.equal(loads, 2);
});
