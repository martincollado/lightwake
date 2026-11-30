// SPDX-License-Identifier: AGPL-3.0-or-later
// The four cinema animations of the "Thinking" row (DESIGN §6b, approved by Martin on 24 nov
// 2026): inline SVG + CSS (`.cine-*` in global.css), tokens only, decorative. Under
// `prefers-reduced-motion` the CSS freezes each one on a still frame.
import type { CinemaAnimation } from './cinema.ts';

const STRIPES = [8, 13, 18, 23];

function SunArc() {
  return (
    <span className="cine cine-sun-arc" data-anim="sun-arc" aria-hidden="true">
      <svg aria-hidden="true" viewBox="0 0 32 28" width="32" height="28">
        <path
          d="M3 22 A13 13 0 0 1 29 22"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeDasharray="2 3"
          strokeLinecap="round"
        />
        <line x1="1" y1="24.5" x2="31" y2="24.5" stroke="currentColor" strokeWidth="1.5" />
      </svg>
      <span className="cine-sun" />
    </span>
  );
}

function Clapper() {
  return (
    <span className="cine cine-clapper" data-anim="clapper" aria-hidden="true">
      <svg aria-hidden="true" viewBox="0 0 32 28" width="32" height="28">
        <rect
          x="4"
          y="13"
          width="24"
          height="12"
          rx="1"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
        />
        <g className="cine-clapper-bar">
          <rect x="4" y="7" width="24" height="6" rx="1" fill="currentColor" />
          {STRIPES.map((x) => (
            <polygon
              key={x}
              points={`${x},13 ${x + 3},13 ${x + 5},7 ${x + 2},7`}
              fill="var(--bg)"
            />
          ))}
        </g>
      </svg>
    </span>
  );
}

function FilmStrip() {
  const holes = Array.from({ length: 9 }, (_, i) => i * 6 - 6);
  return (
    <span className="cine cine-film-strip" data-anim="film-strip" aria-hidden="true">
      <svg aria-hidden="true" viewBox="0 0 40 28" width="40" height="28">
        <defs>
          <clipPath id="cine-film-clip">
            <rect x="1" y="3" width="38" height="22" />
          </clipPath>
        </defs>
        <rect
          x="1"
          y="3"
          width="38"
          height="22"
          rx="1"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
        />
        <g clipPath="url(#cine-film-clip)">
          <g className="cine-film-holes" fill="currentColor">
            {holes.map((x) => (
              <g key={x}>
                <rect x={x} y="4.5" width="3" height="2.5" rx="0.5" />
                <rect x={x} y="21" width="3" height="2.5" rx="0.5" />
              </g>
            ))}
          </g>
          {[0, 1, 2].map((i) => (
            <rect
              key={i}
              className={`cine-frame cine-frame-${i}`}
              x={5 + i * 11}
              y="9"
              width="9"
              height="10"
              rx="1"
              fill="var(--accent)"
            />
          ))}
        </g>
      </svg>
    </span>
  );
}

function Viewfinder() {
  return (
    <span className="cine cine-viewfinder" data-anim="viewfinder" aria-hidden="true">
      <svg aria-hidden="true" viewBox="0 0 32 28" width="32" height="28">
        <g
          className="cine-brackets"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
        >
          <path d="M3 9 V3 H9" />
          <path d="M23 3 H29 V9" />
          <path d="M29 19 V25 H23" />
          <path d="M9 25 H3 V19" />
        </g>
        <circle
          className="cine-target"
          cx="16"
          cy="14"
          r="4"
          fill="none"
          stroke="var(--accent)"
          strokeWidth="1.8"
        />
        <circle cx="16" cy="14" r="0.9" fill="var(--accent)" />
      </svg>
    </span>
  );
}

export function CinemaMark({ animation }: { animation: CinemaAnimation }) {
  switch (animation) {
    case 'sun-arc':
      return <SunArc />;
    case 'clapper':
      return <Clapper />;
    case 'film-strip':
      return <FilmStrip />;
    case 'viewfinder':
      return <Viewfinder />;
  }
}
