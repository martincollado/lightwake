// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The popup (E94, four states): save the page, save an image or save a selection; connect; pick
// where. It is only a view: tokens and uploads belong to the background worker.

import '@fontsource/space-grotesk/latin-600.css';
import '@fontsource/dm-sans/latin-400.css';
import '@fontsource/dm-sans/latin-500.css';
import '@fontsource/jetbrains-mono/latin-400.css';
import '@fontsource/jetbrains-mono/latin-500.css';
import './style.css';

import { browser } from 'wxt/browser';
import {
  type CaptureResult,
  payloadFingerprint,
  type TargetProject,
  type TargetShot,
} from '../../src/lib/api';
import { localStore, sessionStore } from '../../src/lib/area';
import { DEFAULT_INSTANCE, LIMITS } from '../../src/lib/config';
import { oauthErrorCode } from '../../src/lib/errors';
import { detectLocale, fmt, getMessages, shortcutLabel } from '../../src/lib/i18n';
import { blobToDataUrl, ImageError, loadImage } from '../../src/lib/image';
import { initials } from '../../src/lib/initials';
import { instanceHost, normalizeInstance, originPattern } from '../../src/lib/instance';
import type { ErrorCode, Status } from '../../src/lib/messages';
import { type PageInfo, readImageInPage, readPage } from '../../src/lib/pageInfo';
import { visibleProjects } from '../../src/lib/picker';
import { type Destination, INBOX, KEYS, type Pending, type Settings } from '../../src/lib/store';
import { h, icon } from './dom';
import { ICONS } from './icons';
import { RpcError, send } from './rpc';

const locale = detectLocale(browser.i18n.getUILanguage());
const m = getMessages(locale);
const local = localStore();
const session = sessionStore();
const root = document.getElementById('app') as HTMLElement;
document.documentElement.lang = locale;

type Mode = 'page' | 'image' | 'selection';
type View = 'loading' | 'connect' | 'form' | 'saved' | 'picker';

interface State {
  view: View;
  status: Status | null;
  error: ErrorCode | null;
  errorSeconds: number | null;
  tab: { id: number | null; url: string; title: string; supported: boolean };
  info: PageInfo;
  pending: Pending | null;
  mode: Mode;
  /** The image to upload, with where it came from. */
  image: { blob: Blob; url: string; from: 'page' | 'screenshot' } | null;
  imageState: 'idle' | 'loading' | 'ready' | 'unreadable';
  destination: Destination;
  /** Display name of the destination, e.g. `Faro de invierno · plano 2.3`. */
  destinationLabel: string;
  note: string;
  saving: boolean;
  idempotency: { key: string; fingerprint: string } | null;
  result: CaptureResult | null;
  undoing: boolean;
  /** The page's preview image (og:image), uploaded with the link when it can be read. */
  pageImage: Blob | null;
  accountName: string | null;
  menuOpen: boolean;
  editingInstance: boolean;
  connecting: boolean;
  instanceInvalid: boolean;
}

const state: State = {
  view: 'loading',
  status: null,
  error: null,
  errorSeconds: null,
  tab: { id: null, url: '', title: '', supported: false },
  info: { selection: '', image: null, author: null },
  pending: null,
  mode: 'page',
  image: null,
  imageState: 'idle',
  destination: INBOX,
  destinationLabel: m.destination.inbox,
  note: '',
  saving: false,
  idempotency: null,
  result: null,
  undoing: false,
  pageImage: null,
  accountName: null,
  menuOpen: false,
  editingInstance: false,
  connecting: false,
  instanceInvalid: false,
};

// ── Helpers ─────────────────────────────────────────────────────────────────────────────────────

function errorText(code: ErrorCode, seconds: number | null = null): string {
  if (code === 'rate_limited') {
    return seconds === null ? m.errors.rate_limited_now : fmt(m.errors.rate_limited, { seconds });
  }
  return m.errors[code];
}

