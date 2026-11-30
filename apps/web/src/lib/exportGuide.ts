// SPDX-License-Identifier: AGPL-3.0-or-later
// E16 · Guide screen: copy by locale and the pure view logic of «Qué lleva». Only imports types,
// so node:test can run it.
import { exportGuideEn } from './i18n/exportGuide.en.ts';
import { exportGuideEs } from './i18n/exportGuide.es.ts';
import { fmt, type Locale, plural } from './i18n/index.ts';

export type ExportGuideText = typeof exportGuideEs;
const COPY: Record<Locale, ExportGuideText> = { es: exportGuideEs, en: exportGuideEn };
export const exportGuideCopy = (locale: Locale): ExportGuideText => COPY[locale];

export interface GuideTheme {
  id: string;
  label: { es: string; en: string };
  scheme: 'light' | 'dark';
  colors: { night: string; paper: string; ink: string; accent: string };
}

export interface GuideThemes {
  default: string;
  themes: GuideTheme[];
}

/** What the guide carries, as counted by the API from the same data the template renders. */
export interface GuideContents {
  shots: number;
  framed: number;
  unframed: number;
  sun_dates: number;
  weather: number;
  tides: number;
  voice: number;
  moments: number;
  sounds: number;
  permits: number;
  before: number;
  credits: number;
  brief: boolean;
  is_photo: boolean;
}

export interface ContainsLine {
  key: string;
  included: boolean;
  text: string;
}

export function themeName(copy: ExportGuideText, theme: GuideTheme, locale: Locale): string {
  return copy.themeNames[theme.id] ?? theme.label[locale];
}

/** The «Qué lleva» lines: only what the file really holds is ticked. */
export function containsLines(
  copy: ExportGuideText,
  contents: GuideContents,
  locale: Locale,
): ContainsLine[] {
  const c = copy.contains;
  const shotsDetail = [
    contents.framed > 0 ? fmt(c.framedDetail, { framed: contents.framed }) : null,
    contents.unframed > 0 ? fmt(c.unframedDetail, { unframed: contents.unframed }) : null,
  ].filter(Boolean);
  const shots = [plural(locale, c.shots, contents.shots), ...shotsDetail].join(' · ');
  const lines: ContainsLine[] = [
    { key: 'shots', included: contents.shots > 0, text: shots },
    {
      key: 'sun',
      included: contents.sun_dates > 0,
      text: contents.sun_dates > 0 ? c.sun : c.sunMissing,
    },
  ];
  if (contents.weather + contents.tides > 0)
    lines.push({ key: 'weather', included: true, text: c.weather });
  if (!contents.is_photo && (contents.voice > 0 || contents.moments > 0))
    lines.push({ key: 'voice', included: true, text: c.voice });
  lines.push({
    key: 'checklists',
    included: true,
    text: fmt(c.checklists, {
      sounds: contents.sounds,
      permits: contents.permits,
      before: contents.before,
    }),
  });
  lines.push({
    key: 'credits',
    included: contents.credits > 0,
    text: contents.credits > 0 ? fmt(c.credits, { n: contents.credits }) : c.creditsNone,
  });
  return lines;
}

/** Scale that fits a 390 px wide screen into `width` px (never enlarged). */
export const phoneScale = (width: number, screen = 390): number =>
  width > 0 ? Math.min(1, width / screen) : 1;
