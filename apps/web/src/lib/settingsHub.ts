// SPDX-License-Identifier: AGPL-3.0-or-later
// The one-line summary under each entry of the phone index of Ajustes (M90a): "3 listas",
// "1 sin clave", "38,40 $ de 120 $". Built from data the page already loaded; what was not loaded
// (null) simply has no line. Pure, so every rule is tested without a browser.
import { type FormatLocale, formatMoney } from './format.ts';
import { type Messages, plural } from './i18n/index.ts';
import { SUN_DEFAULTS, type SunLimits } from './settings.ts';
import type { SettingsEntry } from './settingsNav.ts';

export interface HubInput {
  checklists: { before_leaving: string[]; sounds: string[]; permits: string[] };
  sun: SunLimits;
  tidesOn: boolean;
  assistantEnabled: boolean;
  /** Providers without a key that this instance does not manage; null: not known to this role. */
  missingKeys: number | null;
  spend: { committed: number; cap: number | null } | null;
  tokenCount: number | null;
  people: number | null;
  invitations: number | null;
}

export interface HubLine {
  text: string;
  /** `warn` paints the line in the warning colour with its own icon (never colour alone). */
  tone?: 'warn';
}

type Hub = Messages['settings']['hub'];

export function hubLines(
  input: HubInput,
  t: Hub,
  locale: FormatLocale,
): Record<SettingsEntry, HubLine | null> {
  const lists = Object.values(input.checklists).filter((lines) => lines.length > 0).length;
  const sunIsDefault = (Object.keys(SUN_DEFAULTS) as (keyof SunLimits)[]).every(
    (key) => input.sun[key] === SUN_DEFAULTS[key],
  );
  const money = (value: number) => formatMoney(locale, value);
  const spend = input.spend
    ? {
        text:
          input.spend.cap === null
            ? t.spendNoCap.replace('{spent}', money(input.spend.committed))
            : t.spendOf
                .replace('{spent}', money(input.spend.committed))
                .replace('{cap}', money(input.spend.cap)),
      }
    : null;
  const people =
    input.people === null
      ? null
      : {
          text: [
            plural(locale, t.people, input.people),
            input.invitations ? plural(locale, t.invitations, input.invitations) : null,
          ]
            .filter(Boolean)
            .join(', '),
        };
  return {
    checklists: { text: plural(locale, t.lists, lists) },
    sun: { text: sunIsDefault ? t.sunDefault : t.sunCustom },
    tides: { text: input.tidesOn ? t.tidesOn : t.tidesOff },
    assistant: { text: input.assistantEnabled ? t.assistantOn : t.assistantOff },
    keys:
      input.missingKeys === null
        ? null
        : input.missingKeys > 0
          ? { text: plural(locale, t.keysMissing, input.missingKeys), tone: 'warn' }
          : { text: t.keysAllSet },
    spend,
    tokens: input.tokenCount === null ? null : { text: plural(locale, t.tokens, input.tokenCount) },
    notifications: { text: t.notifications },
    team: people,
  };
}
