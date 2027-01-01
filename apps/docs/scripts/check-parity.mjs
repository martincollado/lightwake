// SPDX-License-Identifier: AGPL-3.0-or-later
// Fails if the es/ and en/ content trees do not have the same pages.
import { readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(fileURLToPath(new URL('..', import.meta.url)), 'src/content/docs');

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [relative(dir === root ? root : root, path)];
  });
}

const list = (locale) =>
  new Set(walk(join(root, locale)).map((p) => relative(join(root, locale), join(root, p))));

const es = list('es');
const en = list('en');
const missingEn = [...es].filter((p) => !en.has(p));
const missingEs = [...en].filter((p) => !es.has(p));
for (const p of missingEn) console.error(`falta en/${p}`);
for (const p of missingEs) console.error(`falta es/${p}`);
if (missingEn.length || missingEs.length) process.exit(1);
console.log(`paridad es/en OK (${es.size} páginas)`);
