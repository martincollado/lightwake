// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  buildReviewBody,
  buttonWithCost,
  costText,
  type EnrichGeneration,
  type EnrichPhase,
  type EnrichStatusBody,
  enrichReducer,
  type GearModelSheet,
  latestFirmware,
  type ModelField,
  modelIdOfKey,
  POLL_TIMEOUT_MS,
  pollDelay,
  proposalSummary,
  reasonOf,
  reviewRows,
  reviewState,
  safeSourceUrl,
  sourceHost,
  validateText,
  valueFromText,
} from './gearEnrich.ts';
import { CATALOGUE, keyPaths, LOCALES } from './i18n/index.ts';

const official = (value: unknown): ModelField => ({
  value,
  source_url: 'https://www.dji.com/global/mavic-3-pro/specs',
  official: true,
  confidence: 'high',
});
const shop = (value: unknown): ModelField => ({
  value,
  source_url: 'https://shop.example.com/p/1',
  official: false,
  confidence: 'medium',
});

const fields: Record<string, ModelField> = {
  weight_g: shop(958),
  drone_class: official('C1'),
  codecs: official(['H.264', 'H.265']),
  battery_life_min: shop(43),
};

describe('cost text', () => {
  it('formats the estimate for the locale, with a tilde (it is a ceiling)', () => {
    assert.match(costText('es', 0.12), /^~0,12\s?\$/);
    assert.match(costText('en', 0.12), /^~\$0\.12$/);
  });

  it('gives nothing without an estimate and the plain label then', () => {
    assert.equal(costText('es', null), '');
    assert.equal(buttonWithCost('A · {cost}', 'A', 'es', null), 'A');
    assert.match(buttonWithCost('A · {cost}', 'A', 'es', 0.5), /^A · ~0,50/);
  });
});

describe('sources', () => {
  it('shows the host without www and refuses anything that is not http(s)', () => {
    assert.equal(sourceHost('https://www.dji.com/global/x'), 'dji.com');
    assert.equal(sourceHost('javascript:alert(1)'), null);
    assert.equal(sourceHost('not a url'), null);
    assert.equal(sourceHost(null), null);
    assert.equal(safeSourceUrl('javascript:alert(1)'), null);
    assert.equal(safeSourceUrl('https://dji.com/a'), 'https://dji.com/a');
  });

  it('reads the model id out of a catalogue key', () => {
    assert.equal(modelIdOfKey('model:abc'), 'abc');
    assert.equal(modelIdOfKey('dji-mini-4-pro'), null);
    assert.equal(modelIdOfKey('model:'), null);
    assert.equal(modelIdOfKey(null), null);
  });

  it('reads the latest firmware an accepted sheet remembers', () => {
    const model = {
      specs: {
        latest_firmware: {
          value: 'v01.00.0300',
          source_url: 'https://dji.com/d',
          searched_at: '2026-11-23T10:00:00+00:00',
        },
      },
    };
    assert.deepEqual(latestFirmware(model), {
      value: 'v01.00.0300',
      sourceUrl: 'https://dji.com/d',
      searchedAt: '2026-11-23T10:00:00+00:00',
    });
    assert.equal(latestFirmware({ specs: {} }), null);
    assert.equal(latestFirmware({ specs: { latest_firmware: { value: '' } } }), null);
    assert.equal(latestFirmware(null), null);
  });
});

