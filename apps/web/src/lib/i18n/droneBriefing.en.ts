// SPDX-License-Identifier: AGPL-3.0-or-later
// E97a/E97b/E97c · «Drone regulations (Aerset)». English block; the shape comes from
// droneBriefing.es.ts. Aerset's own texts (sources, disclaimer, requirement titles) are quoted as
// Aerset publishes them, never translated here.
import type { droneBriefingEs } from './droneBriefing.es.ts';

export const droneBriefingEn: typeof droneBriefingEs = {
  heading: 'Drone regulations · Aerset',
  summary: '{requirements} · {zones} · {notams}',
  requirements: { one: '{n} requirement', other: '{n} requirements' },
  zones: { one: '{n} UAS zone', other: '{n} UAS zones' },
  notams: { one: '{n} NOTAM that day', other: '{n} NOTAMs that day' },
  zonesLabel: 'UAS zones',
  requirementsLabel: 'Requirements',
  deadline: '{authority} · before {date}',
  leadTime: '{authority} · {days} days ahead',
  standing: '{authority}',
  late: 'Too late · the deadline was {date}',
  more: { one: '+ {n} more', other: '+ {n} more' },
  moreZones: '+ {n} more',
  rows: {
    notam: 'NOTAM',
    frequency: 'Frequency',
    weather: 'Weather',
    aerodrome: 'Aerodrome',
    assumption: 'Assumed',
  },
  notamCount: { one: '{n} active that day', other: '{n} active that day' },
  weatherOk: 'No flying warnings',
  aerodromeAt: '{name} · {km} km away',
  aerodromeKm: 'The nearest, {km} km away',
  noAerodrome: 'None within 30 km',
  assumption: '{height} m high · {environment} environment',
  environments: {
    URBAN: 'urban',
    RURAL: 'rural',
    COASTAL: 'coastal',
    INDUSTRIAL: 'industrial',
    PROTECTED_NATURAL: 'protected natural area',
  },
  sectionOff: {
    unavailable: 'Aerset could not check it right now',
    provider_unavailable: 'The source has no data',
    beyond_forecast_horizon: 'No forecast for that day yet',
    zones_unavailable: 'Worked out without the UAS zones: check them in the ENAIRE viewer',
  },
  checkedAt: 'Checked on {date}, {time}',
  stale: 'It may have changed since: an editor can update it.',
  todayDefault: 'The project has no shoot dates: these are today’s regulations.',
  viewer: 'Open the ENAIRE viewer',
  refresh: 'Update (uses 1 of the allowance)',
  refreshing: 'Asking Aerset…',
  refreshFailed: 'Could not update. Try again in a moment.',
  addCoordinates: 'Add coordinates',
  changeKey: 'Change the key in Integrations',
  states: {
    no_coordinates: {
      badge: 'No coordinates',
      body: 'Without coordinates there are no regulations: Aerset works them out for a point. Add them on the location sheet.',
    },
    not_consulted: {
      badge: 'Not checked yet',
      body: 'Nobody has checked the regulations of this place for this date yet. Each check uses the workspace’s Aerset allowance, so an editor does it by opening the sheet.',
    },
    past_date: {
      badge: 'Past date',
      body: 'Aerset answers from yesterday up to a year ahead. A shoot day already past gets no new check.',
    },
    out_of_range: {
      badge: 'Out of range',
      body: 'Aerset answers from yesterday up to a year ahead. Pick a date within that range.',
    },
    key_rejected: {
      badge: 'Key refused',
      body: 'Aerset does not accept the stored key: it may have been revoked or belong to someone who left the studio.',
      viewerNote: 'The workspace owner changes the key.',
    },
    quota_exhausted: {
      badge: 'Monthly allowance used up',
      body: 'The studio has used every briefing of its Aerset plan this month. It comes back on the 1st, or with a bigger Aerset plan.',
    },
    rate_limited: {
      badge: 'Aerset asks to wait',
      body: 'Many checks were made with this key in the last minute. Open the sheet again in a moment.',
    },
    unavailable: {
      badge: 'Aerset is not answering',
      body: 'We could not check the regulations right now. Nothing else on the sheet depends on it; it is asked again when you open it.',
    },
  },
};
