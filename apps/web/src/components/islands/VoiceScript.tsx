// SPDX-License-Identifier: AGPL-3.0-or-later
// E14 · The voice script of the texts page: the project's narrator, then each block with who wrote
// it and who speaks it (ADR-058: two different people more often than not).
import { Mic } from 'lucide-react';
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { AudioTimeline, AudioVoice } from '../../lib/audio.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { withProjectNarrator } from '../../lib/narratorVoice.ts';
import type { VoiceBlock } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import ProjectNarratorRow from './ProjectNarratorRow.tsx';

export type VoiceScriptCopy = Pick<Messages, 'texts' | 'narrator' | 'common' | 'errors'>;

/** Who speaks a block, and every take of it that someone else speaks. */
function Speakers({ voice, copy }: { voice: AudioVoice; copy: Messages['narrator'] }) {
  const n = voice.voice_narrator ?? null;
  const inherited = voice.narrator_source === 'project';
  return (
    <>
      <span
        className={cn(
          'flex items-start gap-1.5 text-xs',
          n && !inherited ? 'text-accent' : 'text-fg-muted',
        )}
      >
        <Mic className="mt-0.5 size-3 shrink-0" aria-hidden="true" />
        <span className="min-w-0 break-words">
          {n ? fmt(copy.voiceOf, { name: n.name }) : copy.noVoice}
          {n && inherited ? ` · ${copy.fromProjectTag}` : ''}
          {n?.archived ? ` · ${copy.archived}` : ''}
        </span>
      </span>
      {(voice.cue_narrators ?? [])
        .filter((c) => c.narrator.id !== n?.id)
        .map((c) => (
          <span key={c.code} className="text-accent pl-4.5 text-xs break-words">
            {fmt(copy.cueVoice, { code: c.code, name: c.narrator.name })}
          </span>
        ))}
    </>
  );
}

export default function VoiceScript({
  slug,
  locale,
  blocks,
  covers,
  initial,
  canEdit,
  copy,
}: {
  slug: string;
  locale: Locale;
  blocks: VoiceBlock[];
  /** Block code → the shots it covers. */
  covers: Record<string, string[]>;
  /** Who narrates what; null where there is no voice to resolve (a photo project). */
  initial: AudioTimeline | null;
  canEdit: boolean;
  copy: VoiceScriptCopy;
}) {
  const t = copy.texts;
  const [view, setView] = useState(initial);
  const voices = new Map((view?.voice ?? []).map((v) => [v.code, v]));
  return (
    <div className="flex flex-col gap-4">
      {view ? (
        <ProjectNarratorRow
          slug={slug}
          locale={locale}
          narrator={view.default_narrator ?? null}
          updatedAt={view.project_updated_at}
          options={view.narrators}
          voice={view.voice}
          canEdit={canEdit}
          onSaved={(saved) => setView((v) => v && withProjectNarrator(v, saved))}
          onReload={async () => setView(await browserApi().audio(slug))}
          copy={copy}
        />
      ) : null}
      {blocks.length === 0 ? (
        <p className="border-border bg-surface text-fg-muted rounded-lg border p-4 text-sm">
          {t.emptyVoice}
        </p>
      ) : (
        <ol className="flex flex-col gap-3">
          {blocks.map((block) => {
            const voice = voices.get(block.code);
            const shots = covers[block.code] ?? [];
            return (
              <li
                key={block.code}
                id={block.code}
                className="border-border bg-surface flex scroll-mt-24 flex-col gap-2 rounded-lg border p-4 @2xl:flex-row @2xl:gap-6"
              >
                <div className="flex flex-col gap-1 @2xl:w-40 @2xl:shrink-0">
                  <span className="data-mono text-info text-sm">{block.code}</span>
                  <span className="text-fg-muted text-xs break-words">
                    {block.author
                      ? fmt(copy.narrator.writtenBy, { name: block.author })
                      : t.noAuthor}
                  </span>
                  {voice ? <Speakers voice={voice} copy={copy.narrator} /> : null}
                </div>
                <div className="min-w-0 flex-1 break-words">
                  {block.text ? (
                    <p className="font-display text-lg leading-snug">«{block.text}»</p>
                  ) : (
                    <p className="text-fg-muted text-sm">{t.noText}</p>
                  )}
                  {block.note ? <p className="text-fg-muted mt-2 text-xs">{block.note}</p> : null}
                  <p className="data-mono text-fg-muted mt-3 text-[0.6875rem]">
                    {shots.length > 0 ? `${t.covers}: ${shots.join(', ')}` : ''}
                    {block.lead_s != null ? ` · ${fmt(t.lead, { n: block.lead_s })}` : ''}
                    {block.duck_db != null ? ` · ${fmt(t.duck, { n: block.duck_db })}` : ''}
                  </p>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