function setError(error: unknown): void {
  if (error instanceof RpcError) {
    state.error = error.code;
    state.errorSeconds = error.retryAfter ?? null;
  } else if (error instanceof ImageError) {
    state.error = error.code === 'too_large' ? 'too_large' : 'invalid';
    state.errorSeconds = null;
  } else {
    state.error = 'unknown';
    state.errorSeconds = null;
  }
  if (state.error === 'not_connected') state.view = 'connect';
}

/** A project's kind is a domain enum (`video`, `photo`): it is shown translated, or not at all. */
function kindLabel(kind: string): string | null {
  return (m.kinds as Record<string, string>)[kind] ?? null;
}

function describeDestination(d: Destination): string {
  if (d.kind === 'inbox') return m.destination.inbox;
  const project = d.projectTitle ?? '';
  if (d.kind === 'shot' && d.shotCode) {
    return `${project} · ${fmt(m.destination.shot, { code: d.shotCode })}`;
  }
  return project;
}

async function saveSettings(patch: Partial<Settings>): Promise<void> {
  const current = (await local.get<Settings>(KEYS.settings)) ?? {
    instance: DEFAULT_INSTANCE,
    lastDestination: INBOX,
  };
  await local.set(KEYS.settings, { ...current, ...patch });
}

function isHttp(url: string): boolean {
  return /^https?:\/\//i.test(url);
}

// ── Loading the context ─────────────────────────────────────────────────────────────────────────

async function init(): Promise<void> {
  const [status, settings, pending, [tab]] = await Promise.all([
    send({ type: 'status' }),
    local.get<Settings>(KEYS.settings),
    send({ type: 'take-pending' }),
    browser.tabs.query({ active: true, currentWindow: true }),
  ]);
  state.status = status;
  state.pending = pending;
  state.destination = settings?.lastDestination ?? INBOX;
  state.destinationLabel = describeDestination(state.destination);
  state.tab = {
    id: tab?.id ?? null,
    url: pending?.pageUrl ?? tab?.url ?? '',
    title: pending?.title ?? tab?.title ?? '',
    supported: isHttp(pending?.pageUrl ?? tab?.url ?? ''),
  };
  if (status.authResult && !status.authResult.ok && status.authResult.error) {
    state.error = oauthErrorCode(status.authResult.error);
  }
  if (!status.connected) {
    state.view = 'connect';
    render();
    return;
  }
  state.view = 'form';
  state.accountName = settings?.accountName ?? null;
  void loadAccount();
  await readTab();
  pageImageLoad = loadPageImage(state.info.image);
  if (pending?.kind === 'image') {
    state.mode = 'image';
    void useContextImage(pending.srcUrl);
  } else if (pending?.kind === 'selection') {
    state.mode = 'selection';
    state.info.selection = pending.selection ?? state.info.selection;
  }
  render();
}

/** The name behind the initials; kept in the settings so the next window shows it at once. */
async function loadAccount(): Promise<void> {
  try {
    const me = await send({ type: 'me' });
    state.accountName = me.name;
    await saveSettings({ accountName: me.name });
    render();
  } catch {
    // Not worth an error: the button falls back to the person icon.
  }
}

/** How long Save waits for the page's preview image before saving the link alone. */
const PAGE_IMAGE_WAIT_MS = 4000;

/** Resolves once the page's preview image is read (or known unreadable): Save waits for it. */
let pageImageLoad: Promise<void> = Promise.resolve();

/**
 * The page's own preview image, uploaded with the link (ADR-044: the server never fetches it).
 * First from the extension, which works when the image host allows it (CORS) or the person granted
 * that host; then from inside the page, which works for an image on the site's own origin. When
 * neither can read it the page is saved as a link, as before: no prompt, no error.
 */
async function loadPageImage(src: string | null): Promise<void> {
  if (!src || !isHttp(src)) return;
  try {
    state.pageImage = await loadImage(src);
    return;
  } catch {
    // try from the page
  }
  if (state.tab.id === null) return;
  try {
    const [injected] = await browser.scripting.executeScript({
      target: { tabId: state.tab.id },
      func: readImageInPage,
      args: [src, LIMITS.imageBytes],
    });
    const dataUrl = injected?.result as string | null | undefined;
    if (dataUrl) state.pageImage = await loadImage(dataUrl);
  } catch {
    state.pageImage = null;
  }
}

