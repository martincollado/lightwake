// SPDX-License-Identifier: AGPL-3.0-or-later
// "Añadir referencia": uploads an image to the library through POST /v1/references/upload.
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { type ProjectRef, parseTagInput, referencesClient } from '../../lib/references.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label } from '../ui/input.tsx';
import { UnderlineTabs } from '../ui/UnderlineTabs.tsx';
import { InstagramForm } from './InstagramForm.tsx';

export function AddReferenceDialog({
  open,
  onOpenChange,
  copy,
  errors,
  projects,
  onAdded,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  copy: Messages['references'];
  errors: Messages['errors'];
  projects: ProjectRef[];
  onAdded: () => Promise<void>;
}) {
  const t = copy;
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [tags, setTags] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [kind, setKind] = useState<'image' | 'instagram'>('image');

  const reset = () => {
    setFile(null);
    setTitle('');
    setTags('');
    setError(null);
    setKind('image');
  };

  async function submit(e: { preventDefault: () => void }) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await referencesClient(browserApi()).upload(
        file,
        title.trim() || file.name.replace(/\.[^.]+$/, ''),
        parseTagInput(tags),
      );
      await onAdded();
      reset();
      onOpenChange(false);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 403
          ? t.noWrite
          : `${t.addFailed} ${err instanceof ApiError ? (errors[err.kind] ?? '') : ''}`.trim(),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset();
        onOpenChange(next);
      }}
    >
      <DialogContent closeLabel={t.close} className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogTitle>{t.addTitle}</DialogTitle>
        <DialogDescription>{kind === 'image' ? t.addBody : t.instagram.addBody}</DialogDescription>
        <UnderlineTabs
          className="mt-3"
          label={t.addTitle}
          value={kind}
          onChange={setKind}
          tabs={[
            { id: 'image', label: t.instagram.tabImage },
            { id: 'instagram', label: t.instagram.tabLink },
          ]}
        />
        {kind === 'instagram' ? (
          <InstagramForm
            copy={t}
            errors={errors}
            projects={projects}
            onCancel={() => onOpenChange(false)}
            onSaved={async () => {
              await onAdded();
              reset();
              onOpenChange(false);
            }}
          />
        ) : (
          <form onSubmit={(e) => void submit(e)} className="mt-4 flex flex-col gap-4">
            <div>
              <Label htmlFor="ref-file">{t.addFile}</Label>
              <Input
                id="ref-file"
                type="file"
                accept="image/*"
                required
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="h-auto py-2"
              />
            </div>
            <div>
              <Label htmlFor="ref-title">{t.addName}</Label>
              <Input
                id="ref-title"
                value={title}
                maxLength={200}
                onChange={(e) => setTitle(e.target.value)}
              />
            </div>
            <div>
              <Label htmlFor="ref-tags">{t.addTags}</Label>
              <Input id="ref-tags" value={tags} onChange={(e) => setTags(e.target.value)} />
            </div>
            {error ? (
              <p role="alert" className="text-destructive text-sm">
                {error}
              </p>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
                {t.cancel}
              </Button>
              <Button type="submit" disabled={busy || !file}>
                <Plus aria-hidden="true" />
                {busy ? t.adding : t.addSubmit}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
