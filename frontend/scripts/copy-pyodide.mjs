// Copies the Pyodide runtime (Python in WebAssembly) into public/pyodide so the app serves it
// itself: no third-party CDN is needed when a learner checks their file.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const src = join(here, "..", "node_modules", "pyodide");
const dest = join(here, "..", "public", "pyodide");
const files = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"];

mkdirSync(dest, { recursive: true });
for (const f of files) copyFileSync(join(src, f), join(dest, f));
console.log(`Copied ${files.length} Pyodide files to public/pyodide`);
