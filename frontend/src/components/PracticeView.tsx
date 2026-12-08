import { KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, CheckResult, Message, MyProblem, PracticeState, registerFlusher } from "../api";
import { runCheck, warmUp } from "../pyRunner";
import CodeEditor from "./CodeEditor";
import Markdown from "./Markdown";
import QuizCard from "./QuizCard";
import { Difficulty, ErrorBox, num, Spinner, StatusPill, Tags } from "./common";

interface Props {
  slug: string | null;
  onSelect: (slug: string) => void;
  onFind: () => void;
  runTimeout: number;
}

type Side = "code" | "problem" | "check";
type SaveStatus = "saved" | "unsaved" | "saving" | "error";

const AUTOSAVE_MS = 1200;

export default function PracticeView({ slug, onSelect, onFind, runTimeout }: Props) {
  const [mine, setMine] = useState<MyProblem[]>([]);
  const [state, setState] = useState<PracticeState | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<null | "chat" | "check">(null);
  const [checkStatus, setCheckStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [side, setSide] = useState<Side>("code");
  const [saveStatus, setSaveStatus] = useState<SaveStatus>("saved");

  // The editor's current text and the last text the server has, for the open problem.
  const fileSlug = useRef<string | null>(null);
  const code = useRef("");
  const saved = useRef("");
  const saveTimer = useRef<number | undefined>(undefined);

  const refreshList = () =>
    api
      .myProblems()
      .then((r) => setMine(r.problems))
      .catch(() => undefined);

  // Saves run one after another, so an older save can never land after a newer one.
  const saveChain = useRef<Promise<void>>(Promise.resolve());

  const flushSave = useCallback(() => {
    window.clearTimeout(saveTimer.current);
    const target = fileSlug.current;
    const text = code.current;
    const job = saveChain.current.then(async () => {
      if (!target || (fileSlug.current === target && text === saved.current)) return;
      if (fileSlug.current === target) setSaveStatus("saving");
      try {
        await api.saveFile(target, text);
        if (fileSlug.current === target) {
          saved.current = text;
          setSaveStatus(code.current === text ? "saved" : "unsaved");
        }
      } catch (e) {
        if (fileSlug.current === target) setSaveStatus("error");
        throw e;
      }
    });
    saveChain.current = job.catch(() => undefined);
    return job;
  }, []);

  useEffect(() => {
    refreshList();
    warmUp();
    const beforeUnload = (e: BeforeUnloadEvent) => {
      if (code.current !== saved.current) e.preventDefault();
    };
    window.addEventListener("beforeunload", beforeUnload);
    const unregister = registerFlusher(flushSave); // sign-out waits for this
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      unregister();
      flushSave().catch(() => undefined);
    };
  }, [flushSave]);

  useEffect(() => {
    if (!slug) return;
    flushSave().catch(() => undefined);
    fileSlug.current = null;
    setLoading(true);
    setError(null);
    api
      .practice(slug)
      .then((s) => {
        code.current = saved.current = s.file?.content ?? "";
        fileSlug.current = s.problem.slug;
        setSaveStatus("saved");
        setState(s);
        setSide("code");
      })
      .catch((e: Error) => {
        setState(null);
        setError(e.message);
      })
      .finally(() => setLoading(false));
  }, [slug, flushSave]);

  const onEdit = (text: string) => {
    code.current = text;
    setSaveStatus("unsaved");
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => flushSave().catch(() => undefined), AUTOSAVE_MS);
  };

  const apply = (s: PracticeState) => {
    setState(s);
    refreshList();
  };

  const run = async (kind: "chat" | "check", fn: () => Promise<PracticeState>) => {
    setBusy(kind);
    setError(null);
    try {
      const s = await fn();
      apply(s);
      if (kind === "check") setSide("check");
      if (s.coach_error) setError(`The file was checked, but the coach couldn't review it: ${s.coach_error}`);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(null);
      setCheckStatus("");
    }
  };

  const check = (s: PracticeState) =>
    run("check", async () => {
      const text = code.current;
      await flushSave();
      const result = await runCheck(s.progress.file, text, runTimeout, setCheckStatus);
      setCheckStatus("Asking the coach for a review…");
      return api.check(s.problem.slug, text, result);
    });

  const download = (s: PracticeState) => {
    const blob = new Blob([code.current], { type: "text/x-python" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = s.progress.file;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  if (!slug && mine.length === 0) {
    return (
      <div className="empty">
        <p>No problem picked yet.</p>
        <button className="primary" onClick={onFind}>
          Find a problem
        </button>
      </div>
    );
  }

  return (
    <div className="practice">
      <aside className="mine">
        <h4>My problems</h4>
        <ul>
          {mine.map((p) => (
            <li key={p.slug} className={p.slug === slug ? "active" : ""} onClick={() => onSelect(p.slug)}>
              <div className="title">
                {num(p.number)} {p.title}
              </div>
              <div className="row gap small">
                <StatusPill status={p.status} />
                <span className="muted">stage {p.stage}</span>
                <span className="muted">{p.attempts} checks</span>
              </div>
            </li>
          ))}
        </ul>
        <button className="link" onClick={onFind}>
          + find another
        </button>
      </aside>

      <section className="workspace">
        {loading && <Spinner label="Loading…" />}
        <ErrorBox onClose={() => setError(null)}>{error}</ErrorBox>
        {state && !loading && (
          <>
            <Header
              state={state}
              busy={busy}
              saveStatus={saveStatus}
              onCheck={() => check(state)}
              onUpdate={(body) => run("chat", () => api.updatePractice(state.problem.slug, body))}
              onDownload={() => download(state)}
            />
            <StageBar
              stages={state.stages}
              current={state.progress.stage}
              onPick={(n) => run("chat", () => api.updatePractice(state.problem.slug, { stage: n }))}
            />
            <div className="split">
              <Chat
                state={state}
                busy={busy}
                busyLabel={checkStatus}
                onSend={(text, look) =>
                  run("chat", async () => {
                    await flushSave(); // the coach sees the latest version of the file
                    return api.chat(state.problem.slug, text, look);
                  })
                }
                onQuizSubmit={(id) => run("chat", () => api.submitQuiz(id))}
              />
              <div className="sidepanel">
                <div className="row gap">
                  <button className={side === "code" ? "tab active" : "tab"} onClick={() => setSide("code")}>
                    Code
                  </button>
                  <button className={side === "problem" ? "tab active" : "tab"} onClick={() => setSide("problem")}>
                    Problem
                  </button>
                  <button className={side === "check" ? "tab active" : "tab"} onClick={() => setSide("check")}>
                    Check results
                  </button>
                </div>
                <div className={side === "code" ? "code-pane" : "hidden"}>
                  <CodeEditor
                    key={state.problem.slug}
                    initial={code.current}
                    onChange={onEdit}
                    onSaveShortcut={() => flushSave().catch((e: Error) => setError(e.message))}
                  />
                </div>
                {side === "problem" && <ProblemPanel state={state} />}
                {side === "check" && (
                  <CheckPanel result={state.last_check?.result ?? null} at={state.last_check?.created_at} />
                )}
              </div>
            </div>
          </>
        )}
      </section>
    </div>
  );
}

const SAVE_LABEL: Record<SaveStatus, string> = {
  saved: "saved",
  unsaved: "editing…",
  saving: "saving…",
  error: "not saved: check your connection",
};

function Header({
  state,
  busy,
  saveStatus,
  onCheck,
  onDownload,
  onUpdate,
}: {
  state: PracticeState;
  busy: null | "chat" | "check";
  saveStatus: SaveStatus;
  onCheck: () => void;
  onDownload: () => void;
  onUpdate: (b: { status?: string; pattern?: string }) => void;
}) {
  const { problem: p, progress: pr } = state;
  const [pattern, setPattern] = useState(pr.pattern || "");
  useEffect(() => {
    setPattern(pr.pattern || "");
  }, [pr.pattern]);
  return (
    <div className="ws-head">
      <div>
        <h2>
          {num(p.number)} {p.title}
        </h2>
        <div className="row gap wrap small">
          <Difficulty value={p.difficulty} rating={p.rating} />
          <Tags tags={p.tags} />
          <code className="muted">{pr.file}</code>
          <span className={saveStatus === "error" ? "warn-text" : "muted"}>{SAVE_LABEL[saveStatus]}</span>
          <StatusPill status={pr.status} />
          <span className="muted">{pr.attempts} checks</span>
          <label className="muted">
            pattern{" "}
            <input
              className="small-input"
              value={pattern}
              placeholder="not set"
              onChange={(e) => setPattern(e.target.value)}
              onBlur={() => pattern !== (pr.pattern || "") && onUpdate({ pattern })}
            />
          </label>
        </div>
      </div>
      <div className="row gap">
        <button onClick={onDownload} title="Download your .py file">
          Download .py
        </button>
        <button
          className="link small"
          onClick={() => onUpdate({ status: pr.status === "solved" ? "in_progress" : "solved" })}
        >
          mark {pr.status === "solved" ? "in progress" : "solved"}
        </button>
        <button className="primary" onClick={onCheck} disabled={busy !== null}>
          {busy === "check" ? "Checking…" : "Check my file"}
        </button>
      </div>
    </div>
  );
}

function StageBar({
  stages,
  current,
  onPick,
}: {
  stages: Record<string, string>;
  current: number;
  onPick: (n: number) => void;
}) {
  return (
    <ol className="stages">
      {Object.entries(stages).map(([n, label]) => {
        const i = Number(n);
        const cls = i === current ? "current" : i < current ? "done" : "";
        return (
          <li key={n} className={cls} title="Click to move to this stage" onClick={() => i !== current && onPick(i)}>
            <span className="stage-num">{i}</span>
            <span className="stage-label">{label}</span>
          </li>
        );
      })}
    </ol>
  );
}

const QUICK = [
  "Give me multiple choice",
  "I'm confused. Can you show me a small example?",
  "I think I've finished this stage.",
];

function HowItWorks() {
  return (
    <div className="guide">
      <h3>How this works</h3>
      <ol>
        <li>
          <b>Talk it through first.</b> Say hi below. The coach starts at stage 1: solving Example 1 by hand, in plain
          words. The bar above the chat shows your stage, and you can click a stage to move.
        </li>
        <li>
          <b>Write your plan, then your code,</b> in the <b>Code</b> tab on the right. It saves on its own. The plan goes
          under <i>Plain-English plan:</i>, and Time and Space go on their own lines.
        </li>
        <li>
          <b>Look at my code</b> (under Send) shows the coach your file as it is right now, in the middle of the
          conversation. Use it after you write a line or a step. Anything you've typed is sent along with it.
        </li>
        <li>
          <b>Check my file</b> (top right) runs your asserts and asks the coach to go over the results. Use it when you
          think a version works. You'll see each result in the <b>Check results</b> tab.
        </li>
        <li>
          Stuck? Try <b>Give me multiple choice</b> or <b>I'm confused</b> above the message box.
        </li>
        <li>
          When it passes, fill in <i>Time:</i> and <i>Space:</i> yourself. The coach will check them, or show you how
          if you're not sure.
        </li>
      </ol>
    </div>
  );
}

function Chat({
  state,
  busy,
  busyLabel,
  onSend,
  onQuizSubmit,
}: {
  state: PracticeState;
  busy: null | "chat" | "check";
  busyLabel: string;
  onSend: (text: string, look: boolean) => Promise<boolean>;
  onQuizSubmit: (quizId: number) => Promise<boolean>;
}) {
  const [text, setText] = useState("");
  const [showGuide, setShowGuide] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (state.messages.length === 0 && !busy) return; // show the "How this works" guide from its top
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [state.messages.length, busy]);

  const send = async (t: string) => {
    if (!t.trim() || busy) return;
    const ok = await onSend(t.trim(), false);
    if (ok) setText("");
  };
  // Sends the current file into the conversation. Anything typed goes along with it.
  const look = async () => {
    if (busy) return;
    const ok = await onSend(text.trim(), true);
    if (ok) setText("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send(text);
    }
  };

  return (
    <div className="chat">
      <div className="messages">
        {(state.messages.length === 0 || showGuide) && <HowItWorks />}
        {state.messages.map((m) => (
          <ChatMessage key={m.id} m={m} onQuizSubmit={onQuizSubmit} busy={busy !== null} />
        ))}
        {busy && (
          <div className="msg assistant">
            <Spinner label={busy === "check" ? busyLabel || "Checking your file…" : "Coach is thinking…"} />
          </div>
        )}
        <div ref={endRef} />
      </div>
      <div className="quick row gap wrap">
        {QUICK.map((q) => (
          <button key={q} className="chip-btn" disabled={busy !== null} onClick={() => send(q)}>
            {q}
          </button>
        ))}
        {state.messages.length > 0 && (
          <button className="chip-btn link" onClick={() => setShowGuide((v) => !v)}>
            {showGuide ? "Hide how this works" : "How this works"}
          </button>
        )}
      </div>
      <div className="composer">
        <textarea
          rows={3}
          value={text}
          placeholder="Answer the coach… (Enter to send, Shift+Enter for a new line)"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
        />
        <div className="composer-buttons">
          <button className="primary" disabled={busy !== null || !text.trim()} onClick={() => send(text)}>
            Send
          </button>
          <button
            disabled={busy !== null}
            onClick={look}
            title="Show the coach your code as it is now, in the middle of this conversation. Anything you've typed is sent with it."
          >
            Look at my code
          </button>
        </div>
      </div>
    </div>
  );
}

function ChatMessage({
  m,
  onQuizSubmit,
  busy,
}: {
  m: Message;
  onQuizSubmit: (id: number) => Promise<boolean>;
  busy: boolean;
}) {
  if (m.role === "user") {
    return (
      <div className={`msg user kind-${m.kind}`}>
        {m.kind === "check" ? (
          <b>✓ {m.text}</b>
        ) : m.kind === "look" ? (
          <>
            <b>👀 Look at my code</b>
            {m.text !== "Look at my code" && <Markdown text={m.text} />}
          </>
        ) : (
          <Markdown text={m.text} />
        )}
      </div>
    );
  }
  return (
    <div className="msg assistant">
      {m.text && <Markdown text={m.text} />}
      {m.quiz && <QuizCard quiz={m.quiz} onSubmit={onQuizSubmit} busy={busy} />}
    </div>
  );
}

function ProblemPanel({ state }: { state: PracticeState }) {
  const p = state.problem;
  return (
    <div className="problem-panel">
      <pre className="statement">{p.statement}</pre>
      {p.examples.map((ex, i) => (
        <div key={i} className="example">
          <b>Example {i + 1}</b>
          <div>
            <span className="muted">Input:</span> {ex.input}
          </div>
          <div>
            <span className="muted">Output:</span> {ex.output}
          </div>
          {ex.explanation && <div className="muted small">{ex.explanation}</div>}
        </div>
      ))}
      {p.examples_raw && <pre className="statement">{p.examples_raw}</pre>}
      {p.constraints && (
        <>
          <b>Constraints</b>
          <pre className="statement">{p.constraints}</pre>
        </>
      )}
      {state.slips.length > 0 && (
        <>
          <b>Slips on this problem</b>
          <ul className="slips small">
            {state.slips.map((s, i) => (
              <li key={i}>
                <span className="tag">{state.slip_kinds[s.kind] || s.kind}</span> {s.detail}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function CheckPanel({ result, at }: { result: CheckResult | null; at?: string }) {
  if (!result) return <p className="muted">Click “Check my file” to run your asserts in the browser.</p>;
  return (
    <div className="check-panel">
      <div className={`check-summary ${result.all_passed ? "ok" : "bad"}`}>
        {result.all_passed ? "All asserts passed" : `${result.passed} passed · ${result.failed} failed`}
        {result.errored > 0 && ` · ${result.errored} errors`}
        {at && <span className="muted small"> · {new Date(at).toLocaleString()}</span>}
      </div>
      {result.syntax_error && (
        <div className="err-block">
          <b>Syntax error on line {result.syntax_error.line}:</b> {result.syntax_error.msg}
          <pre>{result.syntax_error.text}</pre>
        </div>
      )}
      {result.setup_error && (
        <div className="err-block">
          <b>The file crashed before the asserts ran</b>
          <pre>{result.setup_error.error}</pre>
        </div>
      )}
      {result.timed_out && (
        <div className="err-block">
          <b>Timed out after {result.timeout_seconds}s</b>
          {result.running_line && <> while running line {result.running_line}</>}. A loop may never end.
        </div>
      )}
      {result.no_main && <p className="warn-text">No <code>if __name__ == "__main__":</code> block found.</p>}
      <ul className="asserts">
        {result.asserts.map((a, i) => (
          <li key={i} className={a.status}>
            <span className="icon">{a.status === "passed" ? "✓" : a.status === "failed" ? "✗" : "!"}</span>
            <div>
              <code>
                {a.line}: {a.source}
              </code>
              {a.status === "failed" && a.actual !== undefined && (
                <div className="small">
                  got <code>{a.actual}</code>, expected <code>{a.expected}</code>
                </div>
              )}
              {a.status === "error" && <pre className="small">{a.error}</pre>}
            </div>
          </li>
        ))}
      </ul>
      {result.statement_error && (
        <div className="err-block">
          <b>
            Line {result.statement_error.line} crashed: <code>{result.statement_error.source}</code>
          </b>
          <pre>{result.statement_error.error}</pre>
          <span className="muted small">The lines after it did not run.</span>
        </div>
      )}
      {result.slips.length > 0 && (
        <>
          <b>Slips spotted</b>
          <ul className="slips small">
            {result.slips.map((s, i) => (
              <li key={i}>
                line {s.line}: {s.detail}
              </li>
            ))}
          </ul>
        </>
      )}
      {result.stdout && (
        <>
          <b>Printed output</b>
          <pre className="small">{result.stdout}</pre>
        </>
      )}
    </div>
  );
}
