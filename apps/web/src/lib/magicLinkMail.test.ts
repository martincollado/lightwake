// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { MAGIC_LINK_SECONDS, magicLinkMail, mailLocale } from './magicLinkMail.ts';

const URL_ = 'https://studio.example/api/auth/magic-link/verify?token=t';

test('asks the API for the designed mail with the link, the language and the lifetime', async () => {
  const calls: unknown[] = [];
  const impl = (async (input: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(input), body: JSON.parse(String(init?.body)) });
    return Response.json({ subject: 'S', text: 'T', html: '<p>H</p>' });
  }) as typeof fetch;
  const mail = await magicLinkMail(URL_, 'en', 'ana@example.com', impl, 'http://api:8000');
  assert.deepEqual(mail, { subject: 'S', text: 'T', html: '<p>H</p>' });
  assert.deepEqual(calls, [
    {
      url: 'http://api:8000/internal/mail/magic-link',
      body: { url: URL_, locale: 'en', minutes: MAGIC_LINK_SECONDS / 60, email: 'ana@example.com' },
    },
  ]);
});

test('falls back to the plain link when the API fails or answers nonsense', async () => {
  const down = (async () => {
    throw new Error('down');
  }) as typeof fetch;
  const odd = (async () => Response.json({ nope: 1 })) as typeof fetch;
  const error = (async () => new Response('x', { status: 500 })) as typeof fetch;
  for (const impl of [down, odd, error]) {
    const mail = await magicLinkMail(URL_, 'es', 'ana@example.com', impl, 'http://api:8000');
    assert.equal(mail.html, undefined);
    assert.ok(mail.text.includes(URL_));
  }
});

test('reads the language from the cookies, then Accept-Language', () => {
  assert.equal(mailLocale(new Headers({ cookie: 'a=1; rd_lang=en' })), 'en');
  assert.equal(mailLocale(new Headers({ cookie: 'rd_lang=es; rd_lang_all=en' })), 'en');
  assert.equal(mailLocale(new Headers({ 'accept-language': 'en-GB,en;q=0.9' })), 'en');
  assert.equal(mailLocale(new Headers({ 'accept-language': 'fr-FR;q=1, en;q=0.8' })), 'en');
  assert.equal(mailLocale(new Headers({ cookie: 'rd_lang=fr', 'accept-language': 'es' })), 'es');
  assert.equal(mailLocale(new Headers({ cookie: 'rd_lang=%E0%A4%A' })), '');
  assert.equal(mailLocale(undefined), '');
});
