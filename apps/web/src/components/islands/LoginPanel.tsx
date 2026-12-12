// SPDX-License-Identifier: AGPL-3.0-or-later
// Sign-in buttons (E1). Only the providers the server has configured are rendered.
import { Building2, LogIn, Mail } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { authClient } from '../../lib/auth-client.ts';
import { hasGoogleClientId, prefersRedirectSignIn } from '../../lib/one-tap.ts';
import { mountTurnstile, type TurnstileHandle } from '../../lib/turnstileWidget.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label } from '../ui/input.tsx';

export interface LoginLabels {
  withGoogle: string;
  withGithub: string;
  withOidc: string;
  withMagicLink: string;
  emailLabel: string;
  emailPlaceholder: string;
  sendLink: string;
  linkSent: string;
  failed: string;
  notAllowed: string;
  /** Error box labels, already formatted ("Status · Email not allowed"). */
  failedLabel: string;
  notAllowedLabel: string;
  /** Store-review sign-in (ADR-051): the code step shown only to the configured review account. */
  reviewCodeLabel: string;
  reviewCodeHint: string;
  reviewSignIn: string;
  reviewCodeWrong: string;
  /** Turnstile (optional): the human check could not be completed or was refused. */
  captchaFailed: string;
}

/** POST to a Better Auth endpoint of this origin; null when it does not exist or fails. */
async function postAuth(path: string, body: unknown): Promise<Record<string, unknown> | null> {
  try {
    const res = await fetch(`/api/auth${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify(body),
    });
    if (!res.ok) return null;
    return (await res.json()) as Record<string, unknown>;
  } catch {
    return null;
  }
}

// lucide v1 ships no brand icons: the GitHub mark (Octicons "mark-github", MIT) inline, sized like them.
function GithubMark(props: React.ComponentProps<'svg'>) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" {...props}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}

// The primary button is as wide as its content (E1), not the whole column.
// Every size is a design pixel times --k (the viewport width / 1440, set by the sign-in page): E1 at
// 1440, E1g at 2560, E1h at 3840. Without the variable (tests, other pages) --k falls back to 1px.
const primaryClass =
  'h-[calc(44*var(--k,1px))] w-fit self-start gap-[calc(8*var(--k,1px))] rounded-[calc(6*var(--k,1px))] px-[calc(20*var(--k,1px))] py-0 text-[length:calc(15*var(--k,1px))] [&_svg:not([class*=size-])]:size-[calc(16*var(--k,1px))]';
const secondaryClass =
  'h-[calc(40*var(--k,1px))] justify-start gap-[calc(8*var(--k,1px))] rounded-[calc(6*var(--k,1px))] px-[calc(16*var(--k,1px))] text-[length:calc(14*var(--k,1px))] [&_svg:not([class*=size-])]:size-[calc(16*var(--k,1px))]';
const fieldClass = 'h-[calc(44*var(--k,1px))] text-[length:calc(14*var(--k,1px))]';

export interface LoginProvider {
  id: 'google' | 'github' | 'oidc' | 'magic_link';
  /** Ready-made label (OIDC may carry the configured provider name). */
  label: string;
}

export default function LoginPanel({
  providers,
  labels,
  callbackURL = '/',
  googleClientId = null,
  turnstileSiteKey = null,
  locale = 'es',
  note,
}: {
  providers: LoginProvider[];
  labels: LoginLabels;
  /** Same-origin path to open after signing in. */
  callbackURL?: string;
  /** Public Google client ID: with it the official Google button (One Tap) replaces ours. */
  googleClientId?: string | null;
  /** Public Turnstile site key: with it the sign-in link form asks for a human check. */
  turnstileSiteKey?: string | null;
  locale?: string;
  /** Line shown right after the primary button (E1): the invitation note. */
  note?: string;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [showEmail, setShowEmail] = useState(false);
  const [email, setEmail] = useState('');
  const [reviewStep, setReviewStep] = useState(false);
  const [code, setCode] = useState('');
  const [message, setMessage] = useState<{
    tone: 'ok' | 'error';
    text: string;
    label?: string;
  } | null>(null);

  async function run(id: string, action: () => Promise<{ error?: unknown } | undefined>) {
    setBusy(id);
    setMessage(null);
    try {
      const result = await action();
      if (result && 'error' in result && result.error) {
        setMessage({ tone: 'error', text: labels.failed, label: labels.failedLabel });
        setBusy(null);
      }
    } catch {
      setMessage({ tone: 'error', text: labels.failed, label: labels.failedLabel });
      setBusy(null);
    }
  }

  // The check of the sign-in link form: mounted with the form, so nothing is loaded before that.
  const turnstileRef = useRef<HTMLDivElement>(null);
  const turnstile = useRef<TurnstileHandle | null>(null);
  useEffect(() => {
    const holder = turnstileRef.current;
    if (!showEmail || !turnstileSiteKey || !holder) return;
    const theme = document.documentElement.getAttribute('data-theme');
    const widget = mountTurnstile(holder, {
      siteKey: turnstileSiteKey,
      language: locale,
      theme: theme === 'light' || theme === 'dark' ? theme : 'auto',
    });
    turnstile.current = widget;
    return () => {
      widget.remove();
      turnstile.current = null;
    };
  }, [showEmail, turnstileSiteKey, locale]);

  /** Sends the link, with the human check when the instance has one. */
  async function sendLink() {
    if (!turnstileSiteKey) return authClient.signIn.magicLink({ email, callbackURL });
    const widget = turnstile.current;
    const token = await widget?.token();
    if (!token) {
      setMessage({ tone: 'error', text: labels.captchaFailed, label: labels.failedLabel });
      setBusy(null);
      return undefined;
    }
    try {
      const result = await authClient.signIn.magicLink({
        email,
        callbackURL,
        fetchOptions: { headers: { 'x-captcha-response': token } },
      });
      if (result.error?.code === 'CAPTCHA_FAILED') {
        setMessage({ tone: 'error', text: labels.captchaFailed, label: labels.failedLabel });
        setBusy(null);
        return undefined;
      }
      return result;
    } finally {
      widget?.reset();
    }
  }

  const primaryId = providers[0]?.id;

  // Official Google button (shows the detected account). If Google does not paint it (script blocked,
  // origin not authorised, no Google session), our own button below stays as the way in.
  const googleRef = useRef<HTMLDivElement>(null);
  const [googlePainted, setGooglePainted] = useState(false);
  const offersGoogle = providers.some((p) => p.id === 'google');
  useEffect(() => {
    const holder = googleRef.current;
    if (!offersGoogle || !holder || !hasGoogleClientId(googleClientId)) return;
    // On a phone our own button (redirect flow) stays: Google's popup button does nothing there.
    if (prefersRedirectSignIn(window.matchMedia?.bind(window))) return;
    let cancelled = false;
    const themeNow = () =>
      document.documentElement.getAttribute('data-theme') ??
      (window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
    // One paint per page load. Each paint initialises Google Identity again, and a second
    // initialise leaves Google's fallback button visible next to its iframe (two buttons, seen in
    // pro when the theme script set data-theme right after hydration). The dark button reads well
    // on both themes, so a theme switch does not repaint it.
    import('../../lib/one-tap-client.ts')
      .then(({ renderGoogleButton }) =>
        renderGoogleButton({
          clientId: googleClientId,
          container: holder,
          theme: themeNow(),
          locale,
          callbackURL,
          onError: (key) =>
            setMessage({
              tone: 'error',
              text: key === 'not_allowed' ? labels.notAllowed : labels.failed,
              label: key === 'not_allowed' ? labels.notAllowedLabel : labels.failedLabel,
            }),
        }),
      )
      .then((painted) => {
        if (!cancelled) setGooglePainted(painted);
      })
      .catch(() => {
        if (!cancelled) setGooglePainted(false);
      });
    return () => {
      cancelled = true;
    };
  }, [
    offersGoogle,
    googleClientId,
    locale,
    callbackURL,
    labels.notAllowed,
    labels.failed,
    labels.notAllowedLabel,
    labels.failedLabel,
  ]);

  const nodes = providers.map((provider) => {
    if (provider.id === 'magic_link') {
      return (
        <div key={provider.id} className="flex flex-col gap-[calc(12*var(--k,1px))]">
          <Button
            type="button"
            variant={primaryId === provider.id ? 'default' : 'outline'}
            className={primaryId === provider.id ? primaryClass : secondaryClass}
            onClick={() => setShowEmail((open) => !open)}
            aria-expanded={showEmail}
          >
            <Mail aria-hidden="true" />
            {provider.label}
          </Button>
          {showEmail && (
            <form
              className="flex flex-col gap-[calc(12*var(--k,1px))]"
              onSubmit={(event) => {
                event.preventDefault();
                run('magic_link', async () => {
                  if (reviewStep) {
                    const signed = await postAuth('/review-login/sign-in', {
                      email,
                      code,
                      callbackURL,
                    });
                    if (signed?.ok === true && typeof signed.redirect === 'string') {
                      window.location.assign(signed.redirect);
                      return undefined;
                    }
                    setMessage({
                      tone: 'error',
                      text: labels.reviewCodeWrong,
                      label: labels.failedLabel,
                    });
                    setBusy(null);
                    return undefined;
                  }
                  // The store-review account (ADR-051) types a code instead of getting a link.
                  const check = await postAuth('/review-login/check', { email });
                  if (check?.code === true) {
                    setReviewStep(true);
                    setBusy(null);
                    return undefined;
                  }
                  const result = await sendLink();
                  if (result && !result.error) {
                    setMessage({ tone: 'ok', text: labels.linkSent });
                    setBusy(null);
                  }
                  return result;
                });
              }}
            >
              <div>
                <Label htmlFor="login-email">{labels.emailLabel}</Label>
                <Input
                  id="login-email"
                  type="email"
                  required
                  autoComplete="email"
                  className={fieldClass}
                  placeholder={labels.emailPlaceholder}
                  value={email}
                  readOnly={reviewStep}
                  onChange={(event) => setEmail(event.target.value)}
                />
                {turnstileSiteKey && (
                  <div
                    ref={turnstileRef}
                    className="data-[challenge=on]:mt-[calc(12*var(--k,1px))]"
                  />
                )}
              </div>
              {reviewStep && (
                <div>
                  <Label htmlFor="login-review-code">{labels.reviewCodeLabel}</Label>
                  <Input
                    id="login-review-code"
                    type="text"
                    required
                    autoFocus
                    autoComplete="one-time-code"
                    autoCapitalize="characters"
                    spellCheck={false}
                    className={fieldClass}
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    aria-describedby="login-review-hint"
                  />
                  <p
                    id="login-review-hint"
                    className="text-fg-muted mt-[calc(6*var(--k,1px))] text-[length:calc(12*var(--k,1px))]"
                  >
                    {labels.reviewCodeHint}
                  </p>
                </div>
              )}
              <Button type="submit" className={fieldClass} disabled={busy === 'magic_link'}>
                {reviewStep ? labels.reviewSignIn : labels.sendLink}
              </Button>
            </form>
          )}
        </div>
      );
    }
    const Icon = provider.id === 'github' ? GithubMark : provider.id === 'oidc' ? Building2 : LogIn;
    const ownButton = (
      <Button
        key={provider.id}
        type="button"
        variant={primaryId === provider.id ? 'default' : 'outline'}
        className={primaryId === provider.id ? primaryClass : secondaryClass}
        disabled={busy !== null}
        onClick={() =>
          run(provider.id, () => authClient.signIn.social({ provider: provider.id, callbackURL }))
        }
      >
        <Icon aria-hidden="true" />
        {provider.label}
      </Button>
    );
    if (provider.id !== 'google') return ownButton;
    return (
      <div key={provider.id} className="flex flex-col">
        <div
          ref={googleRef}
          data-testid="google-button"
          // Google's iframe is light: a dark page would give it an opaque white backdrop
          // (mismatched color-scheme), so its container declares light.
          className={googlePainted ? 'flex min-h-11 w-full max-w-[400px] justify-start' : 'w-full'}
          style={{ colorScheme: 'light' }}
        />
        {!googlePainted && ownButton}
      </div>
    );
  });

  return (
    <div className="flex flex-col gap-[calc(28*var(--k,1px))]">
      {nodes[0]}
      {note && <p className="text-fg-muted text-[length:calc(12*var(--k,1px))]">{note}</p>}
      {nodes.length > 1 && (
        <div className="flex w-full flex-col gap-[calc(10*var(--k,1px))]">{nodes.slice(1)}</div>
      )}
      {message?.tone === 'error' && (
        // The same bordered box as the server-rendered error (E1): label in the error colour + message.
        <div
          role="alert"
          className="border-destructive rounded-[calc(6*var(--k,1px))] border p-[calc(14*var(--k,1px))]"
        >
          {message.label && (
            <p className="text-destructive font-mono text-[length:calc(10*var(--k,1px))] tracking-[calc(1.5*var(--k,1px))] uppercase">
              {message.label}
            </p>
          )}
          <p className="mt-[calc(6*var(--k,1px))] text-[length:calc(13*var(--k,1px))] leading-normal">
            {message.text}
          </p>
        </div>
      )}
      {message?.tone === 'ok' && (
        <p role="status" className="text-ok text-[length:calc(13*var(--k,1px))]">
          {message.text}
        </p>
      )}
    </div>
  );
}
