// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from 'vitest';
import { initials } from '../src/lib/initials';

describe('initials', () => {
  it('takes the first and the last word', () => {
    expect(initials('Martina Quiroga', 'es')).toBe('MQ');
    expect(initials('  ana  maría   lópez ', 'es')).toBe('AL');
  });
  it('gives one letter for one name and nothing for nothing', () => {
    expect(initials('Lucía', 'es')).toBe('L');
    expect(initials('   ', 'es')).toBe('');
  });
  it('skips punctuation and words without letters', () => {
    expect(initials('Pruebas (agentes)', 'es')).toBe('PA');
    expect(initials('«Ana» — Ruiz', 'es')).toBe('AR');
    expect(initials('(', 'es')).toBe('');
  });
  it('does not split a letter made of two code units', () => {
    expect(initials('𝒜da Ruiz', 'en')).toBe('𝒜R');
  });
});
