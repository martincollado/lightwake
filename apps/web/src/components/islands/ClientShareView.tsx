// SPDX-License-Identifier: AGPL-3.0-or-later
// §9.4 · What the client sees at `/c/[token]`: the shots and frames in order, a heart per shot and
// one short comment per shot. No account, no app chrome, one column that works on a phone. The
// token in the URL is the only credential; it is sent to the same-origin proxy and nowhere else.
import { Heart, Loader } from 'lucide-react';
import { useEffect, useState } from 'react';
import {
  commentTooLong,
  countFavorites,
  type DeliveryCopy,
  fetchPublicView,
  frameUrl,
  groupByPart,
  MAX_COMMENT,
  markShot,
  type PublicShot,
  type PublicView,
  ShareError,
  type ShareErrorKind,
  withMark,
} from '../../lib/delivery.ts';
import { formatDate } from '../../lib/format.ts';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Textarea } from '../ui/input.tsx';

type State =
  | { phase: 'loading' }
  | { phase: 'error'; kind: ShareErrorKind }
  | { phase: 'ready'; view: PublicView };

export default function ClientShareView({
  token,
  locale,
  copy,
}: {
  token: string;
  locale: Locale;
  copy: DeliveryCopy;
}) {
  const t = copy.client;
  const [state, setState] = useState<State>({ phase: 'loading' });
  const [onlyFavorites, setOnlyFavorites] = useState(false);

  async function load() {
    setState({ phase: 'loading' });
    try {
      setState({ phase: 'ready', view: await fetchPublicView(token) });
    } catch (error) {
      setState({ phase: 'error', kind: error instanceof ShareError ? error.kind : 'failed' });
    }
  }

  // biome-ignore lint/correctness/useExhaustiveDependencies: loads once per token
  useEffect(() => {
    void load();
  }, [token]);

  if (state.phase === 'loading') {
    return (
      <p className="text-fg-muted flex items-center gap-2 p-6 text-sm" role="status">
        <Loader className="size-4 animate-spin" aria-hidden="true" />
        {t.loading}
      </p>
    );
  }

  if (state.phase === 'error') {
    const text = {
      not_found: [t.notFoundTitle, t.notFound],
      gone: [t.goneTitle, t.gone],
      busy: [t.busyTitle, t.busy],
      invalid: [t.failedTitle, t.failed],
      failed: [t.failedTitle, t.failed],
    }[state.kind];
    const canRetry = state.kind === 'busy' || state.kind === 'failed';
    return (
      <div className="mx-auto max-w-md p-6 text-center" role="alert">
        <h1 className="font-display text-2xl">{text[0]}</h1>
        <p className="text-fg-muted mt-2 text-sm">{text[1]}</p>
        {canRetry ? (
          <Button className="mt-4" variant="outline" onClick={() => void load()}>
            {t.retry}
          </Button>
        ) : null}
      </div>
    );
  }

  const { view } = state;
  const shots = onlyFavorites ? view.shots.filter((s) => s.favorite) : view.shots;
  const favorites = countFavorites(view.shots);

  function update(code: string, patch: { favorite?: boolean; comment?: string | null }) {
    setState((now) =>
      now.phase === 'ready'
        ? { phase: 'ready', view: { ...now.view, shots: withMark(now.view.shots, code, patch) } }
        : now,
    );
  }

  return (
    <div className="mx-auto max-w-6xl px-4 pb-16 sm:px-8">
      <header className="pt-8 pb-4">
        <h1 className="font-display text-3xl leading-tight">{view.project.title}</h1>
        {view.project.subtitle ? (
          <p className="text-fg-muted mt-1">{view.project.subtitle}</p>
        ) : null}
        <p className="mt-4 text-sm">{t.intro}</p>
        <p className="text-fg-muted mt-1 text-xs">
          {fmt(t.expires, { date: formatDate(locale, view.expires_at) })}
        </p>
      </header>

      <div className="bg-bg border-border sticky top-0 z-10 flex items-center justify-between gap-3 border-b py-3">
        <p className="flex items-center gap-1.5 text-sm" aria-live="polite">
          <Heart className="text-accent size-4 fill-current" aria-hidden="true" />
          {plural(locale, t.favoritesCount, favorites)}
        </p>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={onlyFavorites}
            onChange={(event) => setOnlyFavorites(event.target.checked)}
          />
          {t.onlyFavorites}
        </label>
      </div>

      {view.shots.length === 0 ? <p className="text-fg-muted py-8 text-sm">{t.empty}</p> : null}

      {groupByPart(shots).map(({ part, shots: partShots }) => (
        <section key={part.order} className="mt-6">
          <h2 className="font-display flex items-baseline gap-3 text-xl">
            <span className="text-accent text-3xl font-light">{part.order}</span>
            {part.name}
          </h2>
          <ul className="mt-3 grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {partShots.map((shot) => (
              <ShotCard key={shot.code} shot={shot} token={token} copy={copy} onChange={update} />
            ))}
          </ul>
        </section>
      ))}

      <p className="text-fg-muted mt-10 text-center text-xs">{t.footer}</p>
    </div>
  );
}