describe('review rows and red logic', () => {
  it('flags a regulatory field without an official source, never the others', () => {
    const rows = reviewRows(fields);
    const red = rows.filter((r) => r.red).map((r) => r.name);
    assert.deepEqual(red, ['weight_g']);
    assert.equal(rows.find((r) => r.name === 'battery_life_min')?.red, false);
    assert.equal(rows.find((r) => r.name === 'drone_class')?.official, true);
  });

  it('lists regulatory fields first, lists as comma text', () => {
    const rows = reviewRows(fields);
    assert.deepEqual(rows.map((r) => r.name).slice(0, 2), ['weight_g', 'drone_class']);
    assert.equal(rows.find((r) => r.name === 'codecs')?.text, 'H.264, H.265');
  });

  it('an edited official regulatory field loses its source and turns red (as the API does)', () => {
    const rows = reviewRows(fields, { drone_class: 'C2' });
    const row = rows.find((r) => r.name === 'drone_class');
    assert.equal(row?.red, true);
    assert.equal(row?.official, false);
    assert.equal(row?.changed, true);
    // Typing the original value back is not an edit.
    const back = reviewRows(fields, { drone_class: 'C1' }).find((r) => r.name === 'drone_class');
    assert.equal(back?.red, false);
    assert.equal(back?.changed, false);
  });

  it('a removed regulatory field asks for nothing', () => {
    const rows = reviewRows(fields, { weight_g: '' });
    const row = rows.find((r) => r.name === 'weight_g');
    assert.equal(row?.removed, true);
    assert.equal(row?.red, false);
  });

  it('accepting needs the tick while a red field remains', () => {
    const base = { fields, edits: {}, brand: 'DJI', model: 'Mavic 3 Pro' };
    assert.equal(reviewState({ ...base, ack: false }).canAccept, false);
    assert.equal(reviewState({ ...base, ack: true }).canAccept, true);
    // No red field, no tick needed.
    const clean = { ...base, fields: { drone_class: official('C1') } };
    assert.equal(reviewState({ ...clean, ack: false }).needsAck, false);
    assert.equal(reviewState({ ...clean, ack: false }).canAccept, true);
  });

  it('needs a brand, a model, valid values and at least one field', () => {
    const ok = { fields, edits: {}, ack: true, brand: 'DJI', model: 'Mavic' };
    assert.equal(reviewState({ ...ok, brand: ' ' }).canAccept, false);
    assert.equal(reviewState({ ...ok, model: '' }).canAccept, false);
    assert.equal(reviewState({ ...ok, edits: { battery_life_min: 'a lot' } }).canAccept, false);
    const gone = { weight_g: '', drone_class: '', codecs: '', battery_life_min: '' };
    const state = reviewState({ ...ok, edits: gone });
    assert.equal(state.remaining, 0);
    assert.equal(state.canAccept, false);
  });

  it('counts a proposal for the list', () => {
    const model = { fields, flags: { weight_g: 'red' } } as unknown as GearModelSheet;
    assert.deepEqual(proposalSummary(model), { fields: 4, red: 1 });
  });
});

describe('typing values', () => {
  it('validates against the field type and range, like the API', () => {
    assert.equal(validateText('weight_g', '958'), true);
    assert.equal(validateText('weight_g', '958.5'), false);
    assert.equal(validateText('weight_g', '0'), false);
    assert.equal(validateText('aperture_max', '2,8'), true);
    assert.equal(validateText('aperture_max', '2.8'), true);
    assert.equal(validateText('aperture_max', '99'), false);
    assert.equal(validateText('drone_class', 'c2'), true);
    assert.equal(validateText('drone_class', 'C9'), false);
    assert.equal(validateText('codecs', 'H.264, H.265'), true);
    assert.equal(validateText('mount', 'sony-e'), true);
    assert.equal(validateText('unknown_field', 'x'), false);
    assert.equal(validateText('weight_g', ''), true); // dropping a field is fine
  });

  it('turns text into the value sent', () => {
    assert.equal(valueFromText('weight_g', '958'), 958);
    assert.equal(valueFromText('aperture_max', '2,8'), 2.8);
    assert.equal(valueFromText('drone_class', 'c1'), 'C1');
    assert.deepEqual(valueFromText('codecs', 'H.264,  H.265, '), ['H.264', 'H.265']);
    assert.equal(valueFromText('mount', ' sony-e '), 'sony-e');
    assert.equal(valueFromText('mount', '  '), null);
  });

  it('sends only what changed, null to drop, and the yes only when it applies', () => {
    const body = buildReviewBody({
      fields,
      edits: { battery_life_min: '45', codecs: '' },
      brand: 'DJI',
      model: 'Mavic 3 Pro',
      original: { brand: 'DJI', model: 'Mavic 3 Pro' },
      ack: true,
    });
    assert.deepEqual(body.fields, { battery_life_min: 45, codecs: null });
    assert.equal(body.accept_unofficial_regulatory, true); // weight_g is still red
    assert.equal(body.brand, undefined);
    const renamed = buildReviewBody({
      fields: { drone_class: official('C1') },
      edits: {},
      brand: 'DJI ',
      model: 'Mavic',
      original: { brand: 'DJI', model: 'Mavic 3' },
      ack: true,
    });
    assert.equal(renamed.accept_unofficial_regulatory, undefined);
    assert.equal(renamed.brand, undefined);
    assert.equal(renamed.model, 'Mavic');
  });
});