async function readTab(): Promise<void> {
  if (!state.tab.supported || state.tab.id === null) return;
  try {
    const [injected] = await browser.scripting.executeScript({
      target: { tabId: state.tab.id },
      func: readPage,
    });
    if (injected?.result) state.info = injected.result as PageInfo;
  } catch {
    // A page the browser does not let extensions read (a store page, a PDF viewer): the link and
    // title from the tab still work.
  }
}

async function useContextImage(src: string | null): Promise<void> {
  if (!src) return;
  state.imageState = 'loading';
  render();
  try {
    const blob = await loadImage(src);
    setImage(blob, 'page');
  } catch (error) {
    state.imageState = 'unreadable';
    state.image = null;
    if (error instanceof ImageError && error.code === 'too_large') setError(error);
  }
  render();
}

function setImage(blob: Blob, from: 'page' | 'screenshot'): void {
  if (state.image) URL.revokeObjectURL(state.image.url);
  state.image = { blob, url: URL.createObjectURL(blob), from };
  state.imageState = 'ready';
  state.error = null;
}

async function takeScreenshot(): Promise<void> {
  state.imageState = 'loading';
  state.error = null;
  render();
  try {
    const dataUrl = await send({ type: 'screenshot' });
    const response = await fetch(dataUrl);
    setImage(await response.blob(), 'screenshot');
  } catch {
    state.imageState = 'unreadable';
    state.image = null;
  }
  render();
}

/** Asks for the image host's permission (a click is the gesture it needs), then reads it again. */
async function allowImageHost(src: string): Promise<void> {
  const pattern = originPattern(src);
  const granted = await browser.permissions.request({ origins: [pattern] });
  if (granted) await useContextImage(src);
}

function selectMode(mode: Mode): void {
  state.mode = mode;
  state.error = null;
  if (mode === 'image' && !state.image && state.imageState === 'idle') void takeScreenshot();
  render();
}

// ── Saving ──────────────────────────────────────────────────────────────────────────────────────

function currentPayload() {
  const withUrl = { url: state.tab.url, title: state.tab.title, note: state.note };
  return {
    url: withUrl.url || null,
    title: withUrl.title || null,
    note: withUrl.note || null,
    selection: state.mode === 'selection' ? state.info.selection : null,
    image:
      state.mode === 'image'
        ? (state.image?.blob ?? null)
        : state.mode === 'page'
          ? state.pageImage
          : null,
    projectId: state.destination.projectId,
    shotId: state.destination.shotId,
  };
}

function canSave(): boolean {
  if (state.saving || !state.tab.supported) return false;
  if (state.mode === 'image') return state.imageState === 'ready' && state.image !== null;
  if (state.mode === 'selection') return state.info.selection.length > 0;
  return true;
}

async function save(): Promise<void> {
  if (!canSave()) return;
  state.saving = true;
  render();
  // The preview image is part of the payload (and of its idempotency fingerprint): decide first,
  // but never wait long on another site's server: past the limit the page goes as a link.
  if (state.mode === 'page') {
    await Promise.race([
      pageImageLoad,
      new Promise((resolve) => setTimeout(resolve, PAGE_IMAGE_WAIT_MS)),
    ]);
  }
  const payload = currentPayload();
  const fingerprint = payloadFingerprint(payload);
  // One key per distinct payload: pressing Save again after a network error repeats it safely.
  if (state.idempotency?.fingerprint !== fingerprint) {
    state.idempotency = { key: crypto.randomUUID(), fingerprint };
  }
  state.saving = true;
  state.error = null;
  render();
  try {
    const result = await send({
      type: 'capture',
      input: {
        url: payload.url,
        title: payload.title,
        note: payload.note,
        selection: payload.selection,
        imageDataUrl: payload.image ? await blobToDataUrl(payload.image) : null,
        projectId: payload.projectId,
        shotId: payload.shotId,
        idempotencyKey: state.idempotency.key,
      },
    });
    state.result = result;
    state.view = 'saved';
    await saveSettings({ lastDestination: state.destination });
  } catch (error) {
    setError(error);
  } finally {
    state.saving = false;
  }
  render();
}

