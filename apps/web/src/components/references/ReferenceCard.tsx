// SPDX-License-Identifier: AGPL-3.0-or-later
// "Tarjeta de referencia" (E91): an 11 rem image, the source pill, the title (two lines), the
// "author · licence" line and the project and shot chips. The round actions on the image show on
// hover, on focus inside the card and always on touch screens, so keyboard users reach them too.
import { Clapperboard, ExternalLink, Folder, Trash2, TriangleAlert } from 'lucide-react';
import { type ReactNode, useState } from 'react';
import { assetUrl } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { authorLabel, instagramOf } from '../../lib/instagram.ts';
import {
  type LibraryReference,
  type ProjectRef,
  referenceChips,
  sourceHost,
  sourceOf,
} from '../../lib/references.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { InstagramIcon } from '../ui/InstagramIcon.tsx';

export type RefCopy = Messages['references'];

/** The source pill: dark and translucent with near-white text, legible over any photo (fixed). */
export function SourcePill({ children }: { children: ReactNode }) {
  return (
    <span className="absolute top-2.5 left-2.5 max-w-[calc(100%-1.25rem)] truncate rounded-full bg-[rgb(10_10_10/0.8)] px-2.5 py-1 text-xs font-medium text-white">
      {children}
    </span>
  );
}

const roundAction =
  'inline-flex size-[1.875rem] items-center justify-center rounded-full bg-[rgb(10_10_10/0.8)] text-white outline-none transition-colors hover:bg-[rgb(10_10_10)] focus-visible:ring-2 focus-visible:ring-accent';

export function Chip({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <span className="border-border text-fg-muted inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs">
      {icon}
      <span className="truncate">{children}</span>
    </span>
  );
}

/**
 * The dark tile of an Instagram reference (E100b): nothing from Instagram is loaded for it, so it
 * is the glyph and a mono label, never the post's picture. A stable image the person attached
 * (for the offline guide) is shown instead when there is one.
 */
function InstagramTile({
  reference,
  unavailable,
  copy: t,
}: {
  reference: LibraryReference;
  unavailable: boolean;
  copy: RefCopy;
}) {
  const ig = instagramOf(reference);
  if (ig?.has_screenshot) {
    return (
      <FrameImage
        src={assetUrl(reference.asset, 640)}
        alt={fmt(t.thumbAlt, { title: reference.title || t.untitled })}
        label={t.noImage}
        loading="lazy"
        referrerPolicy="no-referrer"
      />
    );
  }
  const Icon = unavailable ? TriangleAlert : InstagramIcon;
  return (
    <div
      className={cn(
        'bg-surface-2 flex size-full flex-col items-center justify-center gap-2.5',
        unavailable ? 'text-warn' : 'text-fg-muted',
      )}
    >
      <Icon className="size-8" aria-hidden="true" />
      <span className="data-mono text-[0.6875rem] tracking-[0.2em]">
        {unavailable ? t.instagram.cardUnavailable : t.instagram.cardNotLoaded}
      </span>
    </div>
  );
}

