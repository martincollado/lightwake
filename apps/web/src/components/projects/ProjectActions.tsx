// SPDX-License-Identifier: AGPL-3.0-or-later
// Pen E111c, E111d · What can be done with a project from the list: «⋯» on every card and
// «Recuperar» on an archived one.
import { Archive, ArchiveRestore, Ellipsis, SlidersHorizontal, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import { moveError, rememberArchived } from '../../lib/projectDeletion.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import DeleteProjectDialog, { type ProjectDeletionCopy } from './DeleteProjectDialog.tsx';

export default function ProjectActions({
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
  /** Only the owner of the workspace deletes. */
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
    window.location.reload();
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(moveError(copy, e));
      setBusy(false);
    }
  }

  return (
    <div className="flex min-w-0 flex-col gap-1.5 @2xl:items-end">
      {/* On a phone the menu sits by the title (card padding + cover + gap), not alone on a row; an
          error stays below, in the flow. */}
      <div
        className={cn(
          'flex items-center gap-2',
          !archived && 'absolute top-32 right-4 @2xl:static',
        )}
      >
        {archived ? (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await browserApi().recoverProject(slug);
                window.location.reload();
              })
            }
          >
            <ArchiveRestore aria-hidden="true" />
            {busy ? t.recovering : t.recover}
          </Button>
        ) : null}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="outline"
              size="icon"
              className="size-10 pointer-coarse:size-11"
              disabled={busy}
              aria-label={fmt(t.menu, { title })}
            >
              <Ellipsis aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem asChild className="pointer-coarse:h-11">
              <a href={`/p/${encodeURIComponent(slug)}/ajustes`}>
                <SlidersHorizontal aria-hidden="true" />
                {t.settings}
              </a>
            </DropdownMenuItem>
            {archived ? null : (
              <DropdownMenuItem className="pointer-coarse:h-11" onSelect={() => void run(archive)}>
                <Archive aria-hidden="true" />
                {t.archive}
              </DropdownMenuItem>
            )}
            {owner ? (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  className="text-destructive pointer-coarse:h-11"
                  onSelect={() => setDeleting(true)}
                >
                  <Trash2 aria-hidden="true" />
                  {t.deleteOpen}
                </DropdownMenuItem>
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {error ? (
        <p role="alert" className="text-destructive max-w-80 text-sm @2xl:text-right">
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
    </div>
  );
}
