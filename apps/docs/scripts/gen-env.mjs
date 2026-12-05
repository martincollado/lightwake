// SPDX-License-Identifier: AGPL-3.0-or-later
// Extracts every environment variable the project reads or wires, straight from the code:
//
//   - pydantic Settings of apps/api, apps/mcp and apps/worker
//   - os.environ / os.getenv / ENV_* constants in apps/*, packages/* and ee/
//   - env('X'), process.env.X and import.meta.env.X in apps/web
//   - deploy/compose*.yml (environment maps and ${VAR} references)
//   - deploy/.env.example and docs/configuration.md (what is already documented)
//
// and writes src/data/env.generated.json. Descriptions are NOT here: they are curated in
// src/data/env.descriptions.ts. Secret values never appear: a secret has no default in the output.
//
//   node scripts/gen-env.mjs           regenerate src/data/env.generated.json
//   node scripts/gen-env.mjs --check   fail when the file is stale or a variable has no description
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const docsRoot = resolve(here, '..');
const root = resolve(docsRoot, '../..');
const OUT = join(docsRoot, 'src/data/env.generated.json');
const DESCRIPTIONS = join(docsRoot, 'src/data/env.descriptions.ts');
const CHECK = process.argv.includes('--check');

const read = (p) => readFileSync(join(root, p), 'utf8');
const NAME = '[A-Z][A-Z0-9_]*';

/** @type {Map<string, any>} */
const vars = new Map();
function entry(name) {
  if (!vars.has(name)) {
    vars.set(name, {
      name,
      services: new Set(),
      sources: new Set(),
      codeDefault: undefined,
      composeDefault: undefined,
      fixed: undefined,
      required: false,
      secretType: false,
      compose: false,
      envExample: false,
      documented: false,
      scopes: new Set(),
    });
  }
  return vars.get(name);
}

function walk(dir, accept, out = []) {
  const abs = join(root, dir);
  if (!existsSync(abs)) return out;
  for (const f of readdirSync(abs)) {
    if (['node_modules', '.venv', 'dist', '.astro', '__pycache__', 'tests', 'alembic'].includes(f))
      continue;
    const rel = join(dir, f);
    const st = statSync(join(root, rel));
    if (st.isDirectory()) walk(rel, accept, out);
    else if (accept(rel)) out.push(rel);
  }
  return out;
}

