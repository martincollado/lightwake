// SPDX-License-Identifier: AGPL-3.0-or-later
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  root: "demo",
  plugins: [react(), tailwindcss()],
  // The demo reads fixtures/example/planos.json from the repository root.
  server: { host: "127.0.0.1", fs: { allow: ["../../.."] } },
});
