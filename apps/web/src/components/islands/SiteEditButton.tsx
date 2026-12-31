// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · «Editar» on the site sheet: every field of the site. A saved rename changes the slug, so the
// sheet reloads at the new address.
import { Pencil } from 'lucide-react';
import { useRef, useState } from 'react';
import type { Locale } from '../../lib/i18n/index.ts';
import type { SiteLocation } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import SiteAutosaveDialog from './SiteAutosaveDialog.tsx';
import type { SiteFormCopy } from './SiteForm.tsx';

export default function SiteEditButton({
  slug,
  location,
  copy,
  locale,
  cloud,
}: {
  slug: string;
  location: SiteLocation;
  copy: SiteFormCopy;
  locale: Locale;
  cloud?: { workspaceId: string } | null;
}) {
  const [open, setOpen] = useState(false);
  /** The row after the last save: the page behind is server rendered and follows on close. */
  const saved = useRef<SiteLocation | null>(null);

  const close = () => {
    setOpen(false);
    // The slug follows the name: land on the sheet's current address.
    if (saved.current) {
      window.location.assign(
        `/p/${encodeURIComponent(slug)}/sitios/${encodeURIComponent(saved.current.slug)}`,
      );
    }
  };

  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        <Pencil aria-hidden="true" />
        {copy.sitesEdit.editSite}
      </Button>
      {open ? (
        <SiteAutosaveDialog
          slug={slug}
          location={saved.current ?? location}
          copy={copy}
          locale={locale}
          cloud={cloud}
          onSaved={(row) => {
            saved.current = row;
          }}
          onClose={close}
        />
      ) : null}
    </>
  );
}
