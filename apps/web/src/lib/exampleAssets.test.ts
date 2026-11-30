// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  attachExampleVignettes,
  EXAMPLE_COVER_CODE,
  EXAMPLE_VIGNETTES,
  type ExampleAssetsApi,
} from './exampleAssets.ts';
import { EXAMPLE_PROJECT } from './exampleProject.ts';

function recorder(failOn?: string) {
  const calls: string[] = [];
  let n = 0;
  const api: ExampleAssetsApi = {
    uploadAsset: async (_ref, file) => {
      if (file.name === failOn) throw new Error('boom');
      n += 1;
      calls.push(`upload ${file.name}`);
      return { id: `a${n}:${file.name}` };
    },
    addFrame: async (_ref, code, assetId, activate) => {
      calls.push(`frame ${code} ${assetId.split(':')[1]} ${activate}`);
    },
    setCover: async (_ref, assetId) => {
      calls.push(`cover ${assetId}`);
    },
  };
  return { api, calls };
}
const ok = async () => new Response(new Uint8Array([1, 2, 3]));

test('every shot of the example gets a vignette, the 1.1 two versions, and the 1.3 is the cover', async () => {
  const { api, calls } = recorder();
  const added = await attachExampleVignettes(api, 'marea-baja', ok);
  assert.equal(added, 6);
  const shots = (EXAMPLE_PROJECT.planos as { id: string }[]).map((p) => p.id);
  assert.deepEqual(
    EXAMPLE_VIGNETTES.map((v) => v.code),
    shots,
  );
  // 1.1-v2 first (version 1, active by itself), then 1.1 asking to be the active one.
  assert.deepEqual(
    calls.filter((c) => c.startsWith('frame 1.1')),
    ['frame 1.1 1.1-v2.jpg undefined', 'frame 1.1 1.1.jpg true'],
  );
  assert.match(calls.at(-1) ?? '', /^cover a\d+:1\.3\.jpg$/);
  assert.equal(EXAMPLE_COVER_CODE, '1.3');
});

test('a failing image never throws and the rest still go up', async () => {
  const { api, calls } = recorder('1.2.jpg');
  const added = await attachExampleVignettes(api, 'marea-baja', ok);
  assert.equal(added, 5);
  assert.ok(!calls.some((c) => c.includes('frame 1.2')));
});

test('a missing file is skipped, and without the 1.3 there is no cover', async () => {
  const { api, calls } = recorder();
  const added = await attachExampleVignettes(api, 'x', async (url) =>
    url.endsWith('/1.3.jpg') ? new Response('no', { status: 404 }) : ok(),
  );
  assert.equal(added, 5);
  assert.ok(!calls.some((c) => c.startsWith('cover')));
});

test('the static copies are the fixture images', () => {
  const fixtures = new URL('../../../../fixtures/example/vinetas/', import.meta.url);
  // The web image is built without `fixtures/`, so the comparison only runs inside the repository.
  if (!existsSync(fixtures)) return;
  const manifest = JSON.parse(readFileSync(new URL('manifest.json', fixtures), 'utf8'));
  assert.deepEqual(
    Object.fromEntries(EXAMPLE_VIGNETTES.map((v) => [v.code, v.files])),
    manifest.planos,
  );
  assert.equal(EXAMPLE_COVER_CODE, manifest.portada);
  const publicDir = new URL('../../public/ejemplo/', import.meta.url);
  const names = readdirSync(fixtures)
    .filter((f) => f.endsWith('.jpg'))
    .sort();
  assert.deepEqual(names, EXAMPLE_VIGNETTES.flatMap((v) => v.files).sort());
  const sha = (url: URL) => createHash('sha256').update(readFileSync(url)).digest('hex');
  for (const name of names) {
    assert.equal(sha(new URL(name, publicDir)), sha(new URL(name, fixtures)), name);
  }
});
