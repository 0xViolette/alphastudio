import solid from "@solidjs/vite-plugin";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [solid()],
  build: { outDir: "../analytics/ui_dist", emptyOutDir: true },
  // the theme tokens live in analytics/assets, shared with the exported reports
  server: { proxy: { "/api": "http://127.0.0.1:8765" }, fs: { allow: [".."] } },
});
