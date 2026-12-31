// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError, createApi } from './api.ts';
import { CATALOGUE } from './i18n/index.ts';
import {
  confirmsTitle,
  moveError,
  type ProjectDeletionPreview,
  whatGoes,
} from './projectDeletion.ts';

const EMPTY: ProjectDeletionPreview = {
  title: 'Marea baja',
  shots: 0,
  frames: 0,
  voice_blocks: 0,
  montage_takes: 0,
  permits: 0,
  people: 0,
  files: 0,
  share_links: 0,
  generating: 0,
};
const es = CATALOGUE.es;
const en = CATALOGUE.en;

test('only the exact title confirms, spaces around it aside', () => {
  assert.equal(confirmsTitle(' Marea baja ', 'Marea baja'), true);
  assert.equal(confirmsTitle('marea baja', 'Marea baja'), false);
  assert.equal(confirmsTitle(' ', ' '), false);
});

test('the confirmation names only what the project has', () => {
  assert.equal(whatGoes('es', es.projectDeletion, EMPTY), es.projectDeletion.goes.empty);
  const full = {
    ...EMPTY,
    shots: 34,
    frames: 40,
    voice_blocks: 3,
    montage_takes: 1,
    permits: 2,
    people: 1,
    files: 126,
  };
  assert.equal(
    whatGoes('es', es.projectDeletion, full),
    'Se borran sus 34 planos con sus viñetas, el guion, las voces, el montaje, los permisos, las personas y 126 archivos.',
  );
  assert.equal(
    whatGoes('en', en.projectDeletion, { ...EMPTY, shots: 1, files: 1 }),
    'This deletes its shot and 1 file.',
  );
});

test('a full plan says what to do about it', () => {
  const full = new ApiError({ status: 402, code: 'project_limit' });
  assert.equal(moveError(es, full), es.projectDeletion.planFull);
  assert.equal(moveError(es, new ApiError({ status: 403 })), es.errors.forbidden);
});

test('the title travels encoded', async () => {
  const calls: [string, string | undefined][] = [];
  const api = createApi({
    base: 'http://api',
    fetch: (async (url: string | URL | Request, init?: RequestInit) => {
      calls.push([String(url), init?.method]);
      return new Response(null, { status: 204 });
    }) as typeof fetch,
  });
  await api.deleteProject('a b', 'Sal & mar');
  assert.deepEqual(calls, [['http://api/v1/projects/a%20b?confirm=Sal%20%26%20mar', 'DELETE']]);
});
