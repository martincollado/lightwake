// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  addablePieces,
  alertKindsByItem,
  buildAlertRows,
  CATEGORY_GROUPS,
  checklistText,
  chipCounts,
  crossRequirements,
  daysFrom,
  filterItems,
  GEAR_CATEGORIES,
  GEAR_PHOTO_MAX_BYTES,
  GEAR_STATUSES,
  type GearAlert,
  type GearDocument,
  type GearItem,
  type GearKit,
  groupByCategory,
  intOrNull,
  isPhotoJobFinished,
  kitSubline,
  maskedItem,
  maskNumber,
  maskSerial,
  mountLabel,
  moveItem,
  PHOTO_JOB_MAX_POLLS,
  papersCovering,
  photoLink,
  photoProblem,
  photoSrc,
  pickerGroups,
  pickerKits,
  rebaseEdits,
  specLine,
  specRows,
  subcategoryLabel,
} from './gear.ts';
import { CATALOGUE, keyPaths, LOCALES } from './i18n/index.ts';

function item(over: Partial<GearItem> & { id: string; name: string }): GearItem {
  return {
    category: 'camera',
    brand: null,
    model: null,
    catalog_key: null,
    serial_number: null,
    status: 'ready',
    purchased_on: null,
    notes: null,
    specs: {},
    photo_asset_id: null,
    photo_url: null,
    drone_class: null,
    weight_g: null,
    aircraft_registration: null,
    charge_cycles: null,
    cycle_limit: null,
    firmware_version: null,
    firmware_checked_on: null,
    next_service_on: null,
    external_key: null,
    summary: '',
    profile: null,
    created_at: null,
    updated_at: null,
    ...over,
  };
}

const a7 = item({
  id: 'a',
  name: 'Sony α7 IV',
  brand: 'Sony',
  model: 'ILCE-7M4',
  serial_number: '5012345887',
});
const lens = item({
  id: 'b',
  name: 'FE 24-70mm F2.8 GM II',
  category: 'lens',
  brand: 'Sony',
  summary: '24–70 mm f/2.8',
});
const mic = item({ id: 'c', name: 'Wireless GO II', category: 'microphone', brand: 'Rode' });
const rec = item({
  id: 'd',
  name: 'Zoom F3',
  category: 'recorder',
  brand: 'Zoom',
  status: 'in_repair',
});
const drone = item({
  id: 'e',
  name: 'Mavic 3 Pro',
  category: 'drone',
  drone_class: 'C2',
  weight_g: 958,
  summary: 'C2 · 958 g',
});
const retired = item({ id: 'f', name: 'Old rig', category: 'tripod', status: 'retired' });
const all = [a7, lens, mic, rec, drone, retired];

test('serials and numbers keep enough to tell pieces apart and never the whole value', () => {
  assert.equal(maskSerial('5012345887'), '5012•••887');
  assert.equal(maskSerial('1840AB09'), '18•••09');
  assert.equal(maskSerial('12'), '•••');
  assert.equal(maskSerial(null), null);
  assert.equal(maskSerial('   '), null);
  assert.equal(maskNumber('0-4417'), '0-4417');
  assert.equal(maskNumber('ESP-RPAS-0000123'), 'ESP-RPAS-000•••');
  assert.ok(!maskSerial('5012345887')?.includes('34588'));
});

test('maskedItem masks the serial and the aircraft registration, nothing else', () => {
  const masked = maskedItem(
    item({
      id: 'x',
      name: 'Drone',
      serial_number: '1581F5FKD23A04C2',
      aircraft_registration: 'ESP123456789',
    }),
  );
  assert.equal(masked.serial_number, '1581•••4C2');
  assert.equal(masked.aircraft_registration, 'ESP1•••789');
  assert.equal(masked.name, 'Drone');
});

test('filterItems: category, group, status and every word of the search', () => {
  assert.deepEqual(
    filterItems(all, { category: 'lens' }).map((i) => i.id),
    ['b'],
  );
  assert.deepEqual(
    filterItems(all, { category: 'sound' }).map((i) => i.id),
    ['c', 'd'],
  );
  assert.deepEqual(
    filterItems(all, { status: 'in_repair' }).map((i) => i.id),
    ['d'],
  );
  assert.deepEqual(
    filterItems(all, { q: 'sony 24' }).map((i) => i.id),
    ['b'],
  );
  assert.deepEqual(
    filterItems(all, { q: '5012' }).map((i) => i.id),
    ['a'],
  );
  // an unknown category or status filters nothing instead of hiding everything
  assert.equal(filterItems(all, { category: 'nope', status: 'nope' }).length, all.length);
});

