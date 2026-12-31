// SPDX-License-Identifier: AGPL-3.0-or-later
// Pen E111a, M111a · The last section of the project settings: archive (or recover) and delete.
import { Archive, ArchiveRestore } from 'lucide-react';
import { type ReactNode, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { Locale } from '../../lib/i18n/index.ts';
import { moveError, rememberArchived } from '../../lib/projectDeletion.ts';
import { Button } from '../ui/button.tsx';
import DeleteProjectDialog, { type ProjectDeletionCopy } from './DeleteProjectDialog.tsx';

function Row({ title, body, children }: { title: string; body: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 p-4 @2xl:flex-row @2xl:items-center @2xl:justify-between @2xl:gap-6">
      <div className="min-w-0">
        <h3 className="text-sm font-medium">{title}</h3>
        <p className="text-fg-muted mt-1 text-sm">{body}</p>
      </div>
      {children}
    </div>
  );
}

export default function ArchiveOrDelete({
  slug,
  title,
  archived,
  owner,
  locale,
  copy,
}: {
  slug: string;
  title: string;
  archived: boolean;
  owner: boolean;
  locale: Locale;
  copy: ProjectDeletionCopy;
}) {
  const t = copy.projectDeletion;
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function archive() {
    await browserApi().archiveProject(slug);
    rememberArchived({ slug, title });
    window.location.assign('/');
  }

  async function move() {
    setBusy(true);
    setError(null);
    try {
      if (!archived) return await archive();
      await browserApi().recoverProject(slug);
      window.location.reload();
    } catch (e) {
      setError(moveError(copy, e));
      setBusy(false);
    }
  }

  return (
    <section className="@container" aria-labelledby="archive-or-delete">
      <h2 id="archive-or-delete" className="label-mono font-normal">
        {t.section}
      </h2>
      <div className="border-border bg-surface divide-border mt-3 divide-y rounded-lg border">
        <Row
          title={archived ? t.recoverTitle : t.archiveTitle}
          body={
            archived ? t.recoverBody : owner ? t.archiveBody : `${t.archiveBody} ${t.ownerOnly}`
          }
        >
          <Button variant="outline" disabled={busy} onClick={() => void move()}>
            {archived ? <ArchiveRestore aria-hidden="true" /> : <Archive aria-hidden="true" />}
            {archived ? (busy ? t.recovering : t.recover) : busy ? t.archiving : t.archive}
          </Button>
        </Row>
        {owner ? (
          <Row title={t.deleteTitle} body={t.deleteBody}>
            <Button variant="destructive" disabled={busy} onClick={() => setDeleting(true)}>
              {t.deleteOpen}
            </Button>
          </Row>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="text-destructive mt-3 text-sm">
          {error}
        </p>
      ) : null}
      {owner ? (
        <DeleteProjectDialog
          open={deleting}
          onOpenChange={setDeleting}
          slug={slug}
          title={title}
          locale={locale}
          copy={copy}
          onArchive={archived ? undefined : archive}
        />
      ) : null}
    </section>
  );
}
