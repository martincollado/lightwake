// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  type ActivityWords,
  activityDetail,
  activitySentence,
  entityHref,
  entityLabel,
} from './activityText.ts';
import type { ActivityItem } from './collab.ts';

const words: ActivityWords = {
  sentences: {
    'comment.created': '{name} comentó en {label}',
    'generation.approval_requested': '{name} pidió aprobar un gasto · {cost}',
    'project.member_set': '{name} dio acceso a {who} como {role}',
    other: '{name} cambió algo',
  },
  you: 'tú',
  someone: 'Alguien',
  system: 'El sistema',
  canvas: 'el lienzo',
  roles: { editor: 'editor', viewer: 'lector' },
};

const item = (over: Partial<ActivityItem>): ActivityItem => ({
  id: '1',
  at: '2026-11-24T10:00:00Z',
  actor: { member_id: 'm1', name: 'Iker Sanz' },
  via: 'web',
  action: 'comment.created',
  type: 'comentario',
  entity: { kind: 'thread', ref: 't1', label: '1.2' },
  detail: {},
  pending: false,
  ...over,
});

describe('activity sentences', () => {
  it('names the person, marks yours with «(tú)», or someone/the system when there is no person', () => {
    assert.equal(activitySentence(item({}), words, 'x', 'es'), 'Iker Sanz comentó en 1.2');
    assert.equal(activitySentence(item({}), words, 'm1', 'es'), 'Iker Sanz (tú) comentó en 1.2');
    assert.equal(
      activitySentence(item({ actor: null, via: 'mcp' }), words, null, 'es'),
      'Alguien comentó en 1.2',
    );
    assert.equal(
      activitySentence(item({ actor: null, via: 'worker' }), words, null, 'es'),
      'El sistema comentó en 1.2',
    );
  });

  it('writes the cost in the language of the page and drops a dangling separator without it', () => {
    const ask = item({ action: 'generation.approval_requested', detail: { cost: '0.9000' } });
    assert.match(activitySentence(ask, words, null, 'es'), /0,90/);
    assert.equal(
      activitySentence(
        item({ action: 'generation.approval_requested', detail: {} }),
        words,
        null,
        'es',
      ),
      'Iker Sanz pidió aprobar un gasto',
    );
  });

  it('falls back to a generic sentence for an action it has no words for', () => {
    assert.equal(
      activitySentence(item({ action: 'x.y' }), words, null, 'es'),
      'Iker Sanz cambió algo',
    );
  });

  it('fills who and a translated role for an access change', () => {
    const grant = item({
      action: 'project.member_set',
      detail: { who: 'carla@example.org', role: 'viewer' },
    });
    assert.equal(
      activitySentence(grant, words, null, 'es'),
      'Iker Sanz dio acceso a carla@example.org como lector',
    );
  });
});

describe('activity labels', () => {
  it('says «el lienzo» for a thread on an empty spot and keeps real names', () => {
    const spot = item({ entity: { kind: 'thread', ref: 't', label: 'canvas' } });
    assert.equal(activitySentence(spot, words, null, 'es'), 'Iker Sanz comentó en el lienzo');
    assert.equal(entityLabel(item({}), words), '1.2');
  });
});

describe('activity links and detail', () => {
  it('leads to the sheet of a shot, the sites, the canvas, spend or the project', () => {
    assert.equal(
      entityHref(item({ entity: { kind: 'shot', ref: '1.2', label: '1.2' } }), 'faro'),
      '/p/faro/planos/1.2',
    );
    assert.equal(
      entityHref(item({ entity: { kind: 'location', ref: 'Muelle', label: 'Muelle' } }), 'faro'),
      '/p/faro/sitios',
    );
    assert.equal(entityHref(item({}), 'faro'), '/p/faro/lienzo');
    assert.equal(
      entityHref(item({ entity: { kind: 'generation', ref: 'g', label: null } }), 'faro'),
      '/p/faro/gasto',
    );
    assert.equal(
      entityHref(item({ entity: { kind: 'project', ref: 'faro', label: null } }), 'a b'),
      '/p/a%20b',
    );
  });

  it('shows the quote of a comment and only the detail the page has a word for', () => {
    const names = { status: 'ESTADO' };
    const d = activityDetail(
      item({
        detail: {
          thread: 't',
          excerpt: 'mejor 35 mm',
          status: 'safe',
          raw_key: '50 mm',
          empty: '',
        },
      }),
      names,
    );
    assert.equal(d.quote, '«mejor 35 mm»');
    assert.deepEqual(d.pairs, [{ key: 'ESTADO', value: 'safe' }]);
    assert.deepEqual(activityDetail(item({}), names), { quote: null, pairs: [] });
  });
});