test('chipCounts follow the catalogue order, join the sound group and skip empty categories', () => {
  const chips = chipCounts(all);
  assert.deepEqual(
    chips.map((c) => c.key),
    ['camera', 'lens', 'drone', 'sound', 'tripod'],
  );
  assert.equal(chips.find((c) => c.key === 'sound')?.count, 2);
  assert.ok(Object.keys(CATEGORY_GROUPS).every((k) => !GEAR_CATEGORIES.includes(k as never)));
});

test('groupByCategory keeps the catalogue order', () => {
  assert.deepEqual(
    groupByCategory(all).map((g) => g.category),
    ['camera', 'lens', 'drone', 'microphone', 'recorder', 'tripod'],
  );
});

test('specLine: the API summary, the cycles of a battery, the mount of a camera, else nothing', () => {
  const copy = { cycles: '{cycles} de {limit} ciclos', cyclesNoLimit: '{cycles} ciclos' };
  assert.equal(specLine(lens, copy).text, '24–70 mm f/2.8');
  const battery = item({
    id: 'g',
    name: 'Bat',
    category: 'battery',
    charge_cycles: 182,
    cycle_limit: 200,
  });
  assert.deepEqual(specLine(battery, copy, true), { text: '182 de 200 ciclos', tone: 'warn' });
  assert.equal(specLine({ ...battery, cycle_limit: null }, copy).text, '182 ciclos');
  const cam = item({ id: 'h', name: 'Cam', specs: { mount: 'sony-e', sensor: 'full_frame' } });
  assert.equal(specLine(cam, copy).text, 'E · full frame');
  assert.equal(specLine(mic, copy).text, '');
  assert.equal(mountLabel('canon-rf'), 'RF');
});

test('alert rows: severity order, locale dates, relative time and where each action leads', () => {
  const alerts: GearAlert[] = [
    {
      id: 'firmware_stale.e',
      kind: 'firmware_stale',
      severity: 'warn',
      item_id: 'e',
      document_id: null,
      params: { name: 'Mavic 3 Pro', days: '101', date: '2026-08-14' },
    },
    {
      id: 'doc_expired.d1',
      kind: 'doc_expired',
      severity: 'error',
      item_id: null,
      document_id: 'd1',
      params: { kind: 'insurance', date: '2026-11-02', days: '21' },
    },
    {
      id: 'doc_expiring.d2',
      kind: 'doc_expiring',
      severity: 'warn',
      item_id: null,
      document_id: 'd2',
      params: { kind: 'operator_registration', date: '2026-12-05', days: '12' },
    },
    {
      id: 'cycles_near_limit.g',
      kind: 'cycles_near_limit',
      severity: 'warn',
      item_id: 'g',
      document_id: null,
      params: { name: 'Batería Mini 4 Pro #2', cycles: '182', limit: '200' },
    },
  ];
  const documents: GearDocument[] = [
    {
      id: 'd1',
      kind: 'insurance',
      holder: 'Aseguradora Ejemplo',
      number: '0-4417',
      issuer: null,
      valid_until: '2026-11-02',
      item_id: null,
      notes: null,
      state: 'expired',
    },
    {
      id: 'd2',
      kind: 'operator_registration',
      holder: 'A. Ejemplo',
      number: 'ESP-RPAS-0000123',
      issuer: null,
      valid_until: '2026-12-05',
      item_id: null,
      notes: null,
      state: 'expiring',
    },
  ];
  const copy = CATALOGUE.es.gear;
  const rows = buildAlertRows(alerts, {
    items: all,
    documents,
    copy: copy.alerts,
    locale: 'es',
    statusLabels: copy.status,
    docKindLabels: copy.docKind,
  });
  assert.equal(rows[0]?.severity, 'error');
  assert.equal(rows[0]?.title, 'Seguro · caducado el 2 nov 2026');
  assert.equal(rows[0]?.detail, '0-4417 · cubre la operación del espacio');
  assert.equal(rows[0]?.actionLabel, 'Renovar');
  assert.equal(rows[0]?.href, '/material/papeles');
  const expiring = rows.find((r) => r.kind === 'doc_expiring');
  assert.equal(expiring?.title, 'Registro de operador · caduca en 12 días');
  assert.match(expiring?.detail ?? '', /ESP-RPAS-000•••/);
  assert.match(expiring?.detail ?? '', /5 dic 2026/);
  const cycles = rows.find((r) => r.kind === 'cycles_near_limit');
  assert.equal(cycles?.detail, 'Al 91 % del límite que escribiste.');
  const firmware = rows.find((r) => r.kind === 'firmware_stale');
  assert.equal(firmware?.actionLabel, 'Registrar firmware');
  assert.equal(firmware?.href, '/material/e?mantenimiento=firmware');
  assert.equal(firmware?.detail, 'Última comprobación hace 101 días.');
});

