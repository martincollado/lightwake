// SPDX-License-Identifier: AGPL-3.0-or-later
import { LogOut } from 'lucide-react';
import { authClient } from '../../lib/auth-client.ts';

export default function SignOutButton({ label }: { label: string }) {
  async function signOut() {
    await authClient.signOut();
    window.location.assign('/entrar');
  }
  return (
    <button
      type="button"
      onClick={signOut}
      className="flex items-center gap-3 rounded-md px-3 py-2 text-left text-sm text-fg-muted hover:bg-surface-2 hover:text-fg"
    >
      <LogOut className="size-4" aria-hidden="true" />
      {label}
    </button>
  );
}
