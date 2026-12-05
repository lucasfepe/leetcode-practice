// Runs a practice file with Pyodide (Python compiled to WebAssembly), inside a Web Worker.
// The page stops this worker if a run takes longer than the time limit, so an endless
// loop can't freeze the tab. The learner's code never runs on the server.
//
// Messages in:  {type: "warmup", harness} | {type: "run", harness, filename, code}
// Messages out: {type: "ready"} | {type: "started"} | {type: "event", event} | {type: "done"} | {type: "error", error}

export {};

// Served by the app itself (copied from node_modules/pyodide at build time).
const PYODIDE_URL = "/pyodide/";

interface WorkerScope {
  postMessage(message: unknown): void;
  onmessage: ((e: MessageEvent) => void) | null;
  postEvent?: (json: string) => void;
}
const scope = self as unknown as WorkerScope;

// eslint-disable-next-line @typescript-eslint/no-explicit-any
let pyodide: Promise<any> | null = null;

function boot(harness: string) {
  if (!pyodide) {
    pyodide = (async () => {
      const { loadPyodide } = await import(/* @vite-ignore */ PYODIDE_URL + "pyodide.mjs");
      const py = await loadPyodide({ indexURL: PYODIDE_URL });
      py.setStdin({ error: true }); // input() raises instead of waiting forever
      py.FS.mkdirTree("/coach");
      py.FS.writeFile("/coach/_harness.py", harness);
      py.runPython(
        [
          "import sys, json, js",
          "sys.path.insert(0, '/coach')",
          "import _harness",
          "_harness.emit = lambda event: js.postEvent(json.dumps(event, default=repr))",
        ].join("\n"),
      );
      return py;
    })();
  }
  return pyodide;
}

scope.postEvent = (json: string) => scope.postMessage({ type: "event", event: JSON.parse(json) });

scope.onmessage = async (e: MessageEvent) => {
  const msg = e.data;
  try {
    const py = await boot(msg.harness);
    if (msg.type === "warmup") {
      scope.postMessage({ type: "ready" });
      return;
    }
    const name = String(msg.filename || "solution.py").replace(/[^A-Za-z0-9_.-]/g, "_");
    const path = "/coach/work/" + name;
    py.FS.mkdirTree("/coach/work");
    py.FS.writeFile(path, msg.code);
    py.globals.set("COACH_FILE", path);
    scope.postMessage({ type: "started" });
    py.runPython("_harness.main(COACH_FILE)");
    scope.postMessage({ type: "done" });
  } catch (err) {
    scope.postMessage({ type: "error", error: String(err) });
  }
};
