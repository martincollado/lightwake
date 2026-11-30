// SPDX-License-Identifier: AGPL-3.0-or-later
// M5 · The shot's site on its sheet. English block; the shape comes from shotSites.es.ts.
import type { shotSitesEs } from './shotSites.es.ts';

export const shotSitesEn: typeof shotSitesEs = {
  heading: 'Shooting site',
  primary: 'Primary site',
  none: 'No site',
  noneAssigned: 'This shot has no site assigned.',
  alternatives: 'Plan B',
  noAlternatives: 'No plan B.',
  addAlternative: 'Add a plan B',
  pick: 'Choose a site…',
  remove: 'Remove',
  removeLabel: 'Remove {name} from plan B',
  open: 'Open the sheet of {name}',
  noSites: 'The project has no sites yet.',
  newSiteFor: 'New site',
  newSitePrimaryLabel: 'New site as the primary site',
  newSiteAlternativeLabel: 'New site as plan B',
  saved: 'Site saved.',
  failed: 'The site could not be saved.',
  loadFailed: 'The project sites could not be loaded.',
  reload: 'Reload to see the sun and weather of the new site',
  retry: 'Retry',
  loading: 'Loading sites…',
};
