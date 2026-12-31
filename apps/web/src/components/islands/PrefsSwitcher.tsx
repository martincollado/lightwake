// SPDX-License-Identifier: AGPL-3.0-or-later
// Language and theme selector (E1 and E27). The choice goes to a cookie and PATCH /v1/me through
// /api/prefs, then the page reloads so the server renders the new language.
import { Info, Languages, Monitor, Moon, Sun, SunMoon } from 'lucide-react';
import { type KeyboardEvent, type ReactNode, useRef, useState } from 'react';
import { LOCALE_NAMES, LOCALES, type Locale } from '../../lib/i18n/index.ts';
import { THEMES } from '../../lib/prefs.ts';
import type { ThemePref } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Select } from '../ui/input.tsx';

export interface PrefsLabels {
  language: string;
  theme: string;
  system: string;
  dark: string;
  light: string;
  /** Segmented layout only (E97c): the hints under each row, the short "System" and the note. */
  languageHint?: string;
  themeHint?: string;
  systemShort?: string;
  projectNote?: string;
}

async function save(body: { locale?: string; theme?: string }) {
  await fetch('/api/prefs', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });
}

interface Choice {
  value: string;
  label: string;
  icon?: ReactNode;
}

/**
 * Segmented control (E97c) with radiogroup semantics and a roving tabindex. The arrows move the
 * focus and Space/Enter (or a click) pick: picking saves and reloads the page, so picking on every
 * arrow press would reload under the keyboard.
 */
function Segmented({
  label,
  value,
  choices,
  disabled,
  onPick,
}: {
  label: string;
  value: string;
  choices: Choice[];
  disabled: boolean;
  onPick: (value: string) => void;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const step =
      event.key === 'ArrowRight' || event.key === 'ArrowDown'
        ? 1
        : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
          ? -1
          : 0;
    if (step === 0) return;
    event.preventDefault();
    refs.current[(index + step + choices.length) % choices.length]?.focus();
  }
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="border-control-border bg-bg inline-flex max-w-full flex-wrap gap-0.5 rounded-lg border p-0.5"
    >
      {choices.map((choice, index) => {
        const selected = choice.value === value;
        return (
          // biome-ignore lint/a11y/useSemanticElements: a segmented control with icons is a button with the radio role
          <button
            key={choice.value}
            ref={(el) => {
              refs.current[index] = el;
            }}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            disabled={disabled}
            onClick={() => {
              if (!selected) onPick(choice.value);
            }}
            onKeyDown={(event) => onKeyDown(event, index)}
            className={cn(
              'focus-visible:ring-accent inline-flex h-9 items-center gap-1.5 rounded-md px-2 text-sm font-medium sm:gap-2 sm:px-3.5 whitespace-nowrap outline-none transition-colors focus-visible:ring-2 disabled:opacity-60',
              selected ? 'bg-surface-2 text-fg' : 'text-fg-muted hover:text-fg',
            )}
          >
            {choice.icon}
            {choice.label}
          </button>
        );
      })}
    </div>
  );
}

export default function PrefsSwitcher({
  locale,
  theme,
  labels,
  bare = false,
  segmented = false,
}: {
  locale: Locale;
  theme: ThemePref;
  labels: PrefsLabels;
  /** Sign-in layout (E1): discreet 12 px selects without a box, icon and value only. */
  bare?: boolean;
  /** Account layout (E97c): language and theme as segmented controls, stacked in one card. */
  segmented?: boolean;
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

  if (segmented) {
    const icons: Record<ThemePref, ReactNode> = {
      light: <Sun className="size-4" aria-hidden="true" />,
      dark: <Moon className="size-4" aria-hidden="true" />,
      system: <Monitor className="size-4" aria-hidden="true" />,
    };
    const order: ThemePref[] = ['light', 'dark', 'system'];
    const rows = [
      {
        id: 'language',
        title: labels.language,
        hint: labels.languageHint,
        control: (
          <Segmented
            label={labels.language}
            value={locale}
            disabled={busy}
            choices={LOCALES.map((code) => ({ value: code, label: LOCALE_NAMES[code] }))}
            onPick={(value) => change({ locale: value })}
          />
        ),
      },
      {
        id: 'theme',
        title: labels.theme,
        hint: labels.themeHint,
        control: (
          <Segmented
            label={labels.theme}
            value={theme}
            disabled={busy}
            choices={order.map((value) => ({
              value,
              label:
                value === 'system' ? (labels.systemShort ?? themeLabel.system) : themeLabel[value],
              icon: icons[value],
            }))}
            onPick={(value) => change({ theme: value })}
          />
        ),
      },
    ];
    return (
      <div className="flex flex-col gap-4">
        <div className="border-border bg-surface divide-border divide-y rounded-[var(--radius)] border">
          {rows.map((row) => (
            <div
              key={row.id}
              className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-6 py-5"
            >
              <div className="min-w-0 flex-1 basis-56">
                <p className="text-sm font-medium">{row.title}</p>
                {row.hint ? (
                  <p className="text-fg-muted mt-0.5 text-[0.8125rem]">{row.hint}</p>
                ) : null}
              </div>
              {row.control}
            </div>
          ))}
        </div>
        {labels.projectNote ? (
          <p className="text-fg-muted flex items-center gap-2 text-[0.8125rem]">
            <Info className="size-4 shrink-0" aria-hidden="true" />
            {labels.projectNote}
          </p>
        ) : null}
      </div>
    );
  }

  const selectClass = bare
    ? 'h-[calc(32*var(--k,1px))] w-auto gap-1 border-transparent px-1.5 text-[length:calc(12*var(--k,1px))] text-fg-muted [&_svg]:size-[calc(14*var(--k,1px))]'
    : 'h-8 w-auto text-[0.8125rem]';
  return (
    <div className="flex flex-wrap items-center gap-4 text-sm text-fg-muted">
      <div className="flex items-center gap-2">
        <Languages
          className={bare ? 'size-[calc(14*var(--k,1px))]' : 'size-4'}
          aria-hidden="true"
        />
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
        <SunMoon className={bare ? 'size-[calc(14*var(--k,1px))]' : 'size-4'} aria-hidden="true" />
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
