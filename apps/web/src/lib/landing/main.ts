// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · the page script: chapters (anchors, keyboard, jumps), the waitlist form and the decision
// to run the scene. The page already reads as stills; three.js is loaded only when the scene will
// run, and then at once: until it is up there is nothing behind the text.

import { mountTurnstile, type TurnstileHandle } from '../turnstileWidget.ts';
import { isFarJump, linkIsCurrent, pad2, progressAt } from './chapters.ts';
import { wireSound } from './soundUi.ts';
import { isJoinOutcome, type JoinOutcome } from './waitlist.ts';
import type { SceneCopy, World } from './world.ts';

/** How long the scene may take to come up before the page goes back to its stills. */
const START_TIMEOUT_MS = 8000;

const root = document.getElementById('landing');
if (root) boot(root);

function boot(root: HTMLElement): void {
  root.dataset.booted = '';
  const steps = [...root.querySelectorAll<HTMLElement>('.lw-step')];
  const ids = ['inicio', ...steps.map((step) => step.id)];
  const last = ids.length - 1;
  const railItems = [...root.querySelectorAll<HTMLElement>('.lw-rail li')];
  const count = root.querySelector<HTMLElement>('#lw-count');
  const progress = root.querySelector<HTMLElement>('#lw-progress');
  const calls = [...root.querySelectorAll<HTMLElement>('.lw-calls li')];
  const links = [...root.querySelectorAll<HTMLAnchorElement>('.lw-links a[data-jump]')].map(
    (el) => ({
      el,
      jump: Number(el.dataset.jump),
      until: el.dataset.until ? Number(el.dataset.until) : undefined,
    }),
  );
  const owned = links.map((link) => link.jump);

  let world: World | null = null;
  let shown = -1;
  const sound = wireSound(root);

  // Cards light up as they cross the middle of the screen.
  const cards = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) entry.target.classList.toggle('on', entry.isIntersecting);
    },
    { rootMargin: '-45% 0px -45% 0px' },
  );
  for (const step of steps) cards.observe(step);

  // Anchors: s = 0 at the very top; s = k when the card of chapter k is centred.
  const anchors = (): number[] => [
    0,
    ...steps.map(
      (step) =>
        step.getBoundingClientRect().top + window.scrollY + step.offsetHeight / 2 - innerHeight / 2,
    ),
  ];
  const scrollS = (): number => progressAt(anchors(), window.scrollY);

  function paintNav(s: number): void {
    if (progress) progress.style.transform = `scaleX(${(s / last).toFixed(4)})`;
    const k = Math.round(s);
    if (k === shown) return;
    shown = k;
    sound.chapter(k);
    railItems.forEach((item, index) => {
      item.classList.toggle('now', index === k);
      item.classList.toggle('done', index < k);
      const link = item.querySelector('a');
      if (index === k) link?.setAttribute('aria-current', 'step');
      else link?.removeAttribute('aria-current');
    });
    if (count) count.textContent = `${pad2(k)} / ${count.dataset.total ?? pad2(last)}`;
    for (const link of links) {
      if (linkIsCurrent(link, k, owned)) link.el.setAttribute('aria-current', 'true');
      else link.el.removeAttribute('aria-current');
    }
  }
  function paintCalls(s: number): void {
    for (const item of calls) item.classList.toggle('done', s >= Number(item.dataset.at));
  }

  // Jumps: near, a smooth scroll; far, a cut (a short fade) instead of flying through the journey.
  let cutting = false;
  /** False when the jump is dropped because a cut is still running. */
  function jumpTo(k: number): boolean {
    const y = anchors()[k] ?? 0;
    if (cutting) return false;
    if (!world || !isFarJump(scrollS(), k)) {
      window.scrollTo({ top: y, behavior: world ? 'smooth' : 'auto' });
      return true;
    }
    cutting = true;
    root.classList.add('cutting');
    setTimeout(() => {
      window.scrollTo({ top: y, behavior: 'auto' });
      world?.setS(k);
      setTimeout(() => {
        root.classList.remove('cutting');
        cutting = false;
      }, 60);
    }, 230);
    return true;
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target.closest('[data-jump]') : null;
    if (!(target instanceof HTMLElement)) return;
    const k = Number(target.dataset.jump);
    if (!Number.isInteger(k) || k < 0 || k > last) return;
    event.preventDefault();
    if (!jumpTo(k)) return;
    history.replaceState(null, '', `#${ids[k]}`);
    if (target.classList.contains('lw-skip')) {
      const heading = document.getElementById(ids[k] ?? '')?.querySelector('h2');
      heading?.setAttribute('tabindex', '-1');
      heading?.focus({ preventScroll: true });
    }
  });

  addEventListener('keydown', (event) => {
    const el = event.target instanceof Element ? event.target : null;
    if (el?.closest('input, textarea, select, [contenteditable]')) return;
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const k = Math.round(scrollS());
    if (event.key === 'ArrowRight') jumpTo(Math.min(last, k + 1));
    else if (event.key === 'ArrowLeft') jumpTo(Math.max(0, k - 1));
    else if (/^\d$/.test(event.key) && Number(event.key) <= last) jumpTo(Number(event.key));
    else return;
    event.preventDefault();
  });

  addEventListener(
    'scroll',
    () => {
      if (world) return;
      paintNav(scrollS());
    },
    { passive: true },
  );

  wireWaitlist(root);

  // --- The scene: only where it will run well ---------------------------------------------------
  const media = {
    reduce: matchMedia('(prefers-reduced-motion: reduce)'),
    wide: matchMedia('(min-width: 1024px)'),
    fine: matchMedia('(pointer: fine)'),
  };
  function sceneAllowed(): boolean {
    const force = new URLSearchParams(location.search).get('3d');
    if (force === '0') return false;
    if (!media.wide.matches || !media.fine.matches || media.reduce.matches) return false;
    const nav = navigator as Navigator & {
      connection?: { saveData?: boolean };
      deviceMemory?: number;
    };
    if (nav.connection?.saveData) return false;
    if (nav.deviceMemory && nav.deviceMemory < 4) return false;
    try {
      return document.createElement('canvas').getContext('webgl2') !== null;
    } catch {
      return false;
    }
  }
  function setStatic(): void {
    world?.dispose();
    world = null;
    sound.scene(false);
    // The two layouts differ in height: the chapter on screen stays the chapter on screen.
    const chapter = Math.round(scrollS());
    root.classList.remove('is-3d', 'cutting', 'lw-pending');
    root.classList.add('no-3d');
    window.scrollTo({ top: anchors()[chapter] ?? 0, behavior: 'auto' });
    shown = -1;
    paintNav(scrollS());
  }
  async function start(): Promise<void> {
    const canvas = root.querySelector<HTMLCanvasElement>('#lw-canvas');
    const ar = root.querySelector<HTMLElement>('#lw-ar');
    const hud = root.querySelector<HTMLElement>('#lw-hud');
    const lbTop = root.querySelector<HTMLElement>('.lw-lb-top');
    const lbBottom = root.querySelector<HTMLElement>('.lw-lb-bottom');
    const tc = root.querySelector<HTMLElement>('#lw-tc');
    const scrim = root.querySelector<HTMLElement>('.lw-scrim');
    const after = root.querySelector<HTMLElement>('.lw-after');
    if (!canvas || !ar || !hud || !lbTop || !lbBottom || !tc || !scrim || !after)
      return setStatic();
    let copy: SceneCopy;
    try {
      copy = JSON.parse(root.dataset.scene ?? '') as SceneCopy;
    } catch {
      return setStatic();
    }
    // The layout of the journey (tall steps, no stills) has to be in place before the scene reads
    // the scroll, so the switch happens first and is undone if the scene cannot start.
    const y = scrollS();
    root.classList.remove('no-3d');
    window.scrollTo({ top: anchors()[Math.round(y)] ?? 0, behavior: 'auto' });
    // Nothing is behind the text while the scene loads, so it does not get to load for ever.
    let gaveUp = false;
    const patience = setTimeout(() => {
      gaveUp = true;
      setStatic();
    }, START_TIMEOUT_MS);
    try {
      const { createWorld } = await import('./world.ts');
      const made = await createWorld(canvas, {
        ar,
        hud,
        lbTop,
        lbBottom,
        tc,
        scrim,
        reading: () =>
          [...root.querySelectorAll('.lw-step.on .lw-card, .lw-sound-on .lw-step.on .lw-mix')].map(
            (el) => el.getBoundingClientRect(),
          ),
        railNow: () => root.querySelector('.lw-rail li.now a')?.getBoundingClientRect() ?? null,
        cover: after,
        copy,
        scrollS,
        onFrame: (s) => {
          paintNav(s);
          paintCalls(s);
        },
        onSlow: setStatic,
      });
      if (gaveUp) {
        made.dispose();
        return;
      }
      world = made;
    } catch {
      if (!gaveUp) setStatic();
      return;
    } finally {
      clearTimeout(patience);
    }
    // The preference or the window may have changed while the scene was loading.
    if (!sceneAllowed()) {
      setStatic();
      return;
    }
    root.classList.add('is-3d');
    sound.scene(true);
  }

  addEventListener('pagehide', () => world?.dispose());
  for (const query of Object.values(media))
    query.addEventListener('change', () => {
      if (world && !sceneAllowed()) setStatic();
    });

  const k = ids.findIndex((id) => `#${id}` === location.hash);
  if (k > 0) window.scrollTo({ top: anchors()[k] ?? 0, behavior: 'auto' });
  root.classList.remove('lw-jump');
  paintNav(scrollS());
  // `stills` is set by the page when this script took too long: what it shows by then stays.
  if (!sceneAllowed() || root.dataset.stills !== undefined) {
    // The page may have taken the layout of the journey before the first paint: back to stills.
    if (root.classList.contains('lw-pending')) setStatic();
    return;
  }
  // Nothing is behind the text until the scene is up, so it starts at once.
  start().catch(setStatic);
}

