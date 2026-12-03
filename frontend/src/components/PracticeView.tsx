import { KeyboardEvent, useEffect, useRef, useState } from "react";
import { api, CheckResult, Message, MyProblem, PracticeState } from "../api";
import Markdown from "./Markdown";
import QuizCard from "./QuizCard";
import { Difficulty, ErrorBox, num, Spinner, StatusPill, Tags } from "./common";

interface Props {
  slug: string | null;
  onSelect: (slug: string) => void;
  onFind: () => void;
}

export default function PracticeView({ slug, onSelect, onFind }: Props) {
  const [mine, setMine] = useState<MyProblem[]>([]);
  const [state, setState] = useState<PracticeState | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<null | "chat" | "check">(null);
  const [error, setError] = useState<string | null>(null);
  const [side, setSide] = useState<"problem" | "check">("problem");

  const refreshList = () =>
    api
      .myProblems()
      .then((r) => setMine(r.problems))
      .catch(() => undefined);

  useEffect(() => {
    refreshList();
  }, []);

  useEffect(() => {
    if (!slug) return;
    setLoading(true);
    setError(null);
    api
      .practice(slug)
      .then((s) => {
        setState(s);
        setSide(s.last_check ? "check" : "problem");
      })
      .catch((e: Error) => {
        setState(null);
        setError(e.message);
      })
      .finally(() => setLoading(false));
  }, [slug]);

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
    }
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
              onCheck={() => run("check", () => api.check(state.problem.slug))}
              onUpdate={(body) => run("chat", () => api.updatePractice(state.problem.slug, body))}
              onOpen={() =>
                api
                  .open(state.problem.slug)
                  .then((r) => !r.opened_in_vscode && setError("Couldn't run `code`. Is VS Code's command on PATH?"))
              }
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
                onSend={(text) => run("chat", () => api.chat(state.problem.slug, text))}
                onQuizSubmit={(id) => run("chat", () => api.submitQuiz(id))}
              />
              <div className="sidepanel">
                <div className="row gap">
                  <button className={side === "problem" ? "tab active" : "tab"} onClick={() => setSide("problem")}>
                    Problem
                  </button>
                  <button className={side === "check" ? "tab active" : "tab"} onClick={() => setSide("check")}>
                    Check results
                  </button>
                </div>
                {side === "problem" ? (
                  <ProblemPanel state={state} />
                ) : (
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

function Header({
  state,
  busy,
  onCheck,
  onOpen,
  onUpdate,
}: {
  state: PracticeState;
  busy: null | "chat" | "check";
  onCheck: () => void;
  onOpen: () => void;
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
          <Difficulty value={p.difficulty} />
          <Tags tags={p.tags} />
          <code className="muted">{pr.file}</code>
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
        <button onClick={onOpen}>Open in VS Code</button>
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

function Chat({
  state,
  busy,
  onSend,
  onQuizSubmit,
}: {
  state: PracticeState;
  busy: null | "chat" | "check";
  onSend: (text: string) => Promise<boolean>;
  onQuizSubmit: (quizId: number) => Promise<boolean>;
}) {
  const [text, setText] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [state.messages.length, busy]);

  const send = async (t: string) => {
    if (!t.trim() || busy) return;
    const ok = await onSend(t.trim());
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
        {state.messages.length === 0 && (
          <div className="muted hint">
            Say hi to start. The coach begins at stage 1: solve Example 1 by hand, in plain words.
          </div>
        )}
        {state.messages.map((m) => (
          <ChatMessage key={m.id} m={m} onQuizSubmit={onQuizSubmit} busy={busy !== null} />
        ))}
        {busy && (
          <div className="msg assistant">
            <Spinner label={busy === "check" ? "Running your file and asking for a review…" : "Coach is thinking…"} />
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
      </div>
      <div className="composer">
        <textarea
          rows={3}
          value={text}
          placeholder="Answer the coach… (Enter to send, Shift+Enter for a new line)"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
        />
        <button className="primary" disabled={busy !== null || !text.trim()} onClick={() => send(text)}>
          Send
        </button>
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
      <div className={`msg user ${m.kind}`}>
        {m.kind === "check" ? <b>✓ {m.text}</b> : <Markdown text={m.text} />}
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
  if (!result) return <p className="muted">Click “Check my file” to run your asserts.</p>;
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
