// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Open exports (JSON Canvas, OpenTimelineIO): the download links and their copy. Only
// imports types, so node:test can run it.
import { openExportsEn } from './i18n/openExports.en.ts';
import { openExportsEs } from './i18n/openExports.es.ts';

export type OpenExportsCopy = typeof openExportsEs;
export const OPEN_EXPORTS: Record<'es' | 'en', OpenExportsCopy> = {
  es: openExportsEs,
  en: openExportsEn,
};

export const openExportsCopy = (locale: 'es' | 'en'): OpenExportsCopy => OPEN_EXPORTS[locale];

export type OpenExportKind = 'json-canvas' | 'otio';

/** Same-origin proxy URL of the download; the API names the file `<slug>.canvas` / `<slug>.otio`. */
export const openExportUrl = (slug: string, kind: OpenExportKind): string =>
  `/api/v1/projects/${encodeURIComponent(slug)}/exports/${kind}`;
