import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    port: 5173,
    // Dev only. In production FastAPI serves both the API and these files
    // from one origin, so there is nothing to proxy.
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
  build: {
    // Straight into the directory cockpit/app.py serves, so `npm run build`
    // is the whole deployment step.
    outDir: "../cockpit/static",
    emptyOutDir: true,
  },
});
