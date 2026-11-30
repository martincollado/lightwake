// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · The tide on the site sheet. English block; the shape comes from siteTides.es.ts.
import type { siteTidesEs } from './siteTides.es.ts';

export const siteTidesEn: typeof siteTidesEs = {
  heading: 'Tide',
  high: 'High water',
  low: 'Low water',
  height: '{height} m',
  stationNearest: 'Port of {name}, {km} km from the site',
  stationNearestUnknown: 'Port of {name}, the nearest to the site',
  stationAssigned: 'Port of {name}, assigned to this site',
  stationAssignedAway: 'Port of {name}, assigned to this site ({km} km away)',
  prediction:
    'Prediction from the IHM tide table, not a measurement. Heights are above the port table datum: check it before relying on it.',
  curveNote:
    'Approximate curve: it joins the table marks with a cosine, between the first and the last mark of the day. It is not a measurement.',
  curveLabel: 'Approximate tide curve of the day, with {n} marks',
  loading: 'Looking up the tide table…',
  checkTag: 'Check it',
  check: {
    no_coordinates:
      'With no coordinates and no assigned port there is no tide. Check the tide table.',
    no_port_nearby: 'There is no port of the IHM table near this site. Check the tide table.',
    unknown_station: 'The port assigned to this site is not in the IHM list. Check the tide table.',
    unconfigured:
      'No tide source is connected, or nothing is stored for this day yet. Check the tide table.',
    unavailable: 'The tide source is not answering right now. Check the tide table.',
    no_data: 'The source has no tide table for this day. Check the tide table.',
    failed: 'The tide could not be looked up. Check the tide table.',
  },
};