// ---- default literal normalisation ---------------------------------------------------------
function literal(raw) {
  if (raw === undefined) return undefined;
  let v = raw.trim().replace(/,$/, '').trim();
  if (v === 'None') return null;
  if (v === 'True') return 'true';
  if (v === 'False') return 'false';
  const sec = v.match(/^SecretStr\((.*)\)$/);
  if (sec) v = sec[1];
  const q = v.match(/^["'](.*)["']$/s);
  if (q) return q[1];
  if (/^-?[0-9][0-9_.]*$/.test(v)) return v.replace(/_/g, '').replace(/\.0+$/, '');
  if (v === '{}') return '{}';
  return undefined; // an expression we cannot evaluate: leave unknown
}

const constants = {};
{
  const gm = read('packages/shared-domain/src/lightwake_domain/ai/gemini_models.py');
  const m = gm.match(/^DEFAULT_MODEL\s*(?::[^=]+)?=\s*["']([^"']+)["']/m);
  if (m) constants.DEFAULT_GEMINI_MODEL = m[1];
}

// ---- A. pydantic Settings ------------------------------------------------------------------
const SETTINGS = {
  'apps/api/src/lightwake_api/settings.py': 'api',
  'apps/mcp/src/lightwake_mcp/settings.py': 'mcp',
  'apps/worker/src/lightwake_worker/settings.py': 'worker',
};
for (const [file, service] of Object.entries(SETTINGS)) {
  const lines = read(file).split('\n');
  let inClass = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^class Settings\(/.test(line)) {
      inClass = true;
      continue;
    }
    if (inClass && /^(class |def |@)/.test(line)) inClass = false;
    if (!inClass) continue;
    const m = line.match(/^ {4}([a-z][a-z0-9_]*): ([^=]+?)(?: = (.*))?$/);
    if (!m || m[1] === 'model_config') continue;
    const name = m[1].toUpperCase();
    let def = m[3];
    if (def && !/^["'(]/.test(def)) def = def.replace(/\s+#.*$/, '');
    if (def?.startsWith('(') && !def.includes(')')) {
      // multi-line parenthesised default
      let acc = def;
      while (!acc.includes(')') && i + 1 < lines.length) acc += lines[++i].trim();
      def = acc.replace(/^\(/, '').replace(/\)$/, '');
    }
    const field = def?.match(/^Field\(default=([^,)]+)/);
    if (field) def = field[1];
    let value = literal(def);
    if (value === undefined && def && constants[def.trim()]) value = constants[def.trim()];
    const e = entry(name);
    e.services.add(service);
    e.sources.add(file);
    e.scopes.add('instance');
    if (value !== undefined && e.codeDefault === undefined) e.codeDefault = value;
    if (m[2].includes('SecretStr')) e.secretType = true;
  }
}

// ---- B. Python reads (os.environ, getenv, ENV_* constants) ---------------------------------
function pythonService(file) {
  if (file.startsWith('apps/api/')) return ['api'];
  if (file.startsWith('apps/mcp/')) return ['mcp'];
  if (file.startsWith('apps/worker/')) return ['worker'];
  if (file.startsWith('apps/local/')) return ['runner'];
  return ['api', 'mcp', 'worker']; // shared-domain and ee run inside the three Python services
}
function pythonScope(file, name) {
  if (file.startsWith('apps/local/')) return 'runner';
  if (file.startsWith('ee/')) return 'ee';
  if (file.endsWith('/testing.py') || /^(TEST_|CI$)/.test(name)) return 'dev';
  return 'instance';
}
const pyFiles = [
  ...walk('apps', (f) => f.endsWith('.py')),
  ...walk('packages', (f) => f.endsWith('.py')),
  ...walk('ee', (f) => f.endsWith('.py')),
].filter((f) => !Object.keys(SETTINGS).includes(f));
const pyAlembic = ['apps/api/alembic/env.py'];
for (const file of [...pyFiles, ...pyAlembic]) {
  const src = read(file);
  const consts = {};
  for (const m of src.matchAll(
    new RegExp(`^(ENV[A-Z_]*)\\s*(?::[^=]+)?=\\s*["'](${NAME})["']`, 'gm'),
  ))
    consts[m[1]] = m[2];
  const found = [];
  for (const m of src.matchAll(
    new RegExp(
      `(?:os\\.environ\\.get|os\\.getenv|environ\\.get)\\(\\s*(?:["'](${NAME})["']|(ENV[A-Z_]*))(?:\\s*,\\s*([^)\\n]+))?\\)`,
      'g',
    ),
  ))
    found.push([m[1] ?? consts[m[2]], m[3]]);
  for (const m of src.matchAll(new RegExp(`os\\.environ\\[["'](${NAME})["']\\]`, 'g')))
    found.push([m[1], undefined]);
  for (const m of src.matchAll(
    new RegExp(`os\\.environ\\.get\\(\\s*\\n?\\s*["'](${NAME})["']`, 'g'),
  ))
    found.push([m[1], undefined]);
  // ee reads through an `environ` mapping with constants (audit.py): `environ.get(ENV_X, "")`
  for (const [name, def] of found) {
    if (!name) continue;
    const e = entry(name);
    for (const s of file === 'apps/api/alembic/env.py' ? ['migrate'] : pythonService(file))
      e.services.add(s);
    e.sources.add(file);
    e.scopes.add(file === 'apps/api/alembic/env.py' ? 'instance' : pythonScope(file, name));
    const v = literal(def);
    if (v !== undefined && v !== '' && e.codeDefault === undefined) e.codeDefault = v;
  }
  // constants never read through a literal call (kept in case they are passed around)
  for (const [, name] of Object.entries(consts)) {
    if (!vars.has(name)) {
      const e = entry(name);
      for (const s of pythonService(file)) e.services.add(s);
      e.sources.add(file);
      e.scopes.add(pythonScope(file, name));
    }
  }
}
// Version stamped by the image (ARG APP_VERSION -> ENV LIGHTWAKE_VERSION): read by every service.
for (const f of [
  'apps/api/Dockerfile',
  'apps/mcp/Dockerfile',
  'apps/worker/Dockerfile',
  'apps/web/Dockerfile',
]) {
  const src = read(f);
  for (const m of src.matchAll(new RegExp(`^ENV (${NAME})=`, 'gm'))) {
    if (['LIGHTWAKE_VERSION', 'CINE_MODEL_DIR'].includes(m[1])) {
      const e = entry(m[1]);
      e.sources.add(f);
      e.scopes.add('instance');
      e.services.add(f.split('/')[1]);
    }
  }
}

// ---- C. web (Astro/Better Auth) ------------------------------------------------------------
const webFiles = [
  ...walk('apps/web/src', (f) => /\.(ts|tsx|astro)$/.test(f) && !/\.test\./.test(f)),
  'apps/web/astro.config.ts',
];
for (const file of webFiles) {
  const src = read(file);
  const found = [];
  for (const m of src.matchAll(
    new RegExp(`\\benv\\(\\s*['"](${NAME})['"]\\s*\\)([^;\\n]*)`, 'g'),
  )) {
    const d = m[2].match(/\?\?\s*'([^']*)'/);
    found.push([m[1], d ? d[1] : undefined]);
  }
  for (const m of src.matchAll(
    new RegExp(`process\\.env\\.(${NAME})(?:\\s*\\?\\?\\s*'([^']*)')?`, 'g'),
  ))
    found.push([m[1], m[2]]);
  for (const m of src.matchAll(new RegExp(`import\\.meta\\.env\\.(${NAME})`, 'g')))
    found.push([m[1], undefined]);
  for (const [name, def] of found) {
    if (name === 'NODE_ENV' || name === 'DEV' || name === 'PROD' || name === 'MODE') continue;
    const e = entry(name);
    e.services.add('web');
    e.sources.add(file);
    e.scopes.add('instance');
    if (def !== undefined && e.codeDefault === undefined) e.codeDefault = def;
  }
}

// ---- D. compose ----------------------------------------------------------------------------
const composeFiles = readdirSync(join(root, 'deploy'))
  .filter((f) => /^compose.*\.ya?ml$/.test(f))
  .map((f) => `deploy/${f}`);
for (const file of composeFiles) {
  const smoke = file.includes('smoke');
  const lines = read(file).split('\n');
  const anchors = {}; // anchor name -> [keys]
  let top = null;
  let anchorName = null;
  let service = null;
  let inEnv = false;
  const merges = [];
  const envKeys = []; // [service, key, value]
  for (const line of lines) {
    if (/^\s*#/.test(line)) continue;
    let m = line.match(/^(x-[\w-]+): &([\w-]+)/);
    if (m) {
      top = m[1];
      anchorName = m[2];
      anchors[anchorName] = [];
      service = null;
      inEnv = false;
      continue;
    }
    if (/^services:/.test(line)) {
      top = 'services';
      continue;
    }
    if (/^volumes:/.test(line)) {
      top = 'volumes';
      service = null;
      continue;
    }
    if (top?.startsWith('x-')) {
      // keys of an anchored mapping, or the x-vertex style `NAME: value` at indent 2
      m = line.match(/^ {2}([A-Z][A-Z0-9_]*):\s*(.*)$/);
      if (m) anchors[anchorName].push([m[1], m[2]]);
      if (/^\S/.test(line) && !/^x-/.test(line)) top = null;
      continue;
    }
    if (top === 'services') {
      m = line.match(/^ {2}([a-z][\w-]*):\s*$/);
      if (m) {
        service = m[1];
        inEnv = false;
        continue;
      }
      if (/^ {4}environment:\s*(\*[\w-]+)?\s*$/.test(line)) {
        inEnv = true;
        const ref = line.match(/\*([\w-]+)/);
        if (ref) merges.push([service, ref[1]]);
        continue;
      }
      if (/^ {4}\S/.test(line)) inEnv = false;
      if (inEnv) {
        const mm = line.match(/^ {6}<<:\s*\*([\w-]+)/);
        if (mm) {
          merges.push([service, mm[1]]);
          continue;
        }
        const kv = line.match(/^ {6}([A-Z][A-Z0-9_]*):\s*(.*)$/);
        if (kv) envKeys.push([service, kv[1], kv[2]]);
      }
    }
  }
  for (const [svc, anchor] of merges)
    for (const [k, v] of anchors[anchor] ?? []) envKeys.push([svc, k, v]);
  const seen = new Set();
  const note = (name, svc, value) => {
    const e = entry(name);
    e.compose = e.compose || !smoke;
    e.sources.add(file);
    e.scopes.add(smoke ? 'dev' : 'instance');
    if (svc) e.services.add(svc);
    if (value === undefined) return;
    const ref = value.match(new RegExp(`\\$\\{(${NAME})(:\\?[^}]*|:-([^}]*)|)\\}`));
    if (ref && ref[1] === name) {
      if (ref[2].startsWith(':?')) e.required = true;
      if (ref[3] !== undefined && ref[3] !== '' && !smoke && e.composeDefault === undefined)
        e.composeDefault = ref[3];
    } else if (!ref && value !== '' && !smoke) {
      // hard-coded by compose: the operator cannot change it from .env
      const lit = literal(value) ?? value.replace(/^["']|["']$/g, '');
      if (e.fixed === undefined) e.fixed = lit;
    }
  };
  for (const [svc, k, v] of envKeys) {
    const key = `${svc}|${k}`;
    if (seen.has(key)) continue;
    seen.add(key);
    note(k, svc, v);
    // a variable that only feeds another one's value (a password inside a URL) is used there too
    for (const r of v.matchAll(new RegExp(`\\$\\{(${NAME})`, 'g'))) {
      const re = entry(r[1]);
      re.services.add(svc);
      re.compose = re.compose || !smoke;
    }
  }
  // ${VAR} references anywhere (image tags, volumes, ports, anchors...)
  // comments are prose (they quote `${VAR:?}` as an example), not references
  const uncommented = read(file)
    .split('\n')
    .map((l) => l.replace(/(^|\s)#.*$/, ''))
    .join('\n');
  for (const m of uncommented.matchAll(
    new RegExp(`\\$\\{(${NAME})(:\\?[^}]*|:-([^}]*)|)\\}`, 'g'),
  )) {
    const e = entry(m[1]);
    e.compose = e.compose || !smoke;
    e.sources.add(file);
    e.scopes.add(smoke ? 'dev' : 'instance');
    if (m[2].startsWith(':?')) e.required = true;
    if (m[3] !== undefined && m[3] !== '' && !smoke && e.composeDefault === undefined)
      e.composeDefault = m[3];
    if (e.services.size === 0) e.services.add('compose');
  }
}

// ---- E. deploy/.env.example and docs/configuration.md --------------------------------------
for (const m of read('deploy/.env.example').matchAll(new RegExp(`^#?\\s*(${NAME})=(.*)$`, 'gm'))) {
  const e = entry(m[1]);
  e.envExample = true;
  e.sources.add('deploy/.env.example');
  e.scopes.add('instance');
  if (e.services.size === 0) e.services.add('compose');
}
for (const m of read('.env.example').matchAll(new RegExp(`^#?\\s*(${NAME})=`, 'gm'))) {
  const e = entry(m[1]);
  e.sources.add('.env.example');
  e.scopes.add('dev');
}
for (const line of read('docs/configuration.md').split('\n')) {
  if (!line.startsWith('|')) continue;
  const first = line.split('|')[1] ?? '';
  for (const m of first.matchAll(new RegExp(`\`(${NAME})\``, 'g'))) {
    const e = entry(m[1]);
    e.documented = true;
    e.sources.add('docs/configuration.md');
  }
}

// ---- classification ------------------------------------------------------------------------
const NOT_SECRET = new Set(['MCP_ACCESS_TOKEN_TTL']);
const SECRET_NAME =
  /(SECRET|PASSWORD|_KEY$|TOKEN|CODE_SHA256|CREDENTIALS|DATABASE_URL|LICENSE$|^SMTP_URL$)/;
const CODE_SOURCES = (e) => [...e.sources].filter((s) => s !== 'docs/configuration.md');
const result = [];
for (const e of [...vars.values()].sort((a, b) => a.name.localeCompare(b.name))) {
  const code = CODE_SOURCES(e);
  let scope = 'instance';
  if (code.length === 0) scope = 'documented-only';
  else if (/^LIGHTWAKE_(LICENSE|AUDIT|SCIM)/.test(e.name)) scope = 'ee';
  else if (e.scopes.size === 1 && e.scopes.has('dev')) scope = 'dev';
  else if (e.scopes.size === 1 && e.scopes.has('runner')) scope = 'runner';
  else if (e.scopes.size === 1 && e.scopes.has('ee')) scope = 'ee';
  else if (e.scopes.has('instance')) scope = 'instance';
  const secret = !NOT_SECRET.has(e.name) && (e.secretType || SECRET_NAME.test(e.name));
  const defaultValue = secret ? null : (e.composeDefault ?? e.fixed ?? e.codeDefault ?? null);
  const services = [...e.services].sort();
  if (services.length === 0) services.push('compose');
  result.push({
    name: e.name,
    scope,
    services,
    default: defaultValue === undefined ? null : defaultValue,
    fixedByCompose: e.fixed !== undefined && !secret,
    required: e.required,
    secret,
    compose: e.compose,
    envExample: e.envExample,
    documentedInConfigurationMd: e.documented,
    sources: [...e.sources].sort(),
  });
}

const json = `${JSON.stringify(result, null, 2)}\n`;

// ---- output / check ------------------------------------------------------------------------
const descSrc = existsSync(DESCRIPTIONS) ? readFileSync(DESCRIPTIONS, 'utf8') : '';
const described = new Set(
  [...descSrc.matchAll(new RegExp(`^\\s{2}(${NAME}):\\s*\\{`, 'gm'))].map((m) => m[1]),
);
const undescribed = result.filter((v) => !described.has(v.name)).map((v) => v.name);
const stale = [...described].filter((n) => !vars.has(n));
const undocumented = result
  .filter((v) => v.scope === 'instance' && !v.documentedInConfigurationMd)
  .map((v) => v.name);
const docOnly = result.filter((v) => v.scope === 'documented-only').map((v) => v.name);

if (CHECK) {
  let bad = false;
  const current = existsSync(OUT) ? readFileSync(OUT, 'utf8') : '';
  if (current !== json) {
    console.error('env.generated.json is out of date: run `pnpm gen:env` and commit the result.');
    bad = true;
  }
  if (undescribed.length) {
    console.error(
      `Variables without a description in env.descriptions.ts: ${undescribed.join(', ')}`,
    );
    bad = true;
  }
  if (stale.length) {
    console.error(`Descriptions for variables the code no longer uses: ${stale.join(', ')}`);
    bad = true;
  }
  if (docOnly.length) console.warn(`Documented but not found in the code: ${docOnly.join(', ')}`);
  process.exit(bad ? 1 : 0);
}

writeFileSync(OUT, json);
console.log(`${result.length} variables written to ${relative(root, OUT)}`);
if (undescribed.length)
  console.log(`Without description (${undescribed.length}): ${undescribed.join(', ')}`);
if (undocumented.length)
  console.log(
    `In the code but not in docs/configuration.md (${undocumented.length}): ${undocumented.join(', ')}`,
  );
if (docOnly.length) console.log(`Documented but not found in the code: ${docOnly.join(', ')}`);