export function ReferenceCard({
  reference,
  projects,
  copy: t,
  onRemove,
  onOpen,
  unavailable = false,
}: {
  reference: LibraryReference;
  projects: ProjectRef[];
  copy: RefCopy;
  /** Present when the person may remove references; resolves to an error text or null. */
  onRemove?: (reference: LibraryReference) => Promise<string | null>;
  /** Opens the detail of an Instagram reference (the only kind that has one in the library). */
  onOpen?: (reference: LibraryReference) => void;
  /** An Instagram post that did not load the last time the person asked for it (E100e). */
  unavailable?: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const ig = instagramOf(reference);
  const warn = Boolean(ig) && unavailable;
  const title = ig && unavailable ? t.instagram.unavailableTitle : reference.title || t.untitled;
  const chips = referenceChips(reference, projects);
  const source = sourceOf(reference);
  const host = sourceHost(reference.source);
  const line = ig ? authorLabel(ig) : reference.license || host || t.uploadedLine;
  const pill =
    source === 'instagram'
      ? warn
        ? t.instagram.cardPillUnavailable
        : t.instagram.source
      : t.providers[source];
  return (
    <article
      className={cn(
        'group h-full bg-surface flex min-w-0 flex-col overflow-hidden rounded-[var(--radius)] border transition-colors',
        warn
          ? 'border-warn'
          : 'border-border hover:border-control-border focus-within:border-control-border',
      )}
    >
      <div className="relative h-44 shrink-0 overflow-hidden">
        {ig ? (
          <InstagramTile reference={reference} unavailable={warn} copy={t} />
        ) : (
          <FrameImage
            src={assetUrl(reference.asset, 640)}
            alt={fmt(t.thumbAlt, { title })}
            label={t.noImage}
            loading="lazy"
            referrerPolicy="no-referrer"
          />
        )}
        {ig && onOpen ? (
          <button
            type="button"
            aria-label={fmt(t.instagram.openCard, { title })}
            onClick={() => onOpen(reference)}
            className="focus-visible:ring-accent absolute inset-0 outline-none focus-visible:ring-2 focus-visible:ring-inset"
          />
        ) : null}
        <SourcePill>{pill}</SourcePill>
        {(host && reference.source) || chips.shot?.href || onRemove ? (
          <div className="absolute top-2.5 right-2.5 flex gap-1.5 pointer-coarse:top-auto pointer-coarse:bottom-2.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 pointer-coarse:opacity-100">
            {host && reference.source ? (
              <a
                href={reference.source}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={fmt(t.openSource, { title })}
                className={roundAction}
              >
                <ExternalLink className="size-3.5" aria-hidden="true" />
              </a>
            ) : null}
            {chips.shot?.href ? (
              <a
                href={chips.shot.href}
                aria-label={fmt(t.openShot, {
                  code: chips.shot.code,
                  title: chips.project?.title ?? '',
                })}
                className={roundAction}
              >
                <Clapperboard className="size-3.5" aria-hidden="true" />
              </a>
            ) : null}
            {onRemove ? (
              <button
                type="button"
                aria-label={fmt(t.removeReference, { title })}
                className={roundAction}
                onClick={() => setConfirming(true)}
              >
                <Trash2 className="size-3.5" aria-hidden="true" />
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1 p-3.5">
        {confirming && onRemove ? (
          <div role="alert" className="flex flex-col gap-2.5">
            <p className="text-destructive text-sm leading-snug">
              {fmt(t.confirmRemove, { title })}
            </p>
            {failure ? <p className="text-destructive text-xs">{failure}</p> : null}
            <div className="flex gap-2">
              <Button
                variant="destructive"
                size="sm"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  const error = await onRemove(reference);
                  setBusy(false);
                  if (error) setFailure(error);
                }}
              >
                <Trash2 aria-hidden="true" />
                {t.confirmRemoveYes}
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
                {t.cancel}
              </Button>
            </div>
          </div>
        ) : null}
        <h3 className={confirming ? 'sr-only' : 'line-clamp-2 text-sm leading-snug font-medium'}>
          {ig && onOpen ? (
            <button
              type="button"
              onClick={() => onOpen(reference)}
              className="focus-visible:ring-accent rounded-sm text-left outline-none focus-visible:ring-2"
            >
              {title}
            </button>
          ) : (
            title
          )}
        </h3>
        <p className="text-fg-muted truncate text-xs">{line}</p>
        {chips.project || chips.shot ? (
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {chips.project ? (
              <Chip icon={<Folder className="size-3.5 shrink-0" aria-hidden="true" />}>
                {chips.project.title}
              </Chip>
            ) : null}
            {chips.shot ? (
              <Chip icon={<Clapperboard className="size-3.5 shrink-0" aria-hidden="true" />}>
                {fmt(t.shotChip, { code: chips.shot.code })}
              </Chip>
            ) : null}
          </div>
        ) : null}
      </div>
    </article>
  );
}
