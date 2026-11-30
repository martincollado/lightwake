// SPDX-License-Identifier: AGPL-3.0-or-later
// An image that never shows a grey box or a broken-image icon (DESIGN.md «Imagen ausente»): without a
// source, or when the file does not load, it draws the cinematic fallback: a black frame (#0A0A0A) with
// a mono label in spaced capitals, «SIN VIÑETA · 1.1», and a subtle vignette. It fills its parent,
// which keeps the aspect, the radius and the overflow. `FrameBox.astro` is the same for server pages.
import { type ImgHTMLAttributes, useEffect, useRef, useState } from 'react';
import { cn } from '../../lib/utils.ts';

export function FrameFallback({
  label,
  code,
  className,
}: {
  /** «Sin viñeta», «Sin portada», «Sin imagen»... Left out, only the code shows. */
  label?: string;
  /** The shot code (`1.1`), when the image is a shot's. */
  code?: string | null;
  className?: string;
}) {
  const name = [label, code].filter(Boolean).join(' · ');
  return (
    <div
      role="img"
      aria-label={name || undefined}
      aria-hidden={name ? undefined : true}
      className={cn('frame-fallback', className)}
    >
      <span>
        {label ? <span data-long>{label}</span> : null}
        {label && code ? <span data-sep> · </span> : null}
        {code ? <span data-code>{code}</span> : null}
      </span>
    </div>
  );
}

interface Props extends Omit<ImgHTMLAttributes<HTMLImageElement>, 'src' | 'alt'> {
  src?: string | null;
  alt?: string;
  label?: string;
  code?: string | null;
  /** Classes of the wrapper (the image itself always fills it, `object-cover`). */
  boxClassName?: string;
}

export default function FrameImage({
  src,
  alt = '',
  label,
  code,
  boxClassName,
  className,
  ...rest
}: Props) {
  const [failed, setFailed] = useState(false);
  const img = useRef<HTMLImageElement>(null);

  // A new source gets a new chance.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `src` is the trigger
  useEffect(() => setFailed(false), [src]);
  // Server-rendered islands can fail before React listens: look again once mounted.
  useEffect(() => {
    const el = img.current;
    if (el?.complete && el.naturalWidth === 0 && el.currentSrc !== '') setFailed(true);
  });

  if (!src || failed) {
    return (
      <div className={cn('frame-box', boxClassName)}>
        <FrameFallback label={label} code={code} />
      </div>
    );
  }
  return (
    <div className={cn('frame-box', boxClassName)}>
      <img
        ref={img}
        src={src}
        alt={alt}
        onError={() => setFailed(true)}
        className={className}
        {...rest}
      />
    </div>
  );
}
