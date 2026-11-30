// SPDX-License-Identifier: AGPL-3.0-or-later
import { type ImgHTMLAttributes, useEffect, useRef, useState } from "react";

/**
 * An image that never shows a grey box or a broken icon: without a source, or when the file does not
 * load, a black frame (#0A0A0A) with a mono label in spaced capitals («SIN VIÑETA · 1.1») and a subtle
 * vignette. It fills its parent. Same look as `apps/web/src/components/ui/FrameImage.tsx` (the canvas
 * package cannot import from the app), sized in px like the rest of the canvas.
 */
export function FrameFallback({ label, code }: { label?: string; code?: string | null }) {
  const name = [label, code].filter(Boolean).join(" · ");
  return (
    <div
      role="img"
      aria-label={name || undefined}
      aria-hidden={name ? undefined : true}
      className="rj-frame-fallback"
    >
      <span>
        {label ? <span data-long>{label}</span> : null}
        {label && code ? <span data-sep> · </span> : null}
        {code ? <span data-code>{code}</span> : null}
      </span>
    </div>
  );
}

interface Props extends Omit<ImgHTMLAttributes<HTMLImageElement>, "src" | "alt"> {
  src?: string | null;
  alt?: string;
  label?: string;
  code?: string | null;
}

export function FrameImage({ src, alt = "", label, code, ...rest }: Props) {
  const [failed, setFailed] = useState(false);
  const img = useRef<HTMLImageElement>(null);

  useEffect(() => setFailed(false), [src]);
  useEffect(() => {
    const el = img.current;
    if (el?.complete && el.naturalWidth === 0 && el.currentSrc !== "") setFailed(true);
  });

  return (
    <div className="rj-frame-box">
      {!src || failed ? (
        <FrameFallback label={label} code={code} />
      ) : (
        <img ref={img} src={src} alt={alt} onError={() => setFailed(true)} {...rest} />
      )}
    </div>
  );
}
