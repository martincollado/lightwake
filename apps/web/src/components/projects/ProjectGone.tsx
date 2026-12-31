// SPDX-License-Identifier: AGPL-3.0-or-later
// Pen E111e · The project was deleted while this page was open: nothing here can be saved any more.
import { ArrowLeft } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { isOthers } from '../../lib/liveMap.ts';
import { useLive } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import type { ProjectDeletionCopy } from './DeleteProjectDialog.tsx';

export default function ProjectGone({ slug, copy }: { slug: string; copy: ProjectDeletionCopy }) {
  const t = copy.projectDeletion;
  const { client } = useLive(slug);
  const [gone, setGone] = useState(false);

  useEffect(
    () =>
      client?.onEvent(async (event) => {
        // the same event says «renamed» or «archived»: only a 404 means it is gone
        if (event.kind !== 'project' || !isOthers(event, client.getSnapshot().you?.user ?? null))
          return;
        try {
          await browserApi().chain(slug);
        } catch (e) {
          if (e instanceof ApiError && e.kind === 'not_found') setGone(true);
        }
      }),
    [client, slug],
  );

  const leave = () => window.location.assign('/');
  return (
    <Dialog open={gone} onOpenChange={(open) => !open && leave()}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle className="pr-8">{t.goneTitle}</DialogTitle>
        <DialogDescription className="pt-3">{t.goneBody}</DialogDescription>
        <div className="mt-5 flex flex-col sm:items-end">
          <Button variant="outline" asChild>
            <a href="/">
              <ArrowLeft aria-hidden="true" />
              {t.goToProjects}
            </a>
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
