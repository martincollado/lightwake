// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  blockedProviders,
  captionFor,
  countResults,
  decodeReferenceDrag,
  EMPTY_FILTER,
  encodeReferenceDrag,
  filterLibrary,
  isFiltered,
  isRestricted,
  type LibraryReference,
  libraryProjects,
  libraryShots,
  PROVIDER_IDS,
  type ProjectRef,
  type ProviderStatus,
  panelQuery,
  parseTagInput,
  type RefResult,
  referenceChips,
  referencesClient,
  type SearchPage,
  searchLink,
  selectable,
  shotQuery,
  sourceOf,
  tagCounts,
  tagLabel,
  userTags,
} from './references.ts';

test('shotQuery joins what and light, falls back to the site, trims long text', () => {
  assert.equal(
    shotQuery({ what: 'Cranes', light: 'backlit  dawn', site: 'Port' }),
    'Cranes backlit dawn',
  );
  assert.equal(shotQuery({ what: null, light: null, site: ' Port ' }), 'Port');
  assert.equal(shotQuery({}), '');
  assert.ok(shotQuery({ what: 'word '.repeat(60) }).length <= 120);
});

test('searchLink encodes the query, shot and project', () => {
  const url = new URL(searchLink('my proj', '1.1', 'a & b'), 'http://x');
  assert.equal(url.pathname, '/referencias');
  assert.equal(url.searchParams.get('tab'), 'buscar');
  assert.equal(url.searchParams.get('q'), 'a & b');
  assert.equal(url.searchParams.get('shot'), '1.1');
  assert.equal(url.searchParams.get('project'), 'my proj');
});

test('selectable keeps only reachable providers', () => {
  const status: ProviderStatus[] = [
    { provider: 'library', needs_key: false, status: 'ok' },
    { provider: 'pexels', needs_key: true, status: 'needs_key' },
    { provider: 'wikimedia', needs_key: false, status: 'offline' },
    { provider: 'unsplash', needs_key: true, status: 'ok' },
  ];
  assert.deepEqual(selectable(status), ['library', 'unsplash']);
});

test('countResults sums per provider', () => {
  const page = (provider: SearchPage['provider'], n: number) =>
    ({ provider, items: new Array(n).fill({}) }) as unknown as SearchPage;
  assert.deepEqual(countResults([page('wikimedia', 3), page('unsplash', 2)]), {
    total: 5,
    perProvider: { wikimedia: 3, unsplash: 2 },
  });
});

test('isRestricted flags NC and ND licences only', () => {
  assert.equal(isRestricted('cc-by-nc-sa'), true);
  assert.equal(isRestricted('cc-by-nd'), true);
  assert.equal(isRestricted('cc-by-sa'), false);
  assert.equal(isRestricted('unsplash'), false);
});

test('client builds the search URL with only the filters set', async () => {
  const seen: string[] = [];
  const api = {
    raw: async (path: string) => {
      seen.push(path);
      return new Response('{}');
    },
  } as unknown as Parameters<typeof referencesClient>[0];
  await referencesClient(api).search({
    q: 'fog',
    provider: 'pexels',
    orientation: 'portrait',
    page: 2,
  });
  assert.equal(seen[0], '/v1/references/search?q=fog&provider=pexels&page=2&orientation=portrait');
});

const dragged = {
  provider: 'wikimedia',
  id: 'abc',
  title: 'Faro al atardecer',
  attribution: '"Faro" by Ana, CC BY 4.0',
} as RefResult;

test('a reference drag carries provider, id and the credit line, never a URL', () => {
  const payload = encodeReferenceDrag(dragged, 'Sin título');
  assert.deepEqual(JSON.parse(payload), {
    provider: 'wikimedia',
    id: 'abc',
    caption: '"Faro" by Ana, CC BY 4.0',
  });
  assert.deepEqual(decodeReferenceDrag(payload), JSON.parse(payload));
});

test('the credit line drops links, which the panel and the library page keep', () => {
  assert.equal(
    captionFor(
      {
        ...dragged,
        attribution:
          '"Faro" by Ana (CC BY-SA 4.0 — https://creativecommons.org/licenses/by-sa/4.0) via Commons',
      },
      'Sin título',
    ),
    '"Faro" by Ana (CC BY-SA 4.0) via Commons',
  );
});