test('alert rows in English use the English copy', () => {
  const copy = CATALOGUE.en.gear;
  const rows = buildAlertRows(
    [
      {
        id: 'service_soon.e',
        kind: 'service_soon',
        severity: 'warn',
        item_id: 'e',
        document_id: null,
        params: { name: 'Mavic 3 Pro', date: '2027-01-15', days: '1' },
      },
    ],
    {
      items: all,
      documents: [],
      copy: copy.alerts,
      locale: 'en',
      statusLabels: copy.status,
      docKindLabels: copy.docKind,
    },
  );
  assert.equal(rows[0]?.title, 'Mavic 3 Pro · service on Jan 15, 2027');
  assert.equal(rows[0]?.detail, 'Due in 1 day.');
});

test('alertKindsByItem indexes the alerts that belong to a piece', () => {
  const map = alertKindsByItem([
    {
      id: '1',
      kind: 'cycles_near_limit',
      severity: 'warn',
      item_id: 'g',
      document_id: null,
      params: {},
    },
    {
      id: '2',
      kind: 'doc_expired',
      severity: 'error',
      item_id: null,
      document_id: 'd',
      params: {},
    },
  ]);
  assert.ok(map.get('g')?.has('cycles_near_limit'));
  assert.equal(map.size, 1);
});

const doc = (
  over: Partial<GearDocument> & { id: string; kind: GearDocument['kind'] },
): GearDocument => ({
  holder: null,
  number: null,
  issuer: null,
  valid_until: null,
  item_id: null,
  notes: null,
  state: 'valid',
  ...over,
});

test('crossRequirements: papers settle what they can, the rest stays «check it»', () => {
  const docs = [
    doc({ id: '1', kind: 'operator_registration', state: 'expiring', valid_until: '2026-12-05' }),
    doc({ id: '2', kind: 'pilot_a1_a3', state: 'valid' }),
    doc({ id: '3', kind: 'insurance', state: 'expired', valid_until: '2026-11-02' }),
    doc({ id: '4', kind: 'insurance', state: 'valid', item_id: 'other-drone' }),
  ];
  const rows = crossRequirements(
    [
      'operator_registration',
      'pilot_a2_or_a1_a3',
      'insurance',
      'remote_id',
      'operational_authorisation',
      'no_pilot_cert_under_250',
    ],
    docs,
    'e',
  );
  assert.deepEqual(
    rows.map((r) => r.state),
    ['expiring', 'ok', 'expired', 'check', 'check', 'note'],
  );
  // the insurance of ANOTHER piece does not cover this one
  assert.equal(rows[2]?.document?.id, '3');
});

test('crossRequirements: no paper is missing, undated is never in force', () => {
  assert.equal(crossRequirements(['pilot_a1_a3'], [], 'e')[0]?.state, 'missing');
  const undated = crossRequirements(
    ['insurance'],
    [doc({ id: '1', kind: 'insurance', state: 'undated' })],
    'e',
  );
  assert.equal(undated[0]?.state, 'expired');
});

test('papersCovering: own papers, plus the operation-wide ones for a drone only', () => {
  const docs = [doc({ id: '1', kind: 'insurance' }), doc({ id: '2', kind: 'other', item_id: 'a' })];
  assert.deepEqual(
    papersCovering(drone, docs).map((d) => d.id),
    ['1'],
  );
  assert.deepEqual(
    papersCovering(a7, docs).map((d) => d.id),
    ['2'],
  );
});

test('subcategoryLabel joins with the locale word and is empty outside the open category', () => {
  const p = {
    subcategories: ['A2', 'A3'],
    outside_open: false,
    requirements: [],
    summary_key: 'a2_a3_c2',
  };
  assert.equal(subcategoryLabel(p, 'o'), 'A2 o A3');
  assert.equal(subcategoryLabel({ ...p, outside_open: true, subcategories: [] }, 'o'), '');
  assert.equal(subcategoryLabel(undefined, 'o'), '');
});

test('specRows translate the known keys and hide empty or structured values', () => {
  const rows = specRows(
    { focal_min_mm: 24, mount: 'sony-e', odd_key: 'x', empty: '', nested: { a: 1 }, flag: true },
    CATALOGUE.es.gear.sheet.specLabels,
  );
  assert.deepEqual(
    rows.map((r) => r.label),
    ['Focal mínima (mm)', 'Montura', 'odd key'],
  );
});

