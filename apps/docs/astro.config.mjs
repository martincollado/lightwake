// SPDX-License-Identifier: AGPL-3.0-or-later
import starlight from '@astrojs/starlight';
import { defineConfig } from 'astro/config';
import starlightLinksValidator from 'starlight-links-validator';

const repo = 'https://github.com/martincollado/lightwake';

// No `site` yet: the public address of the docs is not decided. Without it Astro emits no sitemap
// and no canonical links, which is the honest state until the domain exists.
export default defineConfig({
  // Spanish first. There is no root locale: / goes to /es/.
  redirects: { '/': '/es/' },
  integrations: [
    starlight({
      disable404Route: true,
      title: { es: 'Lightwake · Documentación', en: 'Lightwake · Documentation' },
      description:
        'Documentación de Lightwake, la plataforma abierta para preparar rodajes de vídeo y de foto.',
      defaultLocale: 'es',
      locales: {
        es: { label: 'Español', lang: 'es' },
        en: { label: 'English', lang: 'en' },
      },
      logo: {
        light: './src/assets/logo-light.svg',
        dark: './src/assets/logo-dark.svg',
        alt: 'Lightwake',
        replacesTitle: true,
      },
      favicon: '/favicon.svg',
      social: [{ icon: 'github', label: 'GitHub', href: repo }],
      editLink: { baseUrl: `${repo}/edit/develop/apps/docs/` },
      customCss: ['./src/styles/lightwake.css'],
      components: { ThemeProvider: './src/components/ThemeProvider.astro' },
      plugins: [starlightLinksValidator()],
      sidebar: [
        {
          label: 'Empezar',
          translations: { en: 'Get started' },
          items: [{ slug: 'start/introduction' }],
        },
        {
          label: 'Autoalojar',
          translations: { en: 'Self-host' },
          items: [
            { slug: 'selfhost/quickstart' },
            { slug: 'selfhost/operations' },
            { slug: 'selfhost/environment' },
          ],
        },
        {
          label: 'IA',
          translations: { en: 'AI' },
          items: [{ slug: 'ai/byok' }],
        },
        {
          label: 'Seguridad',
          translations: { en: 'Security' },
          items: [{ slug: 'security/overview' }, { slug: 'security/hardening' }],
        },
        {
          label: 'Contribuir',
          translations: { en: 'Contribute' },
          items: [{ slug: 'contribute/overview' }],
        },
      ],
    }),
  ],
});
