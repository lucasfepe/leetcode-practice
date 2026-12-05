import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the UI on 5173 and forwards /api to the FastAPI app.
// The checker runs in a module Web Worker (it imports /pyodide/pyodide.mjs).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
  worker: { format: "es" },
  build: { outDir: "dist", emptyOutDir: true },
});