/** «Deshacer»: takes the capture back and returns to the form, to save it again elsewhere. */
async function undo(): Promise<void> {
  const r = state.result;
  if (r?.outcome !== 'created' || state.undoing) return;
  state.undoing = true;
  state.error = null;
  render();
  try {
    await send({ type: 'undo', referenceId: r.reference.id });
    state.result = null;
    // the old key now answers 410 (its reference is gone): saving again is a new capture
    state.idempotency = null;
    state.view = 'form';
  } catch (error) {
    setError(error);
  } finally {
    state.undoing = false;
  }
  render();
}

// ── Connecting ──────────────────────────────────────────────────────────────────────────────────

function connect(instanceInput: string): void {
  const instance = normalizeInstance(instanceInput);
  if (!instance) {
    state.instanceInvalid = true;
    render();
    return;
  }
  state.error = null;
  state.instanceInvalid = false;
  // Both calls happen in the click handler, before any await: the permission prompt needs the
  // gesture (strictly so in Firefox), and the prompt can close this popup, in which case the
  // background worker starts the sign-in from the intent when the permission lands.
  const origins = [originPattern(instance), originPattern(browser.identity.getRedirectURL())];
  void session.set(KEYS.connectIntent, { instance, at: Date.now() });
  const request = browser.permissions.request({ origins });
  void (async () => {
    state.connecting = true;
    render();
    try {
      if (!(await request)) {
        await session.remove(KEYS.connectIntent);
        state.error = 'permission';
        return;
      }
      await saveSettings({ instance });
      await send({ type: 'connect', instance });
      // Discovery or registration may have failed after the permission was granted (possibly
      // started from the background): say so instead of closing on a tab that never opened.
      const after = await send({ type: 'status' });
      if (after.authResult && !after.authResult.ok && after.authResult.error) {
        state.error = oauthErrorCode(after.authResult.error);
        return;
      }
      window.close();
    } catch (error) {
      setError(error);
    } finally {
      state.connecting = false;
      render();
    }
  })();
}

async function disconnect(): Promise<void> {
  await send({ type: 'disconnect' });
  state.status = {
    connected: false,
    instance: state.status?.instance ?? DEFAULT_INSTANCE,
    authResult: null,
  };
  state.menuOpen = false;
  state.accountName = null;
  await saveSettings({ accountName: null });
  state.view = 'connect';
  render();
}

// ── Views ───────────────────────────────────────────────────────────────────────────────────────

function header(): HTMLElement {
  const connected = state.status?.connected === true && state.view !== 'connect';
  return h(
    'header',
    { class: 'bar' },
    h('span', { class: 'wordmark' }, 'Lightwake'),
    connected
      ? h(
          'button',
          {
            class: 'avatar',
            type: 'button',
            'aria-label': state.accountName
              ? fmt(m.account.menuOf, { name: state.accountName })
              : m.account.menu,
            'aria-expanded': String(state.menuOpen),
            onclick: () => {
              state.menuOpen = !state.menuOpen;
              render();
            },
          },
          state.accountName
            ? initials(state.accountName, locale) || icon(ICONS.user)
            : icon(ICONS.user),
        )
      : null,
  );
}

function accountMenu(): HTMLElement | null {
  if (!state.menuOpen || !state.status) return null;
  return h(
    'div',
    { class: 'menu', role: 'menu' },
    h(
      'p',
      { class: 'meta' },
      fmt(m.account.connectedTo, { host: instanceHost(state.status.instance) }),
    ),
    h(
      'button',
      {
        class: 'btn btn-quiet',
        type: 'button',
        role: 'menuitem',
        onclick: () => void disconnect(),
      },
      m.account.disconnect,
    ),
  );
}

