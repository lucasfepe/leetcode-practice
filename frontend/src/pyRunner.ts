// "Check my file", run in the browser. Each run gets a fresh Python (Web Worker); a spare one is
// loaded in the background so the next check starts quickly.

import type { CheckRun } from "./api";

const LOAD_TIMEOUT_MS = 120_000;

let harnessText: Promise<string> | null = null;
function harness(): Promise<string> {
  if (!harnessText) {
    harnessText = fetch("/api/harness").then((r) => {
      if (!r.ok) throw new Error("Couldn't load the checker from the server.");
      return r.text();
    });
    harnessText.catch(() => (harnessText = null));
  }
  return harnessText;
}

interface Spare {
  worker: Worker;
  ready: Promise<void>;
}

let spare: Spare | null = null;

function spawn(): Spare {
  const worker = new Worker(new URL("./pyWorker.ts", import.meta.url), { type: "module" });
  const ready = (async () => {
    const text = await harness();
    await new Promise<void>((resolve, reject) => {
      const timer = window.setTimeout(
        () => reject(new Error("Loading Python in the browser took too long. Check your connection and try again.")),
        LOAD_TIMEOUT_MS,
      );
      worker.onmessage = (e) => {
        if (e.data.type === "ready") {
          window.clearTimeout(timer);
          resolve();
        } else if (e.data.type === "error") {
          window.clearTimeout(timer);
          reject(new Error(`Couldn't start Python in the browser: ${e.data.error}`));
        }
      };
      worker.onerror = (e) => {
        window.clearTimeout(timer);
        reject(new Error(`Couldn't start Python in the browser: ${e.message || "worker error"}`));
      };
      worker.postMessage({ type: "warmup", harness: text });
    });
  })();
  ready.catch(() => {
    worker.terminate();
    if (spare?.worker === worker) spare = null;
  });
  return { worker, ready };
}

/** Start loading Python now, so the first check is faster. */
export function warmUp() {
  if (!spare) spare = spawn();
}

export async function runCheck(
  filename: string,
  code: string,
  timeoutSeconds: number,
  onStatus?: (s: string) => void,
): Promise<CheckRun> {
  const current = spare ?? spawn();
  spare = null;
  onStatus?.("Loading Python (the first time can take a little while)…");
  await current.ready;
  const text = await harness();
  onStatus?.("Running your file…");

  const events: unknown[] = [];
  const result = await new Promise<CheckRun>((resolve) => {
    let timer: number | undefined;
    const finish = (r: CheckRun) => {
      window.clearTimeout(timer);
      current.worker.terminate();
      resolve(r);
    };
    current.worker.onmessage = (e) => {
      const m = e.data;
      if (m.type === "started") {
        timer = window.setTimeout(() => finish({ events, stderr: "", timed_out: true }), timeoutSeconds * 1000);
      } else if (m.type === "event") {
        events.push(m.event);
      } else if (m.type === "done") {
        finish({ events, stderr: "", timed_out: false });
      } else if (m.type === "error") {
        finish({ events, stderr: String(m.error), timed_out: false });
      }
    };
    current.worker.onerror = (e) => finish({ events, stderr: e.message || "The checker crashed.", timed_out: false });
    current.worker.postMessage({ type: "run", harness: text, filename, code });
  });

  warmUp(); // a fresh Python for the next run
  return result;
}
