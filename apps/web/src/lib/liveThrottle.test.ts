// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { FakeClock } from './liveTestKit.ts';
import { createThrottle } from './liveThrottle.ts';

test('the first push goes out at once, the rest merge into one trailing push', () => {
  const clock = new FakeClock();
  const out: object[] = [];
  const t = createThrottle<{ a?: number; b?: number }>((p) => out.push(p), 100, clock);
  t.push({ a: 1 });
  t.push({ a: 2 });
  t.push({ b: 3 });
  assert.deepEqual(out, [{ a: 1 }]);
  clock.advance(100);
  assert.deepEqual(out, [{ a: 1 }, { a: 2, b: 3 }]);
});

test('a quiet moment resets the window', () => {
  const clock = new FakeClock();
  const out: object[] = [];
  const t = createThrottle<{ a?: number }>((p) => out.push(p), 100, clock);
  t.push({ a: 1 });
  clock.advance(500);
  t.push({ a: 2 });
  assert.equal(out.length, 2);
});

test('cancel drops what is waiting', () => {
  const clock = new FakeClock();
  const out: object[] = [];
  const t = createThrottle<{ a?: number }>((p) => out.push(p), 100, clock);
  t.push({ a: 1 });
  t.push({ a: 2 });
  t.cancel();
  clock.advance(1000);
  assert.deepEqual(out, [{ a: 1 }]);
});

test('never sends faster than the interval', () => {
  const clock = new FakeClock();
  const times: number[] = [];
  const t = createThrottle<{ a?: number }>(() => times.push(clock.now()), 100, clock);
  for (let ms = 0; ms < 1000; ms += 7) {
    t.push({ a: ms });
    clock.advance(7);
  }
  clock.advance(200);
  for (let i = 1; i < times.length; i += 1) {
    assert.ok((times[i] as number) - (times[i - 1] as number) >= 100);
  }
  assert.ok(times.length <= 11);
});
