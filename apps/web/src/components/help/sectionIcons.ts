// SPDX-License-Identifier: AGPL-3.0-or-later
import type { HelpIconName } from './HelpIcon.astro';

/** The glyph of each help section (E101). A section the table does not know falls back to the compass. */
export const SECTION_ICONS: Record<string, HelpIconName> = {
  empezar: 'compass',
  lienzo: 'layout-grid',
  captura: 'smartphone',
  asistente: 'sparkles',
  cuenta: 'user',
  contacto: 'mail',
};

export const sectionIcon = (id: string): HelpIconName => SECTION_ICONS[id] ?? 'compass';
