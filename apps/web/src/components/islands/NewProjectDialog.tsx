// SPDX-License-Identifier: AGPL-3.0-or-later
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Privacy, ProjectKind } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '../ui/dialog.tsx';
import { Input, Label, Select } from '../ui/input.tsx';

export interface NewProjectLabels {
  trigger: string;
  title: string;
  description: string;
  titleLabel: string;
  subtitleLabel: string;
  kindLabel: string;
  privacyLabel: string;
  privacyHint: string;
  kinds: Record<ProjectKind, string>;
  privacies: Record<Privacy, string>;
  create: string;
  cancel: string;
  close: string;
  errors: Record<string, string>;
}

export default function NewProjectDialog({ labels }: { labels: NewProjectLabels }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [subtitle, setSubtitle] = useState('');
  const [kind, setKind] = useState<ProjectKind>('video');
  const [privacy, setPrivacy] = useState<Privacy>('private');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const project = await browserApi().createProject({
        title: title.trim(),
        ...(subtitle.trim() ? { subtitle: subtitle.trim() } : {}),
        kind,
        privacy,
      });
      // a new project opens on its empty canvas, which asks for one sentence (E25)
      window.location.assign(`/p/${encodeURIComponent(project.slug)}/lienzo`);
    } catch (caught) {
      const kindOfError = caught instanceof ApiError ? caught.kind : 'unknown';
      setError(labels.errors[kindOfError] ?? labels.errors.unknown ?? '');
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <Plus aria-hidden="true" />
          {labels.trigger}
        </Button>
      </DialogTrigger>
      <DialogContent closeLabel={labels.close}>
        <DialogTitle>{labels.title}</DialogTitle>
        <DialogDescription>{labels.description}</DialogDescription>
        <form onSubmit={submit} className="mt-5 flex flex-col gap-4">
          <div>
            <Label htmlFor="np-title">{labels.titleLabel}</Label>
            <Input
              id="np-title"
              required
              maxLength={300}
              value={title}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="np-subtitle">{labels.subtitleLabel}</Label>
            <Input
              id="np-subtitle"
              maxLength={300}
              value={subtitle}
              onChange={(event) => setSubtitle(event.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <Label htmlFor="np-kind">{labels.kindLabel}</Label>
              <Select
                id="np-kind"
                value={kind}
                onChange={(event) => setKind(event.target.value as ProjectKind)}
              >
                {(Object.keys(labels.kinds) as ProjectKind[]).map((value) => (
                  <option key={value} value={value}>
                    {labels.kinds[value]}
                  </option>
                ))}
              </Select>
            </div>
            <div>
              <Label htmlFor="np-privacy">{labels.privacyLabel}</Label>
              <Select
                id="np-privacy"
                value={privacy}
                onChange={(event) => setPrivacy(event.target.value as Privacy)}
              >
                {(Object.keys(labels.privacies) as Privacy[]).map((value) => (
                  <option key={value} value={value}>
                    {labels.privacies[value]}
                  </option>
                ))}
              </Select>
            </div>
          </div>
          <p className="text-xs text-fg-muted">{labels.privacyHint}</p>
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              {labels.cancel}
            </Button>
            <Button type="submit" disabled={busy || title.trim() === ''}>
              {labels.create}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
