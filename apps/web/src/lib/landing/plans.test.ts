// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { getMessages } from '../i18n/index.ts';
import { pricingView, readCatalogue } from './plans.ts';

// An invented catalogue with the shape of `GET /cloud/plans`: no real plan or price.
const catalogue = {
  currency: 'eur',
  tax_included: false,
  display_tax_rate: '0.21',
  display_tax_label: 'IVA',
  plans: [
    {
      id: 'solo',
      name: 'Solo',
      editor_seats: 1,
      active_projects: 2,
      storage_gb: 2,
      monthly_ai_credits: null,
      one_time_ai_credits: 50,
      features: [],
      audit_retention_days: null,
      price_monthly_cents: null,
      price_yearly_cents: null,
      extra_editor_monthly_cents: null,
    },
    {
      id: 'crew',
      name: 'Crew',
      editor_seats: 5,
      active_projects: null,
      storage_gb: 2000,
      monthly_ai_credits: 2500,
      one_time_ai_credits: null,
      features: ['animatic', 'mcp', 'something-new'],
      audit_retention_days: 90,
      price_monthly_cents: 1000,
      price_yearly_cents: 10000,
      extra_editor_monthly_cents: 300,
    },
  ],
  credit_packs: [
    { id: 'p1', name: 'Pack', credits: 1000, price_cents: 900, expires_months: 12 },
    { id: 'p2', name: 'Pack', credits: 5000, price_cents: 4000, expires_months: 12 },
  ],
  trial: { plan: 'crew', days: 14, ai_credits: 50 },
};
const es = getMessages('es').landing.pricing;
const en = getMessages('en').landing.pricing;
/** Kept apart from the figures so the page of amounts stays in the invented catalogue. */
const EURO = '\u20ac';
const nbsp = (text: string) => text.replace(/ | /g, ' ');

test('prices are shown with the display tax added and say so', () => {
  const view = pricingView(catalogue, es, 'es');
  assert.ok(view);
  assert.equal(view.kicker, 'Precios · IVA incluido');
  const [solo, crew] = view.cards;
  assert.equal(solo?.price, 'Gratis');
  assert.equal(solo?.period, 'Para siempre');
  assert.equal(nbsp(crew?.price ?? ''), `12,10 ${EURO}`);
  assert.equal(crew?.period, 'Al mes · IVA incluido');
});

test('a card lists what the plan sends, and nothing it does not know', () => {
  const view = pricingView(catalogue, es, 'es');
  const [solo, crew] = view?.cards ?? [];
  assert.deepEqual(solo?.lines, [
    '1 editor',
    '2 proyectos activos',
    '2 GB',
    '50 créditos de IA una vez',
  ]);
  assert.deepEqual(crew?.lines.map(nbsp), [
    `5 editores · +3,63 ${EURO} cada editor extra`,
    'Proyectos sin límite',
    '2 TB',
    '2500 créditos de IA al mes',
    'Animatic para Resolve',
    'Claude por MCP',
    'Registro de auditoría de 90 días',
  ]);
  assert.equal(crew?.badge, '14 días sin tarjeta');
  assert.equal(crew?.highlight, true);
  assert.equal(solo?.badge, null);
  assert.equal(solo?.highlight, false);
});

test('the small print names the packs with tax and how long they last', () => {
  const view = pricingView(catalogue, es, 'es');
  assert.equal(view?.fine.length, 4);
  assert.match(
    nbsp(view?.fine[2] ?? ''),
    new RegExp(
      `^Créditos sueltos: 1000 por 10,89 ${EURO}, 5000 por 48,40 ${EURO}\\. Duran 12 meses\\.$`,
    ),
  );
});

test('a net catalogue with no display rate claims no tax', () => {
  const view = pricingView({ ...catalogue, display_tax_rate: null }, en, 'en');
  assert.equal(view?.kicker, 'Pricing');
  assert.equal(view?.cards[1]?.price, `${EURO}10`);
  assert.equal(view?.cards[1]?.period, 'Per month');
  assert.equal(
    view?.fine.some((line) => /tax|VAT/i.test(line)),
    false,
  );
});

test('a catalogue that already includes tax is shown as it is', () => {
  const view = pricingView({ ...catalogue, tax_included: true }, en, 'en');
  assert.equal(view?.cards[1]?.price, `${EURO}10`);
  assert.equal(view?.cards[1]?.period, 'Per month · IVA included');
});

test('packs with different lifetimes do not claim one', () => {
  const packs = [
    { id: 'a', name: 'A', credits: 100, price_cents: 100, expires_months: 6 },
    { id: 'b', name: 'B', credits: 200, price_cents: 200, expires_months: 12 },
  ];
  const view = pricingView({ ...catalogue, credit_packs: packs }, en, 'en');
  assert.equal(
    view?.fine.some((line) => /last/.test(line)),
    false,
  );
});

test('an answer that is not a catalogue draws no section', () => {
  for (const bad of [
    null,
    'nope',
    {},
    { currency: 'eur' },
    { currency: 'eur', plans: [] },
    { currency: 'euros', plans: catalogue.plans },
  ])
    assert.equal(pricingView(bad, es, 'es'), null);
  assert.equal(
    readCatalogue({ currency: 'eur', plans: [{ id: 'x' }, catalogue.plans[0]] })?.plans.length,
    1,
  );
});
