// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { recoveryVerdict, sha256Hex, type VaultMeta } from './vault.ts';

const meta = (over: Partial<VaultMeta> = {}): VaultMeta => ({
  id: 'a',
  slug: 'p',
  cueId: 'c',
  cueCode: 'V7.2',
  takeNumber: 5,
  name: 'V7.2-t5.wav',
  createdAt: '2026-11-23T19:02:00Z',
  sampleRate: 48000,
  minS: 5,
  state: 'recording',
  body: { voice: 'Narrator' },
  ...over,
});

const bytesFor = (s: number) => 44 + Math.round(s * 48000) * 3;

test('a take cut before its entry TCR is discarded; one past it is offered', () => {
  assert.equal(recoveryVerdict(meta(), bytesFor(4.9)), 'discard');
  assert.equal(recoveryVerdict(meta(), bytesFor(5.2)), 'offer');
});

test('a take that never got its body cannot be placed and is discarded', () => {
  assert.equal(recoveryVerdict(meta({ body: undefined }), bytesFor(20)), 'discard');
});

test('sha256Hex matches the known digest', async () => {
  assert.equal(
    await sha256Hex(new Blob(['abc'])),
    'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
  );
});
