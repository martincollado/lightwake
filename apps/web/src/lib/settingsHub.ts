// SPDX-License-Identifier: AGPL-3.0-or-later
// The one-line summary under each entry of the phone index of Ajustes and of Cuenta (M90a): "3
// listas", "1 sin clave", "38,40 $ de 120 $". Built from data the page already loaded; what was not
// loaded (null) simply has no line. Pure, so every rule is tested without a browser.
import { type FormatLocale, formatMoney } from './format.ts';
import { LOCALE_NAMES, type Locale, type Messages, plural } from './i18n/index.ts';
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
  people: number | null;
  invitations: number | null;
}

export interface HubLine {
  text: string;
  /** `warn` paints the line in the warning colour with its own icon (never colour alone). */
  tone?: 'warn';
}

type Hub = Messages['settings']['hub'];

/** A phone index shows a line only for the entries of its own area. */
export type HubLines = Partial<Record<SettingsEntry, HubLine | null>>;

export function hubLines(input: HubInput, t: Hub, locale: FormatLocale): HubLines {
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
    team: people,
  };
}

export interface AccountHubInput {
  email: string | null;
  locale: Locale;
  /** The theme preference, as its label ("Sistema", "Oscuro"). */
  themeLabel: string;
  /** Not known (the list did not load): the entry has no line. */
  tokenCount: number | null;
}

export function accountHubLines(input: AccountHubInput, t: Hub, locale: FormatLocale): HubLines {
  return {
    profile: input.email ? { text: input.email } : null,
    preferences: { text: `${LOCALE_NAMES[input.locale]} · ${input.themeLabel}` },
    notifications: { text: t.notifications },
    mcp: input.tokenCount === null ? null : { text: plural(locale, t.tokens, input.tokenCount) },
    support: { text: t.support },
    plan: { text: t.plan },
  };
}
