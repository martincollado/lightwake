// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from 'vitest';
import { instanceHost, normalizeInstance, originPattern } from '../src/lib/instance';

describe('normalizeInstance', () => {
  it('adds https and keeps only the origin', () => {
    expect(normalizeInstance('lightwake.app')).toBe('https://lightwake.app');
    expect(normalizeInstance('  https://Lightwake.APP/ ')).toBe('https://lightwake.app');
    expect(normalizeInstance('https://studio.example.org:8443')).toBe(
      'https://studio.example.org:8443',
    );
  });

  it('allows plain http only on loopback', () => {
    expect(normalizeInstance('http://localhost:8080')).toBe('http://localhost:8080');
    expect(normalizeInstance('http://127.0.0.1:3000')).toBe('http://127.0.0.1:3000');
    expect(normalizeInstance('localhost:3000')).toBe('https://localhost:3000');
    expect(normalizeInstance('http://lightwake.app')).toBeNull();
    expect(normalizeInstance('http://192.168.1.4')).toBeNull();
  });

  it('refuses what would show one address and talk to another', () => {
    for (const bad of [
      '',
      '   ',
      'https://user:pw@lightwake.app',
      'https://lightwake.app/path',
      'https://lightwake.app?x=1',
      'https://lightwake.app/#frag',
      'javascript:alert(1)',
      'ftp://lightwake.app',
      'not a url',
    ]) {
      expect(normalizeInstance(bad), bad).toBeNull();
    }
  });

  it('formats for display and for permission requests', () => {
    expect(instanceHost('https://lightwake.app')).toBe('lightwake.app');
    expect(originPattern('https://lightwake.app')).toBe('https://lightwake.app/*');
    expect(originPattern('https://abc.chromiumapp.org/cb')).toBe('https://abc.chromiumapp.org/*');
    // no port: Firefox only grants patterns the manifest declares, and those have none
    expect(originPattern('http://localhost:8790')).toBe('http://localhost/*');
    expect(originPattern('https://studio.example.org:8443')).toBe('https://studio.example.org/*');
  });
});
