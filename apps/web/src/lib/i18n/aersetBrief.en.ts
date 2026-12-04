// SPDX-License-Identifier: AGPL-3.0-or-later
// aerset#615 · «Think up ideas in Lightwake»: the screen that receives an Aerset shoot's brief.
// English block; the shape comes from aersetBrief.es.ts. Aerset's own texts (regulation, warnings)
// are quoted as Aerset publishes them, never translated here.
import type { aersetBriefEs } from './aersetBrief.es.ts';

export const aersetBriefEn: typeof aersetBriefEs = {
  eyebrow: 'From Aerset',
  title: 'Think up ideas for this shoot',
  intro:
    'Aerset brings the place, the date and what it checked. Nothing is created until you confirm.',
  nameLabel: 'Project name',
  place: 'Place',
  placeToCheck: 'To check',
  placeNone: 'Aerset sent no place',
  date: 'Date',
  dateNone: 'No date',
  night: 'Night flight',
  window: 'Window',
  maxHeight: 'Maximum height',
  drone: 'Drone',
  droneNone: 'No drone given',
  restrictions: 'Restrictions',
  restrictionsNone: 'Aerset flags no restriction for this day.',
  fromAerset: 'According to Aerset, {date}',
  create: 'Create project and start',
  creating: 'Creating…',
  scratch: 'I would rather start from scratch',
  noteSource: 'According to Aerset',
  noteNight: 'Night flight',
  placeNote: 'To check: place and coordinates come from Aerset. Confirm them on site.',
  createFailed: 'The project could not be created. Try again.',
  goneTitle: 'This link no longer works',
  goneBody:
    "Aerset's brief expires after 30 minutes and only opens from its button. Go back to Aerset and press «Think up ideas in Lightwake» again.",
  goneCta: 'Start a new project',
  unavailableTitle: 'Aerset is not answering right now',
  unavailableBody: 'Your brief is kept for a few minutes. Try again in a moment.',
  retry: 'Try again',
};
