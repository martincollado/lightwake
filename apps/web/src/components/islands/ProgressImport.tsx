// SPDX-License-Identifier: AGPL-3.0-or-later
// M6 · Import the guide's progress file: the crew's ticks become «shot» on the shots.
// The file is read in the browser and sent as JSON; the API validates and stays the authority.
import { FileUp } from 'lucide-react';
import { useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { checkProgressFile, type ProgressResult } from '../../lib/dayPlan.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';

export type ProgressImportCopy = Pick<Messages, 'dayPlan' | 'errors'>;

export default function ProgressImport({
  slug,
  projectId,
  copy,
  canImport,
}: {
  slug: string;
  projectId?: string;
  copy: ProgressImportCopy;
  canImport: boolean;
}) {
  const t = copy.dayPlan.import;
  const input = useRef<HTMLInputElement>(null);
  const [fileName, setFileName] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ProgressResult | null>(null);

  async function send(event: React.SyntheticEvent) {
    event.preventDefault();
    const file = input.current?.files?.[0];
    if (!file) return;
    setError(null);
    setResult(null);
    const checked = checkProgressFile(await file.text(), slug, projectId);
    if (!checked.ok) {
      setError(t.errors[checked.reason]);
      return;
    }
    setBusy(true);
    try {
      setResult(await browserApi().importGuideProgress(slug, checked.body));
    } catch (e) {
      const kind = e instanceof ApiError ? e.kind : 'unknown';
      setError(copy.errors[kind] ?? t.errors.failed);
    } finally {
      setBusy(false);
    }
  }

  const lines = result
    ? [
        result.applied.length ? fmt(t.applied, { codes: result.applied.join(', ') }) : null,
        result.unchanged.length ? fmt(t.unchanged, { codes: result.unchanged.join(', ') }) : null,
        result.skipped_discarded.length
          ? fmt(t.skipped, { codes: result.skipped_discarded.join(', ') })
          : null,
      ].filter((line): line is string => line !== null)
    : [];

  return (
    <section className="rounded-lg border border-border bg-surface p-4">
      <h2 className="label-mono">{t.title}</h2>
      <p className="mt-2 text-sm text-fg-muted">{t.body}</p>
      {canImport ? (
        <form onSubmit={send} className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-center">
          <input
            ref={input}
            type="file"
            accept="application/json,.json"
            className="sr-only"
            id="progress-file"
            aria-label={t.choose}
            onChange={(event) => {
              setFileName(event.target.files?.[0]?.name ?? null);
              setError(null);
              setResult(null);
            }}
          />
          <Button type="button" variant="outline" onClick={() => input.current?.click()}>
            <FileUp aria-hidden="true" />
            {t.choose}
          </Button>
          <span className="data-mono min-w-0 truncate text-xs text-fg-muted">{fileName}</span>
          <Button type="submit" disabled={busy || !fileName}>
            {busy ? t.sending : t.send}
          </Button>
        </form>
      ) : (
        <p className="mt-3 text-sm text-fg-muted">{t.readOnly}</p>
      )}
      <div aria-live="polite" className="mt-3 flex flex-col gap-1 text-sm">
        {error ? <p className="text-destructive">{error}</p> : null}
        {result && lines.length === 0 ? <p className="text-ok">{t.nothing}</p> : null}
        {lines.map((line) => (
          <p key={line} className="text-ok">
            {line}
          </p>
        ))}
      </div>
    </section>
  );
}
