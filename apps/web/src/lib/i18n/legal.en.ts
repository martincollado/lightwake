// SPDX-License-Identifier: AGPL-3.0-or-later
// Public legal pages (/legal/<doc>). The texts are NOT here: whoever deploys supplies them
// (LEGAL_DIR, docs/configuration.md). Only the page frame.
import type { legalEs } from './legal.es.ts';

export const legalEn: typeof legalEs = {
  navLabel: 'Legal documents',
  back: 'Back to Lightwake',
  fallbackNotice: 'This document is not available in English: the Spanish version is shown.',
};
