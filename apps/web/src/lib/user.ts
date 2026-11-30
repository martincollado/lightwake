// SPDX-License-Identifier: AGPL-3.0-or-later
// The signed-in user as the interface needs it (account menu). Pure logic, tested.

export interface SessionUser {
  name: string;
  email: string;
  image: string | null;
}

/** Reduces the Better Auth user to what the UI shows; `null` when there is no email. */
export function toSessionUser(
  user: { name?: string | null; email?: string | null; image?: string | null } | null | undefined,
): SessionUser | null {
  const email = user?.email?.trim();
  if (!user || !email) return null;
  return {
    name: user.name?.trim() || email.split('@')[0] || email,
    email,
    image: user.image?.trim() || null,
  };
}

/** Fallback avatar letters: up to two words of the name, else the email's first letter. */
export function initials(user: Pick<SessionUser, 'name' | 'email'>): string {
  const words = user.name.split(/\s+/).filter(Boolean);
  const picked = words.length > 1 ? [words[0], words[words.length - 1]] : words.slice(0, 1);
  const letters = picked.map((w) => Array.from(w ?? '')[0] ?? '').join('');
  return (letters || Array.from(user.email)[0] || '?').toLocaleUpperCase('es');
}
