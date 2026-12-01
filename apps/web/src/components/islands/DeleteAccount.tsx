// SPDX-License-Identifier: AGPL-3.0-or-later
// Cuenta · Profile: delete your own account. The dialog first asks the API what would happen: what
// stands in the way, or which workspaces go with the account. Then the person types their email.
import { useState } from 'react';
import {
  afterFailedDeletion,
  blockerKey,
  confirmsAccount,
  type DeletionBlocker,
  type DeletionPreview,
  teamTarget,
} from '../../lib/accountDeletion.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { authClient } from '../../lib/auth-client.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import { Input } from '../ui/input.tsx';

export type DeleteAccountCopy = Pick<Messages, 'accountDeletion' | 'common' | 'errors'>;

export default function DeleteAccount({
  copy,
  contact = null,
}: {
  copy: DeleteAccountCopy;
  /** The operator's address (CONTACT_EMAIL), offered when something stands in the way. */
  contact?: string | null;
}) {
  const t = copy.accountDeletion;
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<DeletionPreview | null>(null);
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const message = (failure: unknown, fallback: string) =>
    (failure instanceof ApiError && copy.errors[failure.kind]) || fallback;

  async function load() {
    setError(null);
    try {
      setPreview(await browserApi().accountDeletion());
    } catch (failure) {
      setError(message(failure, t.loadFailed));
    }
  }

  function change(next: boolean) {
    if (busy) return;
    setOpen(next);
    if (!next) return;
    setPreview(null);
    setTyped('');
    void load();
  }

  async function remove() {
    if (!preview || !confirmsAccount(typed, preview.email)) return;
    setBusy(true);
    setError(null);
    const statusOf = (failure: unknown) => (failure instanceof ApiError ? failure.status : 0);
    try {
      await browserApi().deleteAccount(typed);
    } catch (failure) {
      const outcome = await afterFailedDeletion(
        statusOf(failure),
        () => browserApi().me(),
        statusOf,
      );
      if (outcome !== 'deleted') {
        setBusy(false);
        // something changed while the dialog was open: show what stands in the way now
        if (failure instanceof ApiError && failure.code === 'account_deletion_blocked')
          await load();
        else setError(outcome === 'refused' ? t.failed : t.unknown);
        return;
      }
    }
    // The session went with the account. Signing out clears the cookies, the cached session too;
    // if that fails, the next request is refused by the API and the middleware clears them.
    try {
      await authClient.signOut();
    } catch {
      // Nothing left to sign out of.
    }
    window.location.assign('/entrar?deleted=1');
  }

  async function goToTeam(workspaceId: string) {
    setBusy(true);
    setError(null);
    try {
      await browserApi().activateWorkspace(workspaceId);
      window.location.assign('/ajustes/equipo');
    } catch (failure) {
      setError(message(failure, t.loadFailed));
      setBusy(false);
    }
  }

  const reason = (blocker: DeletionBlocker) =>
    fmt(t.blockers[blockerKey(blocker.code)], { workspace: blocker.workspace_name ?? '—' });
  const blocked = Boolean(preview?.blockers.length);

  return (
    <>
      <Button
        variant="destructive"
        className="pointer-coarse:min-h-11"
        onClick={() => change(true)}
      >
        {t.open}
      </Button>
      <Dialog open={open} onOpenChange={change}>
        <DialogContent closeLabel={copy.common.close} className="max-h-[85dvh] overflow-y-auto">
          <DialogTitle>{blocked ? t.blockedTitle : t.dialogTitle}</DialogTitle>
          <DialogDescription>{blocked ? t.body : t.goes}</DialogDescription>
          {!preview && !error && <p className="text-fg-muted mt-4 text-sm">{t.checking}</p>}
          {preview && blocked && (
            <ul className="mt-4 grid gap-4 text-sm" data-testid="deletion-blockers">
              {preview.blockers.map((blocker) => {
                const team = teamTarget(blocker);
                return (
                  <li key={`${blocker.code}:${blocker.workspace_id}`}>
                    <p className="break-words">{reason(blocker)}</p>
                    {team && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="mt-2 h-auto min-h-9 whitespace-normal pointer-coarse:min-h-11"
                        disabled={busy}
                        onClick={() => goToTeam(team)}
                      >
                        {fmt(t.goToTeam, { workspace: blocker.workspace_name ?? '—' })}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {blocked && contact && (
            <p className="text-fg-muted mt-4 text-sm break-words">
              {fmt(t.contact, { email: contact })}
            </p>
          )}
          {preview && !blocked && (
            <form
              className="mt-4 grid gap-3 text-sm"
              onSubmit={(event) => {
                event.preventDefault();
                void remove();
              }}
            >
              {preview.deletes.length > 0 && (
                <div>
                  <p className="font-medium">{t.deletesWorkspaces}</p>
                  <ul className="mt-1 list-disc pl-5">
                    {preview.deletes.map((workspace) => (
                      <li key={workspace.id} className="break-words">
                        {workspace.name}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {preview.leaves.length > 0 && <p className="text-fg-muted">{t.stays}</p>}
              <p className="text-fg-muted">{t.retention}</p>
              <div>
                <label
                  htmlFor="delete-account-email"
                  className="text-fg block pb-1.5 text-[0.8125rem] break-words"
                >
                  {fmt(t.confirmLabel, { email: preview.email })}
                </label>
                <Input
                  id="delete-account-email"
                  type="email"
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  className="pointer-coarse:min-h-11"
                  value={typed}
                  onChange={(event) => setTyped(event.target.value)}
                />
              </div>
              {/* M97d: on a phone the two are stacked, the destructive one on top. */}
              <div className="mt-2 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <DialogClose asChild>
                  <Button type="button" variant="ghost" disabled={busy}>
                    {copy.common.cancel}
                  </Button>
                </DialogClose>
                <Button
                  type="submit"
                  variant="destructive"
                  disabled={busy || !confirmsAccount(typed, preview.email)}
                >
                  {busy ? t.deleting : t.confirm}
                </Button>
              </div>
            </form>
          )}
          <p aria-live="polite" className="text-destructive mt-3 text-sm">
            {error}
          </p>
        </DialogContent>
      </Dialog>
    </>
  );
}