test('checklistText fills the line and falls back to the key', () => {
  const copy = CATALOGUE.es.gear.check;
  const line = {
    key: 'charge.e',
    text_key: 'charge_battery_cycles',
    params: { name: 'Batería #1', cycles: '37' },
    item_ids: ['e'],
  };
  assert.equal(checklistText(copy, line), 'Cargar Batería #1 (37 ciclos)');
  assert.equal(checklistText(copy, { ...line, text_key: 'brand_new' }), 'brand_new');
});

test('picker: retired pieces are left out, filtered by the typed text and grouped', () => {
  assert.ok(!pickerGroups(all, '').some((g) => g.items.some((i) => i.id === 'f')));
  assert.deepEqual(
    pickerGroups(all, 'rode').map((g) => g.category),
    ['microphone'],
  );
  const kits: GearKit[] = [
    {
      id: 'k1',
      name: 'Dron costa',
      description: null,
      items: [drone],
      checklist: [],
      used_in_shots: 0,
    },
    {
      id: 'k2',
      name: 'Entrevista',
      description: null,
      items: [a7, mic],
      checklist: [],
      used_in_shots: 0,
    },
  ];
  assert.deepEqual(
    pickerKits(kits, 'mavic').map((k) => k.id),
    ['k1'],
  );
  assert.equal(pickerKits(kits, '').length, 2);
  assert.equal(kitSubline(kits[1] as GearKit, '2 piezas'), '2 piezas · Sony α7 IV, Wireless GO II');
  assert.deepEqual(
    addablePieces(all, ['a']).map((i) => i.id),
    ['b', 'c', 'd', 'e'],
  );
});

test('moveItem clamps and does not mutate', () => {
  const list = ['a', 'b', 'c'];
  assert.deepEqual(moveItem(list, 0, 1), ['b', 'a', 'c']);
  assert.deepEqual(moveItem(list, 0, -1), ['a', 'b', 'c']);
  assert.deepEqual(moveItem(list, 2, 5), ['a', 'b', 'c']);
  assert.deepEqual(list, ['a', 'b', 'c']);
});

test('small parsers', () => {
  assert.equal(intOrNull('12'), 12);
  assert.equal(intOrNull(''), null);
  assert.equal(intOrNull('-3'), null);
  assert.equal(daysFrom('2026-12-05', '2026-11-23'), 12);
  assert.equal(daysFrom('2026-11-02', '2026-11-23'), -21);
});

test('every gear enum has a label in both languages', () => {
  for (const locale of LOCALES) {
    const g = CATALOGUE[locale].gear;
    for (const c of GEAR_CATEGORIES) {
      assert.ok(g.category[c], `${locale} category ${c}`);
      assert.ok(g.categoryPlural[c], `${locale} plural ${c}`);
    }
    for (const s of GEAR_STATUSES) assert.ok(g.status[s], `${locale} status ${s}`);
    assert.deepEqual(keyPaths(g.check), keyPaths(CATALOGUE.es.gear.check));
  }
});

test('every key the API sends for alerts, requirements, regimes and checklist lines has copy', () => {
  const alertKinds = [
    'service_due',
    'service_soon',
    'firmware_stale',
    'firmware_unknown',
    'cycles_near_limit',
    'cycles_over_limit',
    'doc_expired',
    'doc_expiring',
    'doc_undated',
    'unavailable_assigned',
  ];
  const requirements = [
    'operator_registration',
    'pilot_a1_a3',
    'pilot_a2_or_a1_a3',
    'remote_id',
    'insurance',
    'operational_authorisation',
    'no_pilot_cert_under_250',
  ];
  const profiles = ['a1_light', 'a1_c1', 'a2_a3_c2', 'a3_only', 'outside_open'];
  const lines = [
    'charge_battery',
    'charge_battery_cycles',
    'format_card',
    'pack_filter',
    'pack_item',
    'camera_ready',
    'mic_power',
    'recorder_power',
    'light_power',
    'gimbal_balance',
    'drone_firmware',
    'drone_zones',
    'drone_operator_id',
    'drone_props',
    'drone_docs',
  ];
  for (const locale of LOCALES) {
    const g = CATALOGUE[locale].gear;
    for (const k of alertKinds)
      assert.ok(g.alerts.kind[k as keyof typeof g.alerts.kind], `${locale} alert ${k}`);
    for (const k of requirements) {
      assert.ok(g.regime.req[k as keyof typeof g.regime.req], `${locale} req ${k}`);
      assert.ok(g.regime.reqShort[k as keyof typeof g.regime.reqShort], `${locale} short ${k}`);
    }
    for (const k of profiles)
      assert.ok(g.regime.headline[k as keyof typeof g.regime.headline], `${locale} profile ${k}`);
    for (const k of lines) assert.ok(g.check[k as keyof typeof g.check], `${locale} check ${k}`);
  }
});

