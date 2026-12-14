// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Copying to the clipboard, in ONE place for the whole web.
 *
 * `navigator.clipboard` is missing outside a secure context (a self-hosted
 * instance on plain HTTP) and may refuse (permissions, an embedded frame), so
 * there is a second way: a throwaway `<textarea>` and `execCommand('copy')`.
 *
 * Nothing is awaited before `writeText`: Safari only allows the write while the
 * click is still being handled.
 */

/** The part of the browser this needs. Injected so it can be tested without a DOM. */
export interface ClipboardEnv {
  clipboard?: { writeText(text: string): Promise<void> };
  document?: Document;
}

const browserEnv = (): ClipboardEnv => ({
  clipboard: globalThis.navigator?.clipboard,
  document: globalThis.document,
});

/**
 * Resolves `true` only when the text really reached the clipboard.
 *
 * `near` is the control that was pressed: inside a modal dialog or a menu the
 * throwaway field has to live inside it, or the focus trap takes the selection away.
 */
export function copyText(
  text: string,
  near?: Element | null,
  env: ClipboardEnv = browserEnv(),
): Promise<boolean> {
  const fallback = () => legacyCopy(text, near, env.document);
  if (!env.clipboard?.writeText) return Promise.resolve(fallback());
  try {
    return env.clipboard.writeText(text).then(() => true, fallback);
  } catch {
    return Promise.resolve(fallback());
  }
}

function legacyCopy(text: string, near: Element | null | undefined, doc?: Document): boolean {
  if (!doc?.body) return false;
  const focused = doc.activeElement as HTMLElement | null;
  const host = (near ?? focused)?.closest?.(
    'dialog, [role="dialog"], [role="alertdialog"], [role="menu"]',
  );
  const area = doc.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.setAttribute('aria-hidden', 'true');
  area.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none';
  (host ?? doc.body).appendChild(area);
  try {
    area.focus({ preventScroll: true });
    area.select();
    area.setSelectionRange(0, text.length);
    return doc.execCommand('copy');
  } catch {
    return false;
  } finally {
    area.remove();
    focused?.focus?.({ preventScroll: true });
  }
}

/** Leaves the text selected, for the person to copy by hand when nothing else could. */
export function selectForManualCopy(source: Element | null | undefined): void {
  if (!source) return;
  if ('select' in source && typeof source.select === 'function') {
    (source as HTMLInputElement).focus();
    (source as HTMLInputElement).select();
    return;
  }
  source.ownerDocument.getSelection()?.selectAllChildren(source);
}
