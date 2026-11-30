// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  actionCommand,
  conformCommand,
  indexUrl,
  loginCommand,
  originOf,
  resolveCommand,
  runnerCopy,
  rushesCommand,
  shellQuote,
} from './runner.ts';

const HOST = 'https://lightwake.example.org';

test('the host comes from the origin, with no trailing slash or path', () => {
  assert.equal(originOf('https://lightwake.example.org/p/x?y=1'), HOST);
  assert.equal(originOf('http://localhost:4321'), 'http://localhost:4321');
  assert.equal(indexUrl(`${HOST}/`), `${HOST}/runner/simple/`);
});

test('login names the instance and carries no token', () => {
  assert.equal(
    loginCommand(HOST),
    `uvx --index ${HOST}/runner/simple/ lightwake-local@latest login --server ${HOST}`,
  );
  assert.ok(!/token/i.test(loginCommand(HOST)));
});

test('shellQuote leaves safe paths alone and single-quotes the rest', () => {
  assert.equal(shellQuote('/Volumes/NIKON/DCIM/100NCZ_9'), '/Volumes/NIKON/DCIM/100NCZ_9');
  assert.equal(shellQuote('/Volumes/CARD 1/DCIM'), "'/Volumes/CARD 1/DCIM'");
  assert.equal(shellQuote("/Volumes/Martin's card"), `'/Volumes/Martin'\\''s card'`);
  assert.equal(shellQuote('/a/$(rm -rf ~)/`x`;&|'), "'/a/$(rm -rf ~)/`x`;&|'");
  assert.equal(shellQuote(''), "''");
});

test('rushes without a folder ends in --folder, ready for a drag from the Finder', () => {
  const cmd = rushesCommand(HOST, 'example-short', '');
  assert.equal(
    cmd,
    `uvx --index ${HOST}/runner/simple/ lightwake-local@latest rushes --project example-short --execute --folder `,
  );
  assert.ok(cmd.endsWith('--folder '));
});

test('rushes with a folder with spaces is one quoted argument', () => {
  assert.equal(
    rushesCommand(HOST, 'example-short', '  /Volumes/EOS R6/DCIM/100CANON '),
    `uvx --index ${HOST}/runner/simple/ lightwake-local@latest rushes --project example-short --execute --folder '/Volumes/EOS R6/DCIM/100CANON'`,
  );
});

test('package commands use the package id and the same instance', () => {
  assert.equal(
    conformCommand(HOST, '1b4e'),
    `uvx --index ${HOST}/runner/simple/ lightwake-local@latest conform --package 1b4e --execute`,
  );
  assert.equal(
    resolveCommand(HOST, 'abc'),
    `uvx --index ${HOST}/runner/simple/ lightwake-local@latest resolve --package abc --execute`,
  );
  assert.equal(
    actionCommand(HOST, { kind: 'conform', packageId: '1b4e' }),
    conformCommand(HOST, '1b4e'),
  );
  assert.equal(
    actionCommand(HOST, { kind: 'rushes', slug: 'a' }, '/x'),
    rushesCommand(HOST, 'a', '/x'),
  );
});

test('both languages have the same keys', () => {
  assert.deepEqual(Object.keys(runnerCopy('en')).sort(), Object.keys(runnerCopy('es')).sort());
});
