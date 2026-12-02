// SPDX-License-Identifier: AGPL-3.0-or-later
// Landing · sound: the page side. Nothing is fetched and nothing plays until the person asks: the
// audio element is made on the first request, never before.
//   With the scene: a switch in the menu. On, the piece fades in on entering the chapter and out on
//   leaving it, and a strip under the text shows what is playing.
//   Over stills (phone, reduced motion, no WebGL): no switch; a button in the chapter plays the
//   piece once and stops it.
import { clock, fadeAt, headAt, MIX, mixFile, SOUND_CHAPTER, SOUND_KEY } from './sound.ts';

const FADE_IN_MS = 600;
const FADE_OUT_MS = 800;

export type Sound = {
  /** The chapter on screen changed. */
  chapter(k: number): void;
  /** The scene came up (true) or the page went back to its stills (false). */
  scene(on: boolean): void;
};

const silent: Sound = { chapter: () => undefined, scene: () => undefined };

function remembered(): boolean {
  try {
    return localStorage.getItem(SOUND_KEY) === '1';
  } catch {
    return false;
  }
}
function remember(on: boolean): void {
  try {
    if (on) localStorage.setItem(SOUND_KEY, '1');
    else localStorage.removeItem(SOUND_KEY);
  } catch {
    // Private mode or storage turned off: the choice lasts for this visit.
  }
}

export function wireSound(root: HTMLElement): Sound {
  const box = root.querySelector<HTMLElement>('#lw-mix');
  const stem = box?.dataset.audio;
  const toggle = root.querySelector<HTMLButtonElement>('#lw-sound');
  const listen = box?.querySelector<HTMLButtonElement>('#lw-listen');
  const listenLabel = listen?.querySelector<HTMLElement>('.lw-listen-label');
  const time = box?.querySelector<HTMLElement>('#lw-mix-time');
  if (!box || !stem || !toggle || !listen || !listenLabel) return silent;

  let audio: HTMLAudioElement | null = null;
  let scene = false;
  let on = false;
  let chapter = -1;
  let fade = 0;
  let ticking = 0;
  /** Fading out towards a pause. */
  let leaving = false;

  function paintHead(): void {
    const seconds = audio?.currentTime ?? 0;
    box?.style.setProperty('--lw-head', headAt(seconds).toFixed(4));
    if (time) time.textContent = `${clock(seconds)} / ${clock(MIX.duration)}`;
  }
  function tick(): void {
    paintHead();
    ticking = audio && !audio.paused ? requestAnimationFrame(tick) : 0;
  }
  function paintState(): void {
    const playing = audio !== null && !audio.paused;
    root.classList.toggle('lw-sound-on', scene && on);
    root.classList.toggle('lw-playing', playing);
    toggle?.setAttribute('aria-label', (on ? toggle.dataset.turnOff : toggle.dataset.turnOn) ?? '');
    const stills = !scene && playing;
    if (listenLabel)
      listenLabel.textContent = (stills ? listen?.dataset.stop : listen?.dataset.listen) ?? '';
    if (playing && !ticking) ticking = requestAnimationFrame(tick);
    if (!playing) paintHead();
  }

  function player(): HTMLAudioElement {
    if (audio) return audio;
    const made = new Audio();
    made.preload = 'auto';
    made.src = mixFile(stem ?? '', made.canPlayType('audio/ogg; codecs="opus"') !== '');
    for (const type of ['play', 'pause', 'ended'] as const) made.addEventListener(type, paintState);
    // A file that cannot be had leaves the page as it was: silent, the switch off.
    made.addEventListener('error', () => {
      on = false;
      paintState();
    });
    audio = made;
    return made;
  }

  function ramp(to: number, length: number, then?: () => void): void {
    const el = audio;
    if (!el) return;
    cancelAnimationFrame(fade);
    const from = el.volume;
    const began = performance.now();
    const step = (now: number): void => {
      el.volume = fadeAt(from, to, now - began, length);
      if (now - began < length) fade = requestAnimationFrame(step);
      else then?.();
    };
    fade = requestAnimationFrame(step);
  }

  /**
   * From the top, at full volume or silent and ready to fade in. `refused`: the browser will not
   * play without a gesture. `dropped`: it was stopped, or the file failed, before it started.
   */
  async function play(silentStart: boolean): Promise<'playing' | 'refused' | 'dropped'> {
    const el = player();
    cancelAnimationFrame(fade);
    leaving = false;
    el.currentTime = 0;
    el.volume = silentStart ? 0 : 1;
    try {
      await el.play();
    } catch (error) {
      return error instanceof DOMException && error.name === 'NotAllowedError'
        ? 'refused'
        : 'dropped';
    }
    return 'playing';
  }
  function stop(fadeOut: boolean): void {
    const el = audio;
    if (!el || el.paused) return;
    if (fadeOut) {
      leaving = true;
      ramp(0, FADE_OUT_MS, () => {
        leaving = false;
        el.pause();
      });
    } else {
      cancelAnimationFrame(fade);
      leaving = false;
      el.pause();
    }
  }

  /** With the scene, the piece follows the chapter. A refused start turns the switch off: the
      next thing to start it is the person's own click on it. */
  async function follow(): Promise<void> {
    if (!scene) return;
    if (!on || chapter !== SOUND_CHAPTER) return stop(true);
    if (audio && !audio.paused) {
      // Back in the chapter before the fade out ended: the piece comes back up where it was.
      if (leaving) {
        leaving = false;
        ramp(1, FADE_IN_MS);
      }
      return;
    }
    const started = await play(true);
    if (started === 'refused') {
      on = false;
      paintState();
      return;
    }
    if (started !== 'playing') return;
    // The file may have taken a while: the person may have left the chapter or switched off.
    if (!scene || !on || chapter !== SOUND_CHAPTER) return stop(false);
    ramp(1, FADE_IN_MS);
  }

  toggle.addEventListener('click', () => {
    on = !on;
    remember(on);
    paintState();
    void follow();
  });
  listen.addEventListener('click', () => {
    if (audio && !audio.paused) stop(false);
    else void play(false);
  });
  addEventListener('pagehide', () => audio?.pause());

  paintState();
  return {
    chapter(k) {
      if (k === chapter) return;
      chapter = k;
      void follow();
    },
    scene(up) {
      if (up === scene) return;
      stop(false);
      scene = up;
      on = up && remembered();
      paintState();
      void follow();
    },
  };
}