function ShotCard({
  shot,
  token,
  copy,
  onChange,
}: {
  shot: PublicShot;
  token: string;
  copy: DeliveryCopy;
  onChange: (code: string, patch: { favorite?: boolean; comment?: string | null }) => void;
}) {
  const t = copy.client;
  const [draft, setDraft] = useState(shot.comment ?? '');
  const [saving, setSaving] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const dirty = draft.trim() !== (shot.comment ?? '');
  const tooLong = commentTooLong(draft);

  async function toggleFavorite() {
    const next = !shot.favorite;
    onChange(shot.code, { favorite: next });
    try {
      await markShot(token, shot.code, { favorite: next });
    } catch {
      onChange(shot.code, { favorite: !next }); // put it back: the heart must not lie
    }
  }

  async function saveComment() {
    setSaving('saving');
    try {
      const saved = await markShot(token, shot.code, { comment: draft.trim() });
      onChange(shot.code, { comment: saved.comment });
      setDraft(saved.comment ?? '');
      setSaving('saved');
    } catch {
      setSaving('error');
    }
  }

  return (
    <li className="border-border bg-surface overflow-hidden rounded-lg border">
      <div className="relative aspect-video">
        <FrameImage
          src={shot.has_frame ? frameUrl(token, shot.code) : null}
          label={t.noFrame}
          code={shot.code}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
        />
        <span className="bg-bg/80 absolute top-2 left-2 rounded px-2 py-0.5 text-xs font-semibold">
          {shot.code}
        </span>
      </div>
      <div className="grid gap-3 p-4">
        <div className="flex items-start gap-3">
          <p className="font-display flex-1 text-base leading-snug">{shot.what}</p>
          <button
            type="button"
            aria-pressed={shot.favorite}
            aria-label={`${shot.favorite ? t.unfavorite : t.favorite}: ${shot.code}`}
            onClick={() => void toggleFavorite()}
            className="border-control-border hover:bg-surface-2 focus-visible:ring-accent flex size-11 shrink-0 items-center justify-center rounded-full border outline-none focus-visible:ring-2"
          >
            <Heart
              className={`size-5 ${shot.favorite ? 'text-accent fill-current' : 'text-fg-muted'}`}
              aria-hidden="true"
            />
          </button>
        </div>
        {shot.site ? <p className="text-fg-muted text-sm">{shot.site}</p> : null}
        <div>
          <label htmlFor={`c-${shot.code}`} className="label-mono pb-1">
            {t.comment}
          </label>
          <Textarea
            id={`c-${shot.code}`}
            rows={2}
            value={draft}
            placeholder={t.commentPlaceholder}
            onChange={(event) => {
              setDraft(event.target.value);
              setSaving('idle');
            }}
          />
          <div className="mt-2 flex items-center gap-3">
            <Button
              size="sm"
              variant="outline"
              disabled={!dirty || tooLong || saving === 'saving'}
              onClick={() => void saveComment()}
            >
              {saving === 'saving' ? t.saving : t.save}
            </Button>
            <span
              className={`text-xs ${tooLong ? 'text-destructive' : 'text-fg-muted'}`}
              aria-live="polite"
            >
              {saving === 'saved' && !dirty
                ? t.saved
                : saving === 'error'
                  ? t.saveFailed
                  : fmt(t.commentCount, { n: draft.trim().length, max: MAX_COMMENT })}
            </span>
          </div>
        </div>
      </div>
    </li>
  );
}