function errorBanner(): HTMLElement | null {
  if (state.instanceInvalid) {
    return h('p', { class: 'error', role: 'alert' }, m.connect.instanceInvalid);
  }
  if (!state.error) return null;
  return h('p', { class: 'error', role: 'alert' }, errorText(state.error, state.errorSeconds));
}

function tabs(): HTMLElement {
  const items: { mode: Mode; label: string; enabled: boolean }[] = [
    { mode: 'page', label: m.tabs.page, enabled: state.tab.supported },
    { mode: 'image', label: m.tabs.image, enabled: state.tab.supported },
    { mode: 'selection', label: m.tabs.selection, enabled: state.info.selection.length > 0 },
  ];
  return h(
    'div',
    { class: 'tabs', role: 'tablist', 'aria-label': m.tabs.label },
    ...items.map((item) =>
      h(
        'button',
        {
          class: 'tab',
          type: 'button',
          role: 'tab',
          'aria-selected': String(state.mode === item.mode),
          'aria-disabled': item.enabled ? undefined : 'true',
          disabled: !item.enabled,
          onclick: () => selectMode(item.mode),
        },
        item.label,
      ),
    ),
  );
}

function preview(): HTMLElement {
  if (state.mode === 'selection') {
    return h('blockquote', { class: 'quote' }, state.info.selection.slice(0, 400));
  }
  if (state.mode === 'image') return imagePreview();
  const host = state.tab.url ? new URL(state.tab.url).hostname.replace(/^www\./, '') : '';
  return h(
    'div',
    { class: 'card' },
    thumbnail(state.info.image),
    h(
      'div',
      { class: 'card-text' },
      h('p', { class: 'card-title' }, state.tab.title || state.tab.url),
      h('p', { class: 'meta' }, [host, state.info.author].filter(Boolean).join(' · ')),
    ),
  );
}

function thumbnail(src: string | null): HTMLElement {
  if (!src || !isHttp(src)) return h('div', { class: 'thumb thumb-empty' }, icon(ICONS.image));
  const img = h('img', { class: 'thumb', alt: '', src, referrerpolicy: 'no-referrer' });
  img.addEventListener('error', () =>
    img.replaceWith(h('div', { class: 'thumb thumb-empty' }, icon(ICONS.image))),
  );
  return img;
}

function imagePreview(): HTMLElement {
  const src = state.pending?.kind === 'image' ? state.pending.srcUrl : null;
  const body: (HTMLElement | null)[] = [];
  if (state.imageState === 'loading') {
    body.push(h('p', { class: 'meta' }, m.page.capturing));
  } else if (state.image) {
    body.push(
      h('img', { class: 'shot', alt: '', src: state.image.url }),
      h(
        'p',
        { class: 'meta' },
        state.image.from === 'screenshot' ? m.page.screenshot : m.page.imageFromPage,
      ),
    );
  } else {
    body.push(h('p', { class: 'meta' }, m.page.noPreview));
  }
  if (state.imageState === 'unreadable') {
    body.push(h('p', { class: 'error', role: 'alert' }, m.errors.image_unreadable));
    if (src && isHttp(src)) {
      body.push(
        h(
          'button',
          { class: 'btn btn-line', type: 'button', onclick: () => void allowImageHost(src) },
          fmt(m.page.allowImageHost, { host: new URL(src).host }),
        ),
      );
    }
  }
  if (state.pending?.kind === 'image' && state.image?.from !== 'screenshot') {
    body.push(
      h(
        'button',
        { class: 'btn btn-quiet', type: 'button', onclick: () => void takeScreenshot() },
        m.page.screenshotInstead,
      ),
    );
  }
  return h('div', { class: 'image-box' }, ...body);
}

