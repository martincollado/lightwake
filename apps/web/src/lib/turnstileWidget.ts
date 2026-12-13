// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Cloudflare Turnstile in the browser: the «managed» widget, shown only when it needs the person
 * (`appearance: interaction-only`). The script is loaded the first time a protected form is used,
 * and only when the instance has a site key.
 */
const SCRIPT_URL = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
/** Long enough for someone to tick the box when Cloudflare asks for it. */
const WAIT_MS = 60_000;

export interface TurnstileApi {
  render(holder: HTMLElement, options: Record<string, unknown>): string | undefined;
  reset(id: string): void;
  remove(id: string): void;
}

export interface TurnstileHandle {
  /** The current token, or the next one; null when the check cannot be completed. */
  token(timeoutMs?: number): Promise<string | null>;
  /** Tokens are single use: call after every request that carried one. */
  reset(): void;
  remove(): void;
}

let loading: Promise<TurnstileApi> | null = null;

function loadApi(): Promise<TurnstileApi> {
  loading ??= new Promise<TurnstileApi>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = SCRIPT_URL;
    script.async = true;
    const fail = () => {
      loading = null;
      script.remove();
      reject(new Error('turnstile script'));
    };
    script.onload = () => {
      const api = (window as { turnstile?: TurnstileApi }).turnstile;
      if (api) resolve(api);
      else fail();
    };
    script.onerror = fail;
    document.head.append(script);
  });
  return loading;
}

export function mountTurnstile(
  holder: HTMLElement,
  options: { siteKey: string; language: string; theme?: 'auto' | 'light' | 'dark' },
  load: () => Promise<TurnstileApi> = loadApi,
): TurnstileHandle {
  let current: string | null = null;
  let widget: { api: TurnstileApi; id: string } | null = null;
  let removed = false;
  let broken = false;
  const waiting = new Set<(token: string | null) => void>();
  const settle = (token: string | null) => {
    for (const done of waiting) done(token);
    waiting.clear();
  };
  const failed = () => {
    current = null;
    settle(null);
  };

  function start(): void {
    broken = false;
    load()
      .then((api) => {
        if (removed) return;
        const id = api.render(holder, {
          sitekey: options.siteKey,
          language: options.language,
          theme: options.theme ?? 'auto',
          size: 'flexible',
          appearance: 'interaction-only',
          callback: (token: string) => {
            current = token;
            settle(token);
          },
          // Space around the widget only while it is on screen.
          'before-interactive-callback': () => {
            holder.dataset.challenge = 'on';
          },
          'after-interactive-callback': () => {
            delete holder.dataset.challenge;
          },
          'expired-callback': () => {
            current = null;
          },
          'timeout-callback': failed,
          'error-callback': () => {
            failed();
            return true;
          },
        });
        if (id === undefined) {
          broken = true;
          failed();
        } else widget = { api, id };
      })
      .catch(() => {
        broken = true;
        failed();
      });
  }
  start();

  return {
    token(timeoutMs = WAIT_MS) {
      if (current) return Promise.resolve(current);
      // A blocked or failed script gets another try on the next submit.
      if (broken) start();
      return new Promise((resolve) => {
        const done = (token: string | null) => {
          clearTimeout(timer);
          waiting.delete(done);
          resolve(token);
        };
        const timer = setTimeout(() => done(null), timeoutMs);
        waiting.add(done);
      });
    },
    reset() {
      current = null;
      if (widget) widget.api.reset(widget.id);
    },
    remove() {
      removed = true;
      failed();
      if (widget) widget.api.remove(widget.id);
      widget = null;
      delete holder.dataset.challenge;
    },
  };
}
