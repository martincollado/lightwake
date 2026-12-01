// SPDX-License-Identifier: AGPL-3.0-or-later
// Server-side configuration read at runtime (never inlined at build time).

type MaybeEnv = Record<string, string | undefined>;

export function env(name: string): string | undefined {
  const fromProcess = typeof process !== 'undefined' ? process.env[name] : undefined;
  if (fromProcess !== undefined && fromProcess !== '') return fromProcess;
  const meta = (import.meta as unknown as { env?: MaybeEnv }).env;
  const fromMeta = meta?.[name];
  return fromMeta === '' ? undefined : fromMeta;
}

export const apiUrl = (): string => (env('API_URL') ?? 'http://127.0.0.1:8100').replace(/\/+$/, '');

/** `DEV_AUTH_BYPASS=true` treats every request as signed in. Local development only. */
export const devBypass = (): boolean => env('DEV_AUTH_BYPASS') === 'true';

export const authBaseUrl = (): string =>
  env('BETTER_AUTH_URL') ?? env('PUBLIC_SITE_URL') ?? 'http://localhost:4321';

/** Public URL of the MCP server, shown in the "connect Claude Code" snippet. */
export const mcpUrl = (): string =>
  (env('PUBLIC_MCP_URL') ?? 'http://localhost:8101/mcp').replace(/\/+$/, '');

export const instanceName = (): string | null => env('INSTANCE_NAME') ?? null;

/** Where people write to the operator (e.g. to ask for their account to be deleted); none by default. */
export const contactEmail = (): string | null => env('CONTACT_EMAIL') ?? null;