test('regime copy never says «puedes» or «you can»', () => {
  const flat = (v: unknown): string[] =>
    typeof v === 'string' ? [v] : Object.values(v as object).flatMap(flat);
  for (const text of [...flat(CATALOGUE.es.gear.regime), ...flat(CATALOGUE.en.gear.regime)]) {
    assert.doesNotMatch(text, /puedes (volar|grabar)|you can (fly|shoot)/i);
  }
});

test('rebaseEdits keeps typed edits, but lets the server win on a field it moved', () => {
  const before = { name: 'A', nextService: '2027-01-15', notes: '' };
  const current = { name: 'A2', nextService: '2027-02-01', notes: '' };
  const fresh = { name: 'A', nextService: '2027-06-01', notes: '' };
  assert.deepEqual(rebaseEdits(before, current, fresh), {
    name: 'A2', // edited by the user, untouched by the server
    nextService: '2027-06-01', // moved by the maintenance entry: the server wins
    notes: '',
  });
});

test('the «newer firmware» alert names both versions and points at the maintenance form', () => {
  for (const locale of LOCALES) {
    const copy = CATALOGUE[locale].gear;
    const [row] = buildAlertRows(
      [
        {
          id: 'firmware_outdated.f',
          kind: 'firmware_outdated',
          severity: 'warn',
          item_id: 'f',
          document_id: null,
          params: { name: 'Sony FX3', current: 'v2.00', latest: 'v3.00' },
        },
      ],
      {
        items: [{ id: 'f', name: 'Sony FX3' }],
        documents: [],
        copy: copy.alerts,
        locale,
        statusLabels: copy.status,
        docKindLabels: copy.docKind,
      },
    );
    assert.match(row?.title ?? '', /Sony FX3/);
    assert.match(row?.detail ?? '', /v2\.00/);
    assert.match(row?.detail ?? '', /v3\.00/);
    assert.equal(row?.href, '/material/f?mantenimiento=firmware');
  }
});

// ── Photo of a piece ─────────────────────────────────────────────────────────

test('photoProblem accepts what the API stores and names why a file is refused', () => {
  assert.equal(photoProblem({ type: 'image/png', size: 10 }), null);
  assert.equal(photoProblem({ type: 'image/jpeg', size: 10 }), null);
  assert.equal(photoProblem({ type: 'image/webp', size: 10 }), null);
  assert.equal(photoProblem({ type: 'image/heic', size: 10 }), 'type');
  assert.equal(photoProblem({ type: 'image/gif', size: 10 }), 'type');
  assert.equal(photoProblem({ type: 'image/svg+xml', size: 10 }), 'type');
  assert.equal(photoProblem({ type: 'image/png', size: GEAR_PHOTO_MAX_BYTES + 1 }), 'size');
});

test('photoSrc asks for a rendition width, and is null without a photo', () => {
  assert.equal(photoSrc({ photo_asset_id: null }), null);
  assert.equal(photoSrc({ photo_asset_id: 'a-1' }, 320), '/api/v1/assets/a-1?w=320');
  assert.equal(photoSrc({ photo_asset_id: 'a-1' }), '/api/v1/assets/a-1?w=640');
});

test('photoLink accepts http(s) addresses only, and adds https to a bare host', () => {
  assert.equal(photoLink(' https://cdn.test/a.jpg '), 'https://cdn.test/a.jpg');
  assert.equal(photoLink('http://cdn.test/a.jpg'), 'http://cdn.test/a.jpg');
  assert.equal(photoLink('cdn.test/lens.png'), 'https://cdn.test/lens.png');
  for (const bad of [
    '',
    '   ',
    'ftp://x.test/a.jpg',
    'javascript:alert(1)',
    'https://u:p@x.test/a',
    'two words',
    'data:image/png;base64,AAAA',
  ]) {
    assert.equal(photoLink(bad), null, bad);
  }
});

test('a photo job is finished when done or failed, and the polling is bounded', () => {
  assert.equal(isPhotoJobFinished({ status: 'pending' }), false);
  assert.equal(isPhotoJobFinished({ status: 'running' }), false);
  assert.equal(isPhotoJobFinished({ status: 'done' }), true);
  assert.equal(isPhotoJobFinished({ status: 'failed' }), true);
  assert.ok(PHOTO_JOB_MAX_POLLS > 0 && PHOTO_JOB_MAX_POLLS < 200);
});