test('the credit line falls back to the title, then to the untitled label', () => {
  assert.equal(captionFor({ ...dragged, attribution: '' }, 'Sin título'), 'Faro al atardecer');
  assert.equal(captionFor({ ...dragged, attribution: '', title: '' }, 'Sin título'), 'Sin título');
});

test('drag payloads that are not ours are refused', () => {
  assert.equal(decodeReferenceDrag('not json'), null);
  assert.equal(decodeReferenceDrag(JSON.stringify({ provider: 'evil', id: 'x' })), null);
  assert.equal(decodeReferenceDrag(JSON.stringify({ provider: 'pexels', id: '' })), null);
});

test('the canvas panel starts from the first clause of what is seen, five words at most', () => {
  assert.equal(
    panelQuery('Cajas de pescado sobre hielo; manos que las colocan'),
    'Cajas de pescado sobre hielo',
  );
  assert.equal(panelQuery('El faro se apaga cuando el sol sale, abajo'), 'El faro se apaga cuando');
  assert.equal(panelQuery(null), '');
});

test('blockedProviders lists the searches an anti-bot wall answered', () => {
  const page = (provider: SearchPage['provider'], status: SearchPage['status']) =>
    ({ provider, status, items: [] }) as unknown as SearchPage;
  assert.deepEqual(
    blockedProviders([
      page('wikimedia', 'blocked'),
      page('library', 'ok'),
      page('pexels', 'offline'),
    ]),
    ['wikimedia'],
  );
  assert.deepEqual(blockedProviders([]), []);
});

test('a removed provider (openverse) is no longer a valid drag or provider id', () => {
  assert.equal(decodeReferenceDrag('{"provider":"openverse","id":"x"}'), null);
  assert.equal((PROVIDER_IDS as string[]).includes('openverse'), false);
});

const PROJECTS: ProjectRef[] = [
  {
    id: '11111111-1111-1111-1111-111111111111',
    slug: 'faro-de-invierno',
    title: 'Faro de invierno',
  },
  { id: '22222222-2222-2222-2222-222222222222', slug: 'costa', title: 'Costa de noviembre' },
];
const ref = (id: string, title: string, tags: string[], source: string | null = null) =>
  ({ id, asset: `a-${id}`, title, source, tags, note: null }) as LibraryReference;
const LIB: LibraryReference[] = [
  ref(
    '1',
    'Contraluz',
    ['shot:1.1', 'project:faro-de-invierno', 'unsplash', 'luz'],
    'https://unsplash.com/photos/x',
  ),
  ref('2', 'Faro y bruma', ['shot:2.1', 'project:faro-de-invierno', 'luz', 'plano']),
  ref('3', 'Redes', ['shot:3.2', 'project:costa', 'plano'], 'https://www.pexels.com/photo/1'),
  ref('4', 'Huérfana', ['shot:2.1', 'project:borrado', 'plano']),
  ref('5', 'Suelta', []),
];

test('referenceChips names the project and shot, and never leaks the raw tags', () => {
  const chips = referenceChips(LIB[0] as LibraryReference, PROJECTS);
  assert.deepEqual(chips.project, { slug: 'faro-de-invierno', title: 'Faro de invierno' });
  assert.deepEqual(chips.shot, { code: '1.1', href: '/p/faro-de-invierno/planos/1.1' });
  assert.deepEqual(referenceChips(LIB[4] as LibraryReference, PROJECTS), {
    project: null,
    shot: null,
  });
});

test('referenceChips resolves a project by id and degrades when it is unknown', () => {
  const byId = referenceChips(
    { tags: ['project:22222222-2222-2222-2222-222222222222', 'shot:3.2'] },
    PROJECTS,
  );
  assert.equal(byId.project?.title, 'Costa de noviembre');
  const unknown = referenceChips(LIB[3] as LibraryReference, PROJECTS);
  assert.equal(unknown.project, null);
  assert.deepEqual(unknown.shot, { code: '2.1', href: null });
  // an id in the shot tag is not a code: nothing is shown
  assert.equal(
    referenceChips({ tags: ['shot:33333333-3333-3333-3333-333333333333'] }, PROJECTS).shot,
    null,
  );
});

