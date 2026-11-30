// SPDX-License-Identifier: AGPL-3.0-or-later
// The "Arco" symbol at its 16 px optical size (the favicon's drawing): the sun just risen, the
// dotted path and the horizon. One colour, currentColor. For the folded sidebar and small chrome.
export default function ArcoIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" className={className} aria-hidden="true">
      <circle cx="5" cy="7" r="3" />
      <circle cx="10" cy="4" r="1.1" />
      <circle cx="13" cy="6" r="1.1" />
      <circle cx="14" cy="9" r="1.1" />
      <rect x="1" y="11" width="14" height="2" rx="0.5" />
    </svg>
  );
}
