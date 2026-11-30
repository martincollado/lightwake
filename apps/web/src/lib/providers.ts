// SPDX-License-Identifier: AGPL-3.0-or-later
// Which sign-in methods this instance offers, decided only by environment variables.
// What is configured is registered and painted; nothing else (a provider without credentials
// fails on click, in front of the person, so it is never offered).
import { env } from './config.ts';

export type ProviderId = 'google' | 'github' | 'oidc' | 'magic_link';

export interface ProviderConfig {
  id: ProviderId;
  /** Display name for OIDC (OIDC_NAME); null when the generic label should be used. */
  label: string | null;
}

export function googleCredentials() {
  const clientId = env('GOOGLE_CLIENT_ID');
  const clientSecret = env('GOOGLE_CLIENT_SECRET');
  return clientId && clientSecret ? { clientId, clientSecret } : null;
}

export function githubCredentials() {
  const clientId = env('GITHUB_CLIENT_ID');
  const clientSecret = env('GITHUB_CLIENT_SECRET');
  return clientId && clientSecret ? { clientId, clientSecret } : null;
}

export function oidcCredentials() {
  const issuer = env('OIDC_ISSUER');
  const clientId = env('OIDC_CLIENT_ID');
  const clientSecret = env('OIDC_CLIENT_SECRET');
  if (!issuer || !clientId || !clientSecret) return null;
  return {
    issuer: issuer.replace(/\/+$/, ''),
    clientId,
    clientSecret,
    name: env('OIDC_NAME') ?? null,
  };
}

export function smtpConfig() {
  const url = env('SMTP_URL');
  return url ? { url, from: env('SMTP_FROM') ?? 'lightwake@localhost' } : null;
}

/** Providers to paint on the sign-in screen, in a fixed order. */
export function configuredProviders(): ProviderConfig[] {
  const list: ProviderConfig[] = [];
  if (googleCredentials()) list.push({ id: 'google', label: null });
  if (githubCredentials()) list.push({ id: 'github', label: null });
  const oidc = oidcCredentials();
  if (oidc) list.push({ id: 'oidc', label: oidc.name });
  if (smtpConfig()) list.push({ id: 'magic_link', label: null });
  return list;
}