test('userTags drops project, shot and provider tags; tagCounts counts the rest', () => {
  assert.deepEqual(userTags(['shot:1.1', 'project:x', 'pexels', 'luz', 'paleta']), [
    'luz',
    'paleta',
  ]);
  assert.deepEqual(tagCounts(LIB), [
    { tag: 'plano', count: 3 },
    { tag: 'luz', count: 2 },
  ]);
  assert.equal(tagLabel('transición'), 'Transición');
});

test('sourceOf reads the provider tag, then the source host, else the library', () => {
  assert.equal(sourceOf(LIB[0] as LibraryReference), 'unsplash');
  assert.equal(sourceOf(LIB[2] as LibraryReference), 'pexels');
  assert.equal(
    sourceOf({ tags: [], source: 'https://commons.wikimedia.org/wiki/File:A.jpg' }),
    'wikimedia',
  );
  assert.equal(sourceOf({ tags: [], source: 'javascript:alert(1)' }), 'library');
  assert.equal(sourceOf(LIB[4] as LibraryReference), 'library');
});

test('filterLibrary combines text, source, project, shot, tag and sort', () => {
  const ids = (f: Partial<typeof EMPTY_FILTER>) =>
    filterLibrary(LIB, PROJECTS, { ...EMPTY_FILTER, ...f }).map((r) => r.id);
  assert.deepEqual(ids({}), ['1', '2', '3', '4', '5']);
  assert.deepEqual(ids({ project: 'faro-de-invierno' }), ['1', '2']);
  assert.deepEqual(ids({ project: 'costa', tag: 'plano' }), ['3']);
  assert.deepEqual(ids({ source: 'pexels' }), ['3']);
  assert.deepEqual(ids({ source: 'library' }), ['2', '4', '5']);
  assert.deepEqual(ids({ shot: '2.1' }), ['2', '4']);
  assert.deepEqual(ids({ text: 'costa de' }), ['3']);
  assert.deepEqual(ids({ text: 'project:' }), []);
  assert.deepEqual(ids({ sort: 'oldest' }), ['5', '4', '3', '2', '1']);
  assert.deepEqual(ids({ sort: 'title' }).slice(0, 2), ['1', '2']);
  assert.equal(isFiltered(EMPTY_FILTER), false);
  assert.equal(isFiltered({ ...EMPTY_FILTER, sort: 'title' }), false);
  assert.equal(isFiltered({ ...EMPTY_FILTER, tag: 'luz' }), true);
});

test('the project and shot selects only offer what some reference uses', () => {
  assert.deepEqual(
    libraryProjects(LIB, PROJECTS).map((p) => p.slug),
    ['costa', 'faro-de-invierno'],
  );
  assert.deepEqual(libraryShots(LIB), ['1.1', '2.1', '3.2']);
});

test('parseTagInput trims, lower-cases and drops empties and repeats', () => {
  assert.deepEqual(parseTagInput(' Luz, plano ,, LUZ,'), ['luz', 'plano']);
  assert.deepEqual(parseTagInput(''), []);
});

test('an Instagram link is its own source and its system tags never show as chips', () => {
  const ig: LibraryReference = {
    id: 'i1',
    asset: 'a1',
    title: 'Luz baja',
    source: 'https://www.instagram.com/p/DKq3x9aRt2L/',
    tags: ['instagram', 'author:mareasdelnorte', 'collection:luz', 'niebla'],
    note: null,
  };
  assert.equal(sourceOf(ig), 'instagram');
  assert.deepEqual(userTags(ig.tags), ['niebla']);
  assert.deepEqual(
    filterLibrary([ig], [], { ...EMPTY_FILTER, source: 'instagram' }).map((r) => r.id),
    ['i1'],
  );
  assert.equal(filterLibrary([ig], [], { ...EMPTY_FILTER, source: 'unsplash' }).length, 0);
  assert.equal(filterLibrary([ig], [], { ...EMPTY_FILTER, text: 'mareasdelnorte' }).length, 1);
  assert.equal(PROVIDER_IDS.includes('instagram' as never), false);
});