const gen = (over: Partial<EnrichGeneration> = {}): EnrichGeneration => ({
  id: 'g1',
  provider: 'anthropic',
  model: null,
  kind: 'gear_specs',
  target: {},
  status: 'budgeted',
  estimated_cost: 0.12,
  actual_cost: null,
  cost_unit: 'USD',
  approved_at: null,
  error: null,
  ...over,
});
const body = (
  over: Partial<EnrichGeneration>,
  model_id: string | null = null,
): EnrichStatusBody => ({
  generation: gen(over),
  model_id,
  model: null,
});

describe('the flow as a state machine', () => {
  const idle: EnrichPhase = { kind: 'idle' };
  const budgeted = (): EnrichPhase =>
    enrichReducer(enrichReducer(idle, { type: 'budget' }), {
      type: 'budgeted',
      generation: gen(),
      estimate: 0.12,
    });
  const running = (now = 1000): EnrichPhase =>
    enrichReducer(enrichReducer(budgeted(), { type: 'approve' }), { type: 'approved', now });

  it('goes idle -> budgeting -> budgeted without ever spending', () => {
    assert.equal(enrichReducer(idle, { type: 'budget' }).kind, 'budgeting');
    assert.equal(budgeted().kind, 'budgeted');
  });

  it('only an explicit approve moves a budget to running', () => {
    // Events that are not the approval do nothing to a budgeted generation.
    for (const event of [
      { type: 'approved', now: 1 },
      { type: 'poll', body: body({ status: 'completed' }, 'm1'), now: 2, mode: 'specs' },
      { type: 'tick', now: 3 },
    ] as const) {
      assert.equal(enrichReducer(budgeted(), event).kind, 'budgeted');
    }
    assert.equal(enrichReducer(budgeted(), { type: 'approve' }).kind, 'approving');
    assert.equal(running().kind, 'running');
  });

  it('cannot approve from idle', () => {
    assert.equal(enrichReducer(idle, { type: 'approve' }).kind, 'idle');
  });

  it('keeps polling while approved or running', () => {
    for (const status of ['approved', 'running'] as const) {
      const next = enrichReducer(running(), {
        type: 'poll',
        body: body({ status }),
        now: 5000,
        mode: 'specs',
      });
      assert.equal(next.kind, 'running');
    }
  });

  it('specs: completed with a sheet goes to review, without one it is a store failure', () => {
    const withSheet = enrichReducer(running(), {
      type: 'poll',
      body: body({ status: 'completed' }, 'm1'),
      now: 2000,
      mode: 'specs',
    });
    assert.deepEqual(withSheet, { kind: 'review', modelId: 'm1' });
    const without = enrichReducer(running(), {
      type: 'poll',
      body: body({ status: 'completed' }),
      now: 2000,
      mode: 'specs',
    });
    assert.equal(without.kind, 'store_failed');
  });

  it('firmware: completed is done even though no sheet row carries the generation', () => {
    const next = enrichReducer(running(), {
      type: 'poll',
      body: body({ status: 'completed' }),
      now: 2000,
      mode: 'firmware',
    });
    assert.equal(next.kind, 'done');
  });

  it('completed with no_fields is paid but empty, in both modes', () => {
    for (const mode of ['specs', 'firmware'] as const) {
      const next = enrichReducer(running(), {
        type: 'poll',
        body: body({ status: 'completed', error: 'no_fields' }, 'm1'),
        now: 2000,
        mode,
      });
      assert.equal(next.kind, 'no_fields');
    }
  });

  it('a failed generation ends with its error', () => {
    const next = enrichReducer(running(), {
      type: 'poll',
      body: body({ status: 'failed', error: 'boom' }),
      now: 2000,
      mode: 'specs',
    });
    assert.deepEqual(next, { kind: 'failed', error: 'boom' });
  });

  it('stops polling after the timeout, by poll or by tick (failed calls)', () => {
    const late = 1000 + POLL_TIMEOUT_MS;
    const byPoll = enrichReducer(running(), {
      type: 'poll',
      body: body({ status: 'running' }),
      now: late,
      mode: 'specs',
    });
    assert.deepEqual(byPoll, { kind: 'timeout', generationId: 'g1' });
    assert.equal(enrichReducer(running(), { type: 'tick', now: late }).kind, 'timeout');
    assert.equal(enrichReducer(running(), { type: 'tick', now: late - 1 }).kind, 'running');
  });

  it('a result that arrives right at the deadline still counts', () => {
    const next = enrichReducer(running(), {
      type: 'poll',
      body: body({ status: 'completed' }, 'm1'),
      now: 1000 + POLL_TIMEOUT_MS,
      mode: 'specs',
    });
    assert.equal(next.kind, 'review');
  });

  it('an unavailable answer comes with its reason; a refused approval goes back or ends', () => {
    const budgeting = enrichReducer(idle, { type: 'budget' });
    assert.deepEqual(enrichReducer(budgeting, { type: 'unavailable', reason: 'no_key' }), {
      kind: 'unavailable',
      reason: 'no_key',
    });
    const approving = enrichReducer(budgeted(), { type: 'approve' });
    assert.equal(
      enrichReducer(approving, { type: 'approve-refused', reason: null }).kind,
      'budgeted',
    );
    assert.deepEqual(enrichReducer(approving, { type: 'approve-refused', reason: 'cap_reached' }), {
      kind: 'unavailable',
      reason: 'cap_reached',
    });
  });

  it('discarding a budget ends it; a running search cannot be discarded', () => {
    assert.equal(enrichReducer(budgeted(), { type: 'discarded' }).kind, 'discarded');
    assert.equal(enrichReducer(running(), { type: 'discarded' }).kind, 'running');
    assert.equal(enrichReducer(running(), { type: 'budget' }).kind, 'running');
  });

  it('polls calmer as time passes', () => {
    assert.equal(pollDelay(0), 2000);
    assert.equal(pollDelay(30_000), 3000);
    assert.equal(pollDelay(120_000), 5000);
  });

  it('reads the reason of a refused request', () => {
    assert.equal(reasonOf({ reason: 'network_off' }), 'network_off');
    assert.equal(reasonOf({ reason: 'weird' }), null);
    assert.equal(reasonOf(undefined), null);
  });
});

describe('catalogue', () => {
  it('has the enrich copy in both languages with the same keys', () => {
    const es = new Set(keyPaths(CATALOGUE.es.gear.enrich));
    const en = new Set(keyPaths(CATALOGUE.en.gear.enrich));
    assert.deepEqual([...es].sort(), [...en].sort());
    assert.deepEqual([...LOCALES].sort(), ['en', 'es']);
  });

  it('labels every field the sheet can carry', () => {
    for (const locale of LOCALES) {
      const labels = Object.keys(CATALOGUE[locale].gear.enrich.review.field);
      for (const name of [
        'weight_g',
        'mtom_g',
        'drone_class',
        'focal_min_mm',
        'focal_max_mm',
        'aperture_max',
        'mount',
        'sensor',
        'codecs',
        'battery_life_min',
        'compatible_battery',
        'compatible_with',
        'filter_kind',
        'filter_thread_mm',
        'nd_stops_min',
        'nd_stops_max',
        'diameter_mm',
        'capacity_gb',
        'capacity_wh',
      ]) {
        assert.ok(labels.includes(name), `${locale}: ${name}`);
      }
    }
  });
});