function formView(): HTMLElement {
  if (!state.tab.supported) {
    return h('main', { class: 'body' }, tabs(), h('p', { class: 'meta pad' }, m.page.unsupported));
  }
  const note = h('input', {
    class: 'field',
    id: 'note',
    type: 'text',
    placeholder: m.form.notePlaceholder,
    maxlength: '5000',
    value: state.note,
    autocomplete: 'off',
  }) as HTMLInputElement;
  note.value = state.note;
  note.addEventListener('input', () => {
    state.note = note.value;
  });
  const saveButton = h(
    'button',
    { class: 'btn btn-primary', type: 'button', disabled: !canSave(), onclick: () => void save() },
    icon(ICONS.bookmark),
    state.saving ? m.form.saving : m.form.save,
  );
  return h(
    'main',
    { class: 'body' },
    tabs(),
    preview(),
    h('label', { class: 'label', for: 'dest' }, m.form.where),
    h(
      'button',
      {
        class: 'select',
        id: 'dest',
        type: 'button',
        'aria-label': `${m.form.where}: ${state.destinationLabel}. ${m.form.changeDestination}`,
        onclick: () => void openPicker(),
      },
      icon(state.destination.kind === 'shot' ? ICONS.folder : ICONS.folder),
      h('span', { class: 'select-text' }, state.destinationLabel),
      icon(ICONS.updown),
    ),
    h('label', { class: 'label', for: 'note' }, m.form.note),
    note,
    errorBanner(),
    h(
      'div',
      { class: 'actions' },
      h(
        'span',
        { class: 'hint' },
        fmt(m.form.shortcut, { keys: shortcutLabel(navigator.platform, locale) }),
      ),
      saveButton,
    ),
  );
}

function savedView(): HTMLElement {
  const r = state.result;
  const d = r?.destination;
  const projectTitle = state.destination.projectTitle ?? '';
  let title: string = m.saved.inInbox;
  if (r?.outcome === 'existing') title = m.saved.existing;
  else if (d?.kind === 'shot' && state.destination.shotCode) {
    title = fmt(m.saved.inShot, { code: state.destination.shotCode });
  } else if (d?.kind === 'project') title = fmt(m.saved.inProject, { project: projectTitle });
  const where =
    d?.kind === 'inbox' || r?.rerouted
      ? m.saved.seeInInbox
      : fmt(m.saved.seeInProject, { project: projectTitle });
  const review = r && r.needs_review.length > 0 ? m.saved.review : '';
  const instance = state.status?.instance ?? DEFAULT_INSTANCE;
  return h(
    'main',
    { class: 'body centered' },
    h('div', { class: 'badge-ok' }, icon(ICONS.check)),
    h('h1', { class: 'title' }, title),
    h(
      'p',
      { class: 'text' },
      [r?.rerouted ? m.saved.rerouted : '', where, review].filter(Boolean).join(' '),
    ),
    h(
      'div',
      { class: 'row' },
      h(
        'button',
        {
          class: 'btn btn-line',
          type: 'button',
          onclick: () => {
            void browser.tabs.create({ url: `${instance}/referencias` });
            window.close();
          },
        },
        icon(ICONS.open),
        m.saved.open,
      ),
      r?.outcome === 'created'
        ? h(
            'button',
            {
              class: 'btn btn-quiet',
              type: 'button',
              disabled: state.undoing,
              onclick: () => void undo(),
            },
            state.undoing ? m.saved.undoing : m.saved.undo,
          )
        : h(
            'button',
            { class: 'btn btn-quiet', type: 'button', onclick: () => window.close() },
            m.saved.close,
          ),
    ),
    errorBanner(),
  );
}

