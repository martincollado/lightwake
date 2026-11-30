// SPDX-License-Identifier: AGPL-3.0-or-later
// §9.4 · «Dosier PDF»: options, "Generate dossier" (queues the worker job), the list of earlier
// dossiers (polled while one is pending) and the download. Own component: the export page of the
// guide and the day plan do not share state with it.
import { CircleCheck, CircleX, Download, Loader, Plus, X } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import {
  type DeliveryCopy,
  type DossierRow,
  dossierUrl,
  isPendingExport,
  listDossiers,
  listLibraryReferences,
  MAX_REFERENCES,
  newestFirst,
  type ReferenceItem,
  requestDossier,
  shouldPollDossiers,
} from '../../lib/delivery.ts';
import { formatDate, formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

const POLL_MS = 2500;
const TONE: Record<string, string> = {
  pending: 'text-fg-muted',
  running: 'text-info',
  done: 'text-ok',
  failed: 'text-destructive',
};

export default function DossierPanel({
  slug,
  locale,
  initialRows,
  isPrivate,
  canRequest,
  copy,
}: {
  slug: string;
  locale: Locale;
  initialRows: DossierRow[];
  isPrivate: boolean;
  canRequest: boolean;
  copy: DeliveryCopy;
}) {
  const t = copy.dossier;
  const [rows, setRows] = useState(initialRows);
  const [dates, setDates] = useState<string[]>([]);
  const [draftDate, setDraftDate] = useState('');
  const [library, setLibrary] = useState<ReferenceItem[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);

  const refresh = useCallback(async () => {
    try {
      setRows(await listDossiers(browserApi(), slug));
    } catch {
      setMessage({ tone: 'error', text: copy.refreshFailed });
    }
  }, [slug, copy.refreshFailed]);

  useEffect(() => {
    listLibraryReferences(browserApi())
      .then(setLibrary)
      .catch(() => setLibrary([]));
  }, []);

  const polling = shouldPollDossiers(rows);
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [polling, refresh]);

  async function generate() {
    setBusy(true);
    setMessage(null);
    try {
      await requestDossier(browserApi(), slug, { dates, references: picked });
      setMessage({ tone: 'ok', text: t.requested });
      await refresh();
    } catch {
      setMessage({ tone: 'error', text: t.requestFailed });
    } finally {
      setBusy(false);
    }
  }

  function addDate() {
    if (draftDate && !dates.includes(draftDate)) setDates([...dates, draftDate].sort());
    setDraftDate('');
  }

  function toggle(id: string) {
    setPicked((now) =>
      now.includes(id)
        ? now.filter((x) => x !== id)
        : now.length >= MAX_REFERENCES
          ? now
          : [...now, id],
    );
  }

  const list = newestFirst(rows);
  const statusLabel: Record<string, string> = {
    pending: copy.statusPending,
    running: copy.statusRunning,
    done: copy.statusDone,
    failed: copy.statusFailed,
  };
  const allowed = canRequest;

  return (
    <section className="border-border bg-surface flex flex-col gap-5 rounded-lg border p-5">
      <header>
        <h2 className="font-display text-xl">{t.title}</h2>
        <p className="text-fg-muted mt-1 max-w-prose text-sm">{t.body}</p>
      </header>

      <div>
        <Label htmlFor="dossier-date">{t.dates}</Label>
        <div className="flex flex-wrap gap-2">
          <Input
            id="dossier-date"
            className="min-w-0 flex-1 basis-40"
            type="date"
            value={draftDate}
            onChange={(event) => setDraftDate(event.target.value)}
          />
          <Button variant="outline" onClick={addDate} disabled={!draftDate}>
            <Plus aria-hidden="true" />
            {t.addDate}
          </Button>
        </div>
        {dates.length > 0 && (
          <ul className="mt-2 flex flex-wrap gap-2">
            {dates.map((date) => (
              <li
                key={date}
                className="border-control-border flex items-center gap-1 rounded-md border py-0.5 pr-1 pl-2 text-sm"
              >
                {formatDate(locale, date)}
                <button
                  type="button"
                  aria-label={fmt(t.removeDate, { date })}
                  className="text-fg-muted hover:text-fg rounded p-1"
                  onClick={() => setDates(dates.filter((d) => d !== date))}
                >
                  <X className="size-3.5" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
        <p className="text-fg-muted mt-1.5 text-xs">{t.datesNote}</p>
      </div>

      <fieldset>
        <legend className="label-mono pb-1.5">{t.references}</legend>
        {library.length === 0 ? (
          <p className="text-fg-muted text-sm">{t.referencesNone}</p>
        ) : (
          <ul className="grid max-h-48 gap-1 overflow-y-auto sm:grid-cols-2">
            {library.map((ref) => (
              <li key={ref.id}>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={picked.includes(ref.id)}
                    onChange={() => toggle(ref.id)}
                  />
                  <span className="truncate">{ref.title || ref.id.slice(0, 8)}</span>
                </label>
              </li>
            ))}
          </ul>
        )}
        <p className="text-fg-muted mt-1.5 text-xs">
          {fmt(t.referencesNote, { max: MAX_REFERENCES })}
        </p>
      </fieldset>

      <div className="flex flex-col items-start gap-2">
        <Button onClick={generate} disabled={!allowed || busy}>
          {busy ? <Loader className="animate-spin" aria-hidden="true" /> : null}
          {busy ? t.generating : t.generate}
        </Button>
        {isPrivate && allowed ? <p className="text-warn text-xs">{t.ownerOnly}</p> : null}
        <p aria-live="polite" className="text-sm">
          {message ? (
            <span className={message.tone === 'ok' ? 'text-ok' : 'text-destructive'}>
              {message.text}
            </span>
          ) : null}
        </p>
      </div>

      <div>
        <h3 className="font-display text-lg">{t.historyTitle}</h3>
        {list.length === 0 ? (
          <p className="text-fg-muted mt-2 text-sm">{t.historyEmpty}</p>
        ) : (
          <ul className="divide-border mt-2 divide-y">
            {list.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center gap-3 py-2.5">
                <span className={`flex items-center gap-1.5 text-sm ${TONE[row.status]}`}>
                  {row.status === 'done' ? (
                    <CircleCheck className="size-4" aria-hidden="true" />
                  ) : row.status === 'failed' ? (
                    <CircleX className="size-4" aria-hidden="true" />
                  ) : (
                    <Loader className="size-4 animate-spin" aria-hidden="true" />
                  )}
                  {statusLabel[row.status] ?? row.status}
                </span>
                <span className="text-fg-muted text-sm">
                  {formatDateTime(locale, row.created_at)}
                </span>
                {row.status === 'failed' && row.error ? (
                  <span className="text-destructive text-sm">{row.error}</span>
                ) : null}
                {isPendingExport(row.status) ? (
                  <span className="text-fg-muted text-xs">{copy.workerHint}</span>
                ) : null}
                {row.status === 'done' && row.asset_id ? (
                  <Button asChild variant="outline" size="sm" className="ml-auto">
                    <a href={dossierUrl(slug, row.id)} download={`${slug}-dossier.pdf`}>
                      <Download aria-hidden="true" />
                      {t.download}
                    </a>
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
