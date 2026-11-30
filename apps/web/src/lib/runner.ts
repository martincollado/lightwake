// SPDX-License-Identifier: AGPL-3.0-or-later
// The commands the web app shows for the Mac runner (`lightwake-local`, docs/runner.md). The runner
// is not installed from PyPI: this same instance serves it as a wheel index at /runner/simple/, so
// `uvx` (https://docs.astral.sh/uv/) fetches it, and downloads its own Python if the Mac has none.
import { runnerEn } from './i18n/runner.en.ts';
import { runnerEs } from './i18n/runner.es.ts';

export const UV_INSTALL_SCRIPT = 'curl -LsSf https://astral.sh/uv/install.sh | sh';
export const UV_INSTALL_BREW = 'brew install uv';
export const FFMPEG_INSTALL_BREW = 'brew install ffmpeg';
export const UV_DOCS_URL = 'https://docs.astral.sh/uv/getting-started/installation/';
/** Where the runner token is created (Ajustes, section "Tokens del MCP"). */
export const TOKENS_PATH = '/ajustes#tokens';

/** What is shown until the page knows its own origin (the island runs in the browser). */
export const ORIGIN_PLACEHOLDER = 'https://<host>';

/** `https://host[:port]` without a trailing slash, from `window.location.origin` or a URL. */
export function originOf(value: string): string {
  try {
    return new URL(value).origin;
  } catch {
    return value.replace(/\/+$/, '');
  }
}

export const indexUrl = (origin: string): string => `${originOf(origin)}/runner/simple/`;

/**
 * One argument for a POSIX shell: untouched when it is made of safe characters, otherwise inside
 * single quotes, with each `'` written as `'\''`. A path with spaces ("/Volumes/CARD 1/DCIM")
 * therefore pastes into the Terminal as one argument.
 */
export function shellQuote(value: string): string {
  if (value === '') return "''";
  if (/^[A-Za-z0-9_@%+=:,./-]+$/.test(value)) return value;
  return `'${value.replace(/'/g, `'\\''`)}'`;
}

/**
 * `uvx --index <instance>/runner/simple/ lightwake-local@latest <args>`. `@latest` makes uvx check
 * the instance every time, so a Mac never keeps running an older runner than the platform serves.
 */
export function runnerCommand(origin: string, args: string): string {
  return `uvx --index ${indexUrl(origin)} lightwake-local@latest ${args}`.trimEnd();
}

/** Connect this Mac: asks for the token without echo and saves it (never a command-line flag). */
export const loginCommand = (origin: string): string =>
  runnerCommand(origin, `login --server ${originOf(origin)}`);

/**
 * Stills of the takes in a folder. `--folder` goes last on purpose: with no folder yet the command
 * ends in `--folder ` and the person drags the folder from the Finder onto the Terminal.
 */
export function rushesCommand(origin: string, slug: string, folder: string): string {
  const base = runnerCommand(origin, `rushes --project ${shellQuote(slug)} --execute --folder`);
  return folder.trim() ? `${base} ${shellQuote(folder.trim())}` : `${base} `;
}

/** The conform package builds the montage timeline in Resolve. Package ids are UUIDs. */
export const conformCommand = (origin: string, packageId: string): string =>
  runnerCommand(origin, `conform --package ${shellQuote(packageId)} --execute`);

/** The animatic package (E17). */
export const resolveCommand = (origin: string, packageId: string): string =>
  runnerCommand(origin, `resolve --package ${shellQuote(packageId)} --execute`);

export type RunnerAction =
  | { kind: 'rushes'; slug: string }
  | { kind: 'conform'; packageId: string }
  | { kind: 'resolve'; packageId: string };

export function actionCommand(origin: string, action: RunnerAction, folder = ''): string {
  switch (action.kind) {
    case 'rushes':
      return rushesCommand(origin, action.slug, folder);
    case 'conform':
      return conformCommand(origin, action.packageId);
    case 'resolve':
      return resolveCommand(origin, action.packageId);
  }
}

export type RunnerCopy = typeof runnerEs;
export const RUNNER_COPY: Record<'es' | 'en', RunnerCopy> = { es: runnerEs, en: runnerEn };
export const runnerCopy = (locale: 'es' | 'en'): RunnerCopy => RUNNER_COPY[locale];