function connectView(): HTMLElement {
  const instance = state.status?.instance ?? DEFAULT_INSTANCE;
  const input = h('input', {
    class: 'field',
    id: 'instance',
    type: 'text',
    inputmode: 'url',
    autocomplete: 'off',
    spellcheck: 'false',
    'aria-label': m.connect.instance,
  }) as HTMLInputElement;
  input.value = instance;
  return h(
    'main',
    { class: 'body centered' },
    h('h1', { class: 'title' }, m.connect.title),
    h('p', { class: 'text' }, m.connect.body),
    errorBanner(),
    state.editingInstance
      ? h(
          'div',
          { class: 'instance-edit' },
          input,
          h(
            'div',
            { class: 'row' },
            h(
              'button',
              {
                class: 'btn btn-primary',
                type: 'button',
                onclick: () => {
                  if (normalizeInstance(input.value)) {
                    if (state.status)
                      state.status.instance = normalizeInstance(input.value) as string;
                    state.editingInstance = false;
                    state.instanceInvalid = false;
                  } else {
                    state.instanceInvalid = true;
                  }
                  render();
                },
              },
              m.connect.use,
            ),
            h(
              'button',
              {
                class: 'btn btn-quiet',
                type: 'button',
                onclick: () => {
                  state.editingInstance = false;
                  state.error = null;
                  render();
                },
              },
              m.connect.cancel,
            ),
          ),
        )
      : h(
          'div',
          { class: 'column' },
          h(
            'button',
            {
              class: 'btn btn-primary',
              type: 'button',
              disabled: state.connecting,
              onclick: () => connect(instance),
            },
            icon(ICONS.plug),
            state.connecting ? m.connect.connecting : m.connect.button,
          ),
          h(
            'button',
            {
              class: 'link',
              type: 'button',
              title: m.connect.change,
              'aria-label': `${m.connect.change}: ${instanceHost(instance)}`,
              onclick: () => {
                state.editingInstance = true;
                render();
              },
            },
            instanceHost(instance),
          ),
        ),
  );
}

// ── Picker ──────────────────────────────────────────────────────────────────────────────────────

const picker = {
  projects: [] as TargetProject[],
  shots: {} as Record<string, TargetShot[]>,
  expanded: null as string | null,
  query: '',
  loading: false,
  shotsLoading: null as string | null,
};

async function openPicker(): Promise<void> {
  state.view = 'picker';
  state.error = null;
  picker.query = '';
  picker.expanded = state.destination.projectId;
  picker.loading = picker.projects.length === 0;
  render();
  try {
    const targets = await send({ type: 'targets' });
    picker.projects = targets.projects;
    if (picker.expanded) await loadShots(picker.expanded);
  } catch (error) {
    setError(error);
  }
  picker.loading = false;
  render();
}

async function loadShots(projectId: string): Promise<void> {
  if (picker.shots[projectId]) return;
  picker.shotsLoading = projectId;
  try {
    picker.shots[projectId] = (await send({ type: 'targets', projectId })).shots;
  } catch (error) {
    setError(error);
  } finally {
    picker.shotsLoading = null;
  }
}

function choose(d: Destination): void {
  state.destination = d;
  state.destinationLabel = describeDestination(d);
  state.view = 'form';
  state.error = null;
  render();
}

function row(
  glyph: string,
  title: string,
  meta: string | null,
  options: { selected?: boolean; nested?: boolean; onclick: () => void; expanded?: boolean },
): HTMLElement {
  return h(
    'li',
    {},
    h(
      'button',
      {
        class: `row-item${options.selected ? ' selected' : ''}${options.nested ? ' nested' : ''}`,
        type: 'button',
        'aria-current': options.selected ? 'true' : undefined,
        'aria-expanded': options.expanded === undefined ? undefined : String(options.expanded),
        onclick: options.onclick,
      },
      icon(glyph),
      h(
        'span',
        { class: 'row-text' },
        h('span', { class: 'row-title' }, title),
        meta ? h('span', { class: 'meta upper' }, meta) : null,
      ),
      options.selected ? icon(ICONS.check) : null,
    ),
  );
}

