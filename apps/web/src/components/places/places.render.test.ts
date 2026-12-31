// SPDX-License-Identifier: AGPL-3.0-or-later
// The markup of the picker and of the list: roles, names and the copy of both languages.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { CATALOGUE } from '../../lib/i18n/index.ts';
import type { PickerList } from '../../lib/places.ts';
import type { Place } from '../../lib/types.ts';
import { PickerPanel } from './PlaceCombobox.tsx';
import PlaceList from './PlaceList.tsx';
import { SettingToggle } from './SettingToggle.tsx';

const es = CATALOGUE.es;
const nothing = () => {};

const panel = (list: PickerList, query: string, active = -1) =>
  renderToStaticMarkup(
    createElement(PickerPanel, {
      id: 'list',
      list,
      active,
      query,
      role: 'primary',
      setting: 'interior',
      busy: false,
      placesFailed: false,
      onSetting: nothing,
      onPick: nothing,
      onAdd: nothing,
      onRetry: nothing,
      copy: { shotSites: es.shotSites, settings: es.sitesEdit.fields },
    }),
  );

test('the list groups options; an unknown setting says nothing', () => {
  const html = panel(
    {
      options: [
        { group: 'mine', id: '1', name: 'Sótano', setting: 'interior' },
        { group: 'project', id: '2', name: 'Faro', setting: null },
      ],
      exact: -1,
      taken: false,
      canAdd: false,
    },
    '',
    0,
  );
  assert.match(html, /role="listbox"/);
  assert.equal((html.match(/role="option"/g) ?? []).length, 2);
  assert.equal((html.match(/aria-selected="true"/g) ?? []).length, 1);
  assert.match(html, /Mis sitios[\s\S]*En este proyecto/);
  assert.equal((html.match(/>Interior</g) ?? []).length, 1);
  assert.match(html, new RegExp(es.shotSites.typeToAdd));
});

test('a new name offers to add it, outside the listbox, with Interior preselected', () => {
  const html = panel({ options: [], exact: -1, taken: false, canAdd: true }, 'Patio');
  assert.match(html, /Añadir «Patio»/);
  assert.match(html, /role="listbox"[^>]*><\/div>/);
  assert.match(html, /type="radio"[^>]*checked=""[\s\S]*Interior/);
  assert.match(html, /Añadir a este plano/);
  assert.match(html, /solo para ti/);
});

test('the setting control has no choice made while nobody has said', () => {
  const html = renderToStaticMarkup(
    createElement(SettingToggle, { value: null, onChange: nothing, copy: es.sitesEdit.fields }),
  );
  assert.equal((html.match(/type="radio"/g) ?? []).length, 2);
  assert.doesNotMatch(html, /checked/);
});

test('a row of «My sites» says its type, address and use', () => {
  const stored: Place = {
    id: 'p',
    name: 'Sótano',
    setting: 'interior',
    map_query: null,
    lat: null,
    lon: null,
    timezone: null,
    access: null,
    tide_station: null,
    notes: null,
    project_count: 2,
    updated_at: '2026-01-01T00:00:00Z',
  };
  const html = renderToStaticMarkup(
    createElement(PlaceList, {
      places: [stored],
      copy: { places: es.places, settings: es.sitesEdit.fields },
      locale: 'es',
      onEdit: nothing,
      onDelete: nothing,
    }),
  );
  assert.match(html, /Sótano/);
  assert.match(html, /Sin dirección/);
  assert.match(html, /En 2 proyectos/);
  assert.match(html, /aria-label="Acciones de Sótano"/);
});

test('a viewer gets the list without actions', () => {
  const stored: Place = {
    id: '1',
    name: 'Sótano',
    setting: 'interior',
    map_query: null,
    lat: null,
    lon: null,
    timezone: 'Europe/Madrid',
    access: null,
    tide_station: null,
    notes: null,
    project_count: 0,
    updated_at: '2026-01-01T00:00:00Z',
  };
  const html = renderToStaticMarkup(
    createElement(PlaceList, {
      places: [stored],
      copy: { places: es.places, settings: es.sitesEdit.fields },
      locale: 'es',
      canEdit: false,
      onEdit: nothing,
      onDelete: nothing,
    }),
  );
  assert.match(html, /Sótano/);
  assert.doesNotMatch(html, /Acciones de/);
});

test('the privacy line shows only in a shared project, on a place with details', () => {
  const list: PickerList = {
    options: [{ group: 'mine', id: '1', name: 'Sótano', setting: null, details: true }],
    exact: -1,
    taken: false,
    canAdd: false,
  };
  const render = (shared: boolean) =>
    renderToStaticMarkup(
      createElement(PickerPanel, {
        id: 'list',
        list,
        active: -1,
        query: '',
        role: 'primary',
        setting: 'interior',
        busy: false,
        placesFailed: false,
        shared,
        onSetting: nothing,
        onPick: nothing,
        onAdd: nothing,
        onRetry: nothing,
        copy: { shotSites: es.shotSites, settings: es.sitesEdit.fields },
      }),
    );
  assert.ok(render(true).includes(es.shotSites.sharesDetails));
  assert.ok(!render(false).includes(es.shotSites.sharesDetails));
});