/** The waitlist form: sent as JSON, answered in place. */
function wireWaitlist(root: HTMLElement): void {
  const form = root.querySelector<HTMLFormElement>('#lw-wait');
  const input = form?.querySelector<HTMLInputElement>('input[name="email"]');
  const button = form?.querySelector<HTMLButtonElement>('button[type="submit"]');
  const status = form?.querySelector<HTMLElement>('.lw-status');
  if (!form || !input || !button || !status) return;
  const copy = form.dataset;
  const label = button.textContent ?? '';
  const messages: Record<JoinOutcome, string | undefined> = {
    sent: copy.sent,
    invalid: copy.invalid,
    unverified: copy.unverified,
    rate_limited: copy.rateLimited,
    unavailable: copy.unavailable,
  };

  function show(outcome: JoinOutcome): void {
    status?.replaceChildren();
    if (!status) return;
    status.dataset.state = outcome;
    if (outcome === 'sent' && copy.sentTitle) {
      const title = document.createElement('strong');
      title.textContent = copy.sentTitle;
      status.append(title);
    }
    status.append(messages[outcome] ?? '');
    if (outcome === 'invalid') input?.setAttribute('aria-invalid', 'true');
    else input?.removeAttribute('aria-invalid');
  }

  // Turnstile, when the instance has a key: loaded when the form is first used, not with the page.
  const holder = form.querySelector<HTMLElement>('.lw-turnstile');
  let turnstile: TurnstileHandle | null = null;
  const check = (): TurnstileHandle | null => {
    if (!copy.sitekey || !holder) return null;
    turnstile ??= mountTurnstile(holder, {
      siteKey: copy.sitekey,
      language: document.documentElement.lang || 'en',
      theme: 'dark',
    });
    return turnstile;
  };
  form.addEventListener('focusin', check, { once: true });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (button.disabled) return;
    const email = input.value.trim();
    if (!email || !input.validity.valid) {
      show('invalid');
      input.focus();
      return;
    }
    button.disabled = true;
    button.textContent = copy.sending ?? label;
    let outcome: JoinOutcome = 'unavailable';
    const widget = check();
    const token = widget ? await widget.token() : null;
    if (widget && !token) {
      outcome = 'unverified';
    } else {
      try {
        const response = await fetch(form.action, {
          method: 'POST',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify({ email, ...(token ? { turnstile: token } : {}) }),
        });
        const body: unknown = await response.json().catch(() => null);
        const sent = (body as { outcome?: unknown } | null)?.outcome;
        if (isJoinOutcome(sent)) outcome = sent;
      } catch {
        outcome = 'unavailable';
      }
      widget?.reset();
    }
    button.textContent = label;
    button.disabled = false;
    show(outcome);
    if (outcome === 'sent') {
      input.value = '';
      form.querySelector<HTMLElement>('.lw-row')?.setAttribute('hidden', '');
      form.querySelector('label')?.setAttribute('hidden', '');
    }
  });
}
