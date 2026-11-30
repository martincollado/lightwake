// SPDX-License-Identifier: AGPL-3.0-or-later
import node from '@astrojs/node';
import react from '@astrojs/react';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'astro/config';

// `astro build` vs `astro dev`: full bundling breaks the dev server (CommonJS deps such as
// `module` are evaluated in Vite's ESM runner), so only the production build bundles everything.
const isBuild = process.argv.includes('build');
const apiTarget = (process.env.API_URL ?? 'http://127.0.0.1:8100').replace(/\/+$/, '');

export default defineConfig({
  site: process.env.PUBLIC_SITE_URL ?? 'http://localhost:4321',
  output: 'server',
  adapter: node({ mode: 'standalone' }),
  // Hover prefetch would render a whole SSR page (and its API calls) per link hover.
  prefetch: false,
  integrations: [react()],
  compressHTML: true,
  security: {
    // The app is served behind a proxy; Better Auth checks origins itself.
    checkOrigin: true,
  },
  vite: {
    // Development only: `/api/v1/*` is a fetch proxy (src/pages/api/v1/[...path].ts), which cannot
    // upgrade a connection, so the live socket of a project (ADR-038 §3) is proxied by Vite.
    // In production the Gateway or Caddy sends `/api/v1/*` straight to the API.
    server: {
      proxy: {
        '^/api/v1/projects/[^/]+/live$': {
          target: apiTarget,
          ws: true,
          rewrite: (path: string) => path.replace(/^\/api/, ''),
        },
      },
    },
    plugins: [tailwindcss()],
    resolve: {
      // @lightwake/canvas-ui is consumed from source (its `source` export condition), so dev and
      // build need no prebuild step. One React copy for the app and the package.
      conditions: ['source'],
      dedupe: ['react', 'react-dom'],
    },
    // Build: bundle every dependency into dist/server, so the production image needs no
    // node_modules. Dev: only the workspace package consumed from source is bundled.
    ssr: { noExternal: isBuild ? true : ['@lightwake/canvas-ui'] },
  },
});