function pickerList(): HTMLElement {
  const list = h('ul', { class: 'list' });
  list.append(
    row(ICONS.inbox, m.destination.inbox, m.destination.inboxMeta, {
      selected: state.destination.kind === 'inbox',
      onclick: () => choose(INBOX),
    }),
  );
  if (picker.loading) {
    list.append(h('li', { class: 'meta pad' }, m.destination.loading));
    return list;
  }
  const shown = visibleProjects(picker.projects, picker.shots, picker.expanded, picker.query);
  if (shown.length === 0 && picker.query) {
    list.append(h('li', { class: 'meta pad' }, m.destination.none));
    return list;
  }
  if (shown.length > 0) list.append(h('li', { class: 'label section' }, m.destination.recents));
  for (const { project, shots } of shown) {
    const open = shots !== null;
    list.append(
      row(ICONS.folder, project.title, kindLabel(project.kind), {
        expanded: open,
        selected:
          state.destination.kind === 'project' &&
          state.destination.projectId === project.id &&
          !open,
        onclick: () => {
          picker.expanded = open && !picker.query ? null : project.id;
          renderPickerList();
          void loadShots(project.id).then(renderPickerList);
        },
      }),
    );
    if (!open) continue;
    if (picker.shotsLoading === project.id && shots.length === 0) {
      list.append(h('li', { class: 'meta pad nested' }, m.destination.shotsLoading));
    }
    const projectDestination: Destination = {
      kind: 'project',
      projectId: project.id,
      projectTitle: project.title,
      shotId: null,
      shotCode: null,
    };
    list.append(
      row(ICONS.folder, m.destination.wholeProject, null, {
        nested: true,
        selected:
          state.destination.kind === 'project' && state.destination.projectId === project.id,
        onclick: () => choose(projectDestination),
      }),
    );
    for (const shot of shots) {
      list.append(
        row(ICONS.shot, `${shot.code} · ${shot.label || shot.part}`, null, {
          nested: true,
          selected: state.destination.shotId === shot.id,
          onclick: () =>
            choose({
              kind: 'shot',
              projectId: project.id,
              projectTitle: project.title,
              shotId: shot.id,
              shotCode: shot.code,
            }),
        }),
      );
    }
  }
  return list;
}

function renderPickerList(): void {
  const current = document.getElementById('picker-list');
  if (current && state.view === 'picker') current.replaceChildren(pickerList());
}

function pickerView(): HTMLElement {
  const search = h('input', {
    class: 'field search',
    type: 'search',
    placeholder: m.destination.searchPlaceholder,
    'aria-label': m.destination.searchLabel,
    autocomplete: 'off',
  }) as HTMLInputElement;
  search.value = picker.query;
  search.addEventListener('input', () => {
    picker.query = search.value;
    renderPickerList();
  });
  queueMicrotask(() => search.focus());
  return h(
    'main',
    { class: 'body picker' },
    h(
      'div',
      { class: 'search-row' },
      h(
        'button',
        {
          class: 'icon-btn',
          type: 'button',
          'aria-label': m.destination.back,
          onclick: () => {
            state.view = 'form';
            render();
          },
        },
        icon(ICONS.back),
      ),
      h('div', { class: 'search-wrap' }, icon(ICONS.search), search),
    ),
    errorBanner(),
    h('div', { id: 'picker-list' }, pickerList()),
  );
}

// ── Render ──────────────────────────────────────────────────────────────────────────────────────

function render(): void {
  let body: HTMLElement;
  switch (state.view) {
    case 'loading':
      body = h('main', { class: 'body' });
      break;
    case 'connect':
      body = connectView();
      break;
    case 'saved':
      body = savedView();
      break;
    case 'picker':
      body = pickerView();
      break;
    default:
      body = formView();
  }
  const bar = state.view === 'picker' ? null : header();
  root.replaceChildren(...([bar, accountMenu(), body].filter(Boolean) as HTMLElement[]));
}

document.addEventListener('keydown', (event) => {
  const mod = event.metaKey || event.ctrlKey;
  if (mod && event.shiftKey && event.key.toLowerCase() === 's' && state.view === 'form') {
    event.preventDefault();
    void save();
  } else if (event.key === 'Escape' && state.view === 'picker') {
    state.view = 'form';
    render();
  }
});

// The sign-in tab finished while the popup was open (it is usually closed by then).
browser.runtime.onMessage.addListener((message) => {
  if (message?.type === 'auth-changed') void init();
  return false;
});

render();
init().catch((error) => {
  setError(error);
  state.view = 'connect';
  render();
});
