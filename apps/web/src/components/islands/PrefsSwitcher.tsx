// SPDX-License-Identifier: AGPL-3.0-or-later
// Language and theme selector (E1 and E27). The choice goes to a cookie and PATCH /v1/me through
// /api/prefs, then the page reloads so the server renders the new language.
import { Languages, SunMoon } from 'lucide-react';
import { useState } from 'react';
import { LOCALE_NAMES, LOCALES, type Locale } from '../../lib/i18n/index.ts';
import { THEMES } from '../../lib/prefs.ts';
import type { ThemePref } from '../../lib/types.ts';
import { Select } from '../ui/input.tsx';

export interface PrefsLabels {
  language: string;
  theme: string;
  system: string;
  dark: string;
  light: string;
}

async function save(body: { locale?: string; theme?: string }) {
  await fetch('/api/prefs', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });
}

export default function PrefsSwitcher({
  locale,
  theme,
  labels,
  stacked = false,
  only,
  bare = false,
}: {
  locale: Locale;
  theme: ThemePref;
  labels: PrefsLabels;
  /** Settings layout: each control on its own row with a visible label, 44 px tall. */
  stacked?: boolean;
  /** Stacked layout with just one control (the account page gives each its own card). */
  only?: 'language' | 'theme';
  /** Sign-in layout (E1): discreet 12 px selects without a box, icon and value only. */
  bare?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const themeLabel: Record<ThemePref, string> = {
    system: labels.system,
    dark: labels.dark,
    light: labels.light,
  };

  async function change(body: { locale?: string; theme?: string }) {
    setBusy(true);
    await save(body);
    window.location.reload();
  }

  if (stacked) {
    return (
      <div className="flex max-w-md flex-col gap-4">
        {only !== 'theme' && (
          <div>
            <label htmlFor="prefs-language" className="label-mono flex items-center gap-2 pb-1.5">
              <Languages className="size-4" aria-hidden="true" />
              {labels.language}
            </label>
            <Select
              id="prefs-language"
              className="h-11 w-full"
              value={locale}
              disabled={busy}
              onChange={(event) => change({ locale: event.target.value })}
            >
              {LOCALES.map((code) => (
                <option key={code} value={code}>
                  {LOCALE_NAMES[code]}
                </option>
              ))}
            </Select>
          </div>
        )}
        {only !== 'language' && (
          <div>
            <label htmlFor="prefs-theme" className="label-mono flex items-center gap-2 pb-1.5">
              <SunMoon className="size-4" aria-hidden="true" />
              {labels.theme}
            </label>
            <Select
              id="prefs-theme"
              className="h-11 w-full"
              value={theme}
              disabled={busy}
              onChange={(event) => change({ theme: event.target.value })}
            >
              {THEMES.map((value) => (
                <option key={value} value={value}>
                  {themeLabel[value]}
                </option>
              ))}
            </Select>
          </div>
        )}
      </div>
    );
  }

  const selectClass = bare
    ? 'h-8 w-auto gap-1 border-transparent px-1.5 text-[12px] text-fg-muted [&_svg]:size-3.5'
    : 'h-8 w-auto text-[0.8125rem]';
  return (
    <div className="flex flex-wrap items-center gap-4 text-sm text-fg-muted">
      <div className="flex items-center gap-2">
        <Languages className={bare ? 'size-3.5' : 'size-4'} aria-hidden="true" />
        <Select
          className={selectClass}
          aria-label={labels.language}
          value={locale}
          disabled={busy}
          onChange={(event) => change({ locale: event.target.value })}
        >
          {LOCALES.map((code) => (
            <option key={code} value={code}>
              {LOCALE_NAMES[code]}
            </option>
          ))}
        </Select>
      </div>
      <div className="flex items-center gap-2">
        <SunMoon className={bare ? 'size-3.5' : 'size-4'} aria-hidden="true" />
        <Select
          className={selectClass}
          aria-label={labels.theme}
          value={theme}
          disabled={busy}
          onChange={(event) => change({ theme: event.target.value })}
        >
          {THEMES.map((value) => (
            <option key={value} value={value}>
              {themeLabel[value]}
            </option>
          ))}
        </Select>
      </div>
    </div>
  );
}
