// SPDX-License-Identifier: AGPL-3.0-or-later
// The values the gateway's guardrail hid. Where the model's text carries `[EMAIL_REDACTED]` the
// panel draws a small chip with a word («email oculto») and an explanation. Pure: the names are the
// ones `deploy/litellm/guardrails.yaml` produces; anything else is a generic «dato oculto».

export type MaskKind = 'email' | 'phone' | 'dni' | 'iban' | 'card' | 'secret' | 'other';

const KINDS: Record<string, MaskKind> = {
  EMAIL: 'email',
  ES_PHONE: 'phone',
  INTL_PHONE: 'phone',
  DNI: 'dni',
  NIE: 'dni',
  IBAN_EU: 'iban',
  CREDIT_CARD: 'card',
};

/** Key and token patterns the output guardrail masks (`AWS_ACCESS_KEY`, `GITHUB_TOKEN`, `JWT`...). */
const SECRET = /(?:KEY|TOKEN|JWT|SECRET|PASSWORD)$/;

/** `EMAIL` (from `[EMAIL_REDACTED]`) to its kind. Unknown names are `other`. */
export function maskKind(name: string): MaskKind {
  return KINDS[name] ?? (SECRET.test(name) ? 'secret' : 'other');
}

/** The same kinds as the brief organizer reports them (`redacted: ['email', 'phone']`). */
export function parseRedacted(raw: unknown): MaskKind[] {
  if (!Array.isArray(raw)) return [];
  const known: readonly string[] = ['email', 'phone', 'dni', 'iban', 'card', 'secret', 'other'];
  const out: MaskKind[] = [];
  for (const item of raw) {
    if (typeof item === 'string' && known.includes(item) && !out.includes(item as MaskKind)) {
      out.push(item as MaskKind);
    }
  }
  return out;
}
