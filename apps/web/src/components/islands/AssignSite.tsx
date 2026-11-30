// SPDX-License-Identifier: AGPL-3.0-or-later
// M6 · «Asignar sitio» from the day plan: one dialog for the whole page, opened by the buttons the
// server-rendered rows carry (`data-assign-site="<code>"`). The shot is linked to the chosen site
// as primary through the same API as the site sheet, and the page reloads to recompute its sun.
import { useEffect, useId, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Label, Select } from '../ui/input.tsx';

export type AssignSiteCopy = Pick<Messages, 'sitesEdit' | 'common' | 'errors'>;

export default function AssignSite({
  slug,
  sites,
  copy,
}: {
  slug: string;
  sites: { id: string; name: string }[];
  copy: AssignSiteCopy;
}) {
  const t = copy.sitesEdit.assign;
  const [code, setCode] = useState<string | null>(null);
  const [siteId, setSiteId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = useId();

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      const button = (event.target as Element | null)?.closest<HTMLElement>('[data-assign-site]');
      if (!button) return;
      setCode(button.dataset.assignSite ?? null);
      setSiteId('');
      setError(null);
    };
    document.addEventListener('click', onClick);
    return () => document.removeEventListener('click', onClick);
  }, []);

  async function assign() {
    if (!code || !siteId) return;
    setBusy(true);
    setError(null);
    try {
      await browserApi().linkShot(slug, siteId, code, 'primary');
      window.location.reload();
    } catch (failure) {
      setError(failure instanceof ApiError ? (copy.errors[failure.kind] ?? t.failed) : t.failed);
      setBusy(false);
    }
  }

  return (
    <Dialog open={code !== null} onOpenChange={(open) => (open ? undefined : setCode(null))}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{fmt(t.title, { code: code ?? '' })}</DialogTitle>
        <DialogDescription>{t.body}</DialogDescription>
        <form
          className="mt-4 space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            void assign();
          }}
        >
          {sites.length === 0 ? (
            <p className="text-fg-muted text-sm">
              {t.noSites}{' '}
              <a
                className="text-accent hover:underline"
                href={`/p/${encodeURIComponent(slug)}/sitios`}
              >
                {t.createOne}
              </a>
            </p>
          ) : (
            <div>
              <Label htmlFor={`${id}-site`}>{t.site}</Label>
              <Select id={`${id}-site`} value={siteId} onChange={(e) => setSiteId(e.target.value)}>
                <option value="">{t.choose}</option>
                {sites.map((site) => (
                  <option key={site.id} value={site.id}>
                    {site.name}
                  </option>
                ))}
              </Select>
            </div>
          )}
          <p role="alert" className="text-destructive min-h-5 text-sm">
            {error}
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setCode(null)}>
              {copy.sitesEdit.actions.cancel}
            </Button>
            <Button type="submit" disabled={!siteId || busy}>
              {busy ? t.working : t.confirm}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
