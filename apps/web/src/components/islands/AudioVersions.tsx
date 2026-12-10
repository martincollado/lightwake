// SPDX-License-Identifier: AGPL-3.0-or-later
// README phase 5 · What generation produced, to listen to and choose: the music pieces of the
// project (one active) and the generated candidates of a cue. Listening plays the stored original
// in a plain audio element, apart from the timeline player. Nothing is applied except by a click.
import { Check, Sparkles } from 'lucide-react';
import { audioUrl } from '../../lib/api.ts';
import type { CueVersion, MusicVersion } from '../../lib/audio.ts';
import { formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';

type Copy = Pick<Messages, 'audio' | 'common'>;

export function MusicVersionsCard({
  versions,
  copy,
  canEdit,
  busy,
  onActivate,
  onGenerate,
  bare = false,
}: {
  versions: MusicVersion[];
  copy: Copy;
  canEdit: boolean;
  busy: boolean;
  onActivate: (name: string) => void;
  onGenerate: () => void;
  /** Inside a tab: no card of its own. */
  bare?: boolean;
}) {
  const t = copy.audio.generate;
  return (
    <section
      aria-label={t.versions.title}
      className={bare ? undefined : 'rounded-lg border border-border bg-surface p-4'}
    >
      <header className="mb-3 flex items-center justify-between gap-2">
        <h3 className="label-mono">{t.versions.title}</h3>
        {canEdit ? (
          <Button size="sm" onClick={onGenerate}>
            <Sparkles aria-hidden="true" />
            {t.music.open}
          </Button>
        ) : null}
      </header>
      {versions.length === 0 ? (
        <p className="text-sm text-fg-muted">{t.versions.empty}</p>
      ) : (
        <ul className="grid gap-3">
          {versions.map((v) => (
            <li key={v.id} className="rounded-md border border-border p-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{v.name}</span>
                {v.generation_id ? (
                  <span className="label-mono text-[0.6875rem] text-fg-muted">
                    {t.versions.generated}
                  </span>
                ) : null}
                <span className="ml-auto">
                  {v.active ? (
                    <span className="label-mono inline-flex items-center gap-1 text-ok">
                      <Check className="size-3.5" aria-hidden="true" />
                      {t.versions.active}
                    </span>
                  ) : canEdit ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => onActivate(v.name)}
                    >
                      {busy ? t.versions.activating : t.versions.activate}
                    </Button>
                  ) : null}
                </span>
              </div>
              {v.playable && v.asset_id ? (
                // biome-ignore lint/a11y/useMediaCaption: music has no transcript
                <audio
                  controls
                  preload="none"
                  className="mt-2 h-9 w-full"
                  aria-label={fmt(t.versions.listen, { name: v.name })}
                  src={audioUrl(v.asset_id, false)}
                />
              ) : (
                <p className="mt-1 text-xs text-fg-muted">{t.versions.noAudio}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function CueVersionsCard({
  versions,
  copy,
  locale,
  canEdit,
  busy,
  onUse,
  onGenerate,
}: {
  versions: CueVersion[];
  copy: Copy;
  locale: Locale;
  canEdit: boolean;
  busy: boolean;
  onUse: (assetId: string) => void;
  onGenerate: () => void;
}) {
  const t = copy.audio.generate;
  return (
    <section
      aria-label={t.cueVersions.title}
      className="max-w-3xl rounded-lg border border-border bg-surface p-4"
    >
      <header className="mb-3 flex items-center justify-between gap-2">
        <h3 className="label-mono">{t.cueVersions.title}</h3>
        {canEdit ? (
          <Button size="sm" onClick={onGenerate}>
            <Sparkles aria-hidden="true" />
            {t.sfx.open}
          </Button>
        ) : null}
      </header>
      {versions.length === 0 ? (
        <p className="text-sm text-fg-muted">{t.cueVersions.empty}</p>
      ) : (
        <ul className="grid gap-3">
          {versions.map((v, index) => {
            const n = versions.length - index; // newest first: the oldest is candidate 1
            return (
              <li key={v.asset_id} className="rounded-md border border-border p-2 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{fmt(t.cueVersions.version, { n })}</span>
                  {v.created_at ? (
                    <span className="data-mono text-xs text-fg-muted">
                      {formatDateTime(locale, v.created_at)}
                    </span>
                  ) : null}
                  <span className="ml-auto">
                    {v.active ? (
                      <span className="label-mono inline-flex items-center gap-1 text-ok">
                        <Check className="size-3.5" aria-hidden="true" />
                        {t.cueVersions.inUse}
                      </span>
                    ) : canEdit ? (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => onUse(v.asset_id)}
                      >
                        {busy ? t.cueVersions.using : t.cueVersions.use}
                      </Button>
                    ) : null}
                  </span>
                </div>
                {/* biome-ignore lint/a11y/useMediaCaption: a sound effect has no transcript */}
                <audio
                  controls
                  preload="none"
                  className="mt-2 h-9 w-full"
                  aria-label={fmt(t.cueVersions.listen, { n })}
                  src={audioUrl(v.asset_id, true)}
                />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
