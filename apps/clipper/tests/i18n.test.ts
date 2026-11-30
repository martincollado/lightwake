// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from 'vitest';
import { detectLocale, fmt, getMessages, LOCALES, shortcutLabel } from '../src/lib/i18n';
import { en } from '../src/lib/i18n/en';
import { es } from '../src/lib/i18n/es';

function flatten(messages: Record<string, Record<string, string>>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(messages).flatMap(([group, entries]) =>
      Object.entries(entries).map(([key, text]) => [`${group}.${key}`, text]),
    ),
  );
}

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

describe('catalogue', () => {
  const spanish = flatten(es);
  const english = flatten(en);

  it('has the same keys in both languages and no empty text', () => {
    expect(Object.keys(english).sort()).toEqual(Object.keys(spanish).sort());
    for (const [key, text] of [...Object.entries(spanish), ...Object.entries(english)]) {
      expect(text.trim(), key).not.toBe('');
    }
  });

  it('uses the same placeholders in both languages', () => {
    for (const key of Object.keys(spanish)) {
      expect(placeholders(english[key] as string), key).toEqual(
        placeholders(spanish[key] as string),
      );
    }
  });

  it('has text for every error code the popup can show', () => {
    const codes = [
      'not_connected',
      'network',
      'rate_limited',
      'forbidden',
      'target_missing',
      'too_large',
      'unsupported_image',
      'invalid',
      'conflict',
      'gone',
      'server',
      'unreachable',
      'not_lightwake',
      'denied',
      'permission',
      'unknown',
    ];
    for (const code of codes) expect(spanish[`errors.${code}`], code).toBeTruthy();
  });
});

describe('locale helpers', () => {
  it('falls back to Spanish for anything unsupported', () => {
    expect(detectLocale('en-GB')).toBe('en');
    expect(detectLocale('es-ES')).toBe('es');
    expect(detectLocale('fr')).toBe('es');
    expect(detectLocale(undefined)).toBe('es');
    expect(LOCALES).toEqual(['es', 'en']);
    expect(getMessages('en').form.save).toBe('Save');
  });

  it('fills placeholders and leaves unknown ones alone', () => {
    expect(fmt('Saved to {project} ({n})', { project: 'Faro' })).toBe('Saved to Faro ({n})');
    expect(fmt('Wait {seconds} s', { seconds: 12 })).toBe('Wait 12 s');
  });

  it('names the shortcut for the platform and language', () => {
    expect(shortcutLabel('MacIntel', 'es')).toBe('⌘⇧S');
    expect(shortcutLabel('Win32', 'es')).toBe('Ctrl+Mayús+S');
    expect(shortcutLabel('Linux x86_64', 'en')).toBe('Ctrl+Shift+S');
  });
});
