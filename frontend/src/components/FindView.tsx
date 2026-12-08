import { FormEvent, useEffect, useState } from "react";
import { api, Problem, ProblemSummary, Suggestion, Tag } from "../api";
import { Difficulty, ErrorBox, num, Spinner, StatusPill, Tags } from "./common";

const PAGE = 30;

export default function FindView({ onStart }: { onStart: (slug: string) => void }) {
  const [preview, setPreview] = useState<Problem | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [startBusy, setStartBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showManual, setShowManual] = useState(false);

  const openPreview = async (query: string) => {
    setPreviewBusy(true);
    setError(null);
    try {
      const r = await api.fetchProblem(query);
      setPreview(r.problem);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPreviewBusy(false);
    }
  };

  const start = async (slug: string) => {
    setStartBusy(true);
    setError(null);
    try {
      await api.start(slug);
      onStart(slug);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setStartBusy(false);
    }
  };

  return (
    <div className="find">
      <div className="find-main">
        {error && (
          <ErrorBox onClose={() => setError(null)}>
            {error}{" "}
            <button className="link" onClick={() => setShowManual(true)}>
              Paste the problem manually
            </button>
          </ErrorBox>
        )}
        <Suggestions onPreview={openPreview} />
        <FetchBox onPreview={openPreview} busy={previewBusy} />
        <Browse onPreview={openPreview} />
        <section className="card">
          <div className="card-head">
            <h3>Paste a problem manually</h3>
            <button className="link" onClick={() => setShowManual(!showManual)}>
              {showManual ? "hide" : "show"}
            </button>
          </div>
          {showManual ? (
            <ManualForm onCreated={onStart} />
          ) : (
            <p className="muted">Use this when LeetCode can't be reached, or for a problem from somewhere else.</p>
          )}
        </section>
      </div>
      <aside className="find-side">
        {previewBusy && <Spinner label="Loading problem…" />}
        {preview && !previewBusy && (
          <section className="card preview">
            <h3>
              {num(preview.number)} {preview.title}
            </h3>
            <div className="row gap">
              <Difficulty value={preview.difficulty} rating={preview.rating} />
              <Tags tags={preview.tags} />
            </div>
            <pre className="statement">{preview.statement}</pre>
            {preview.examples.length > 0 && (
              <div className="examples">
                {preview.examples.map((ex, i) => (
                  <div key={i} className="example">
                    <b>Example {i + 1}</b>
                    <div>Input: {ex.input}</div>
                    <div>Output: {ex.output}</div>
                  </div>
                ))}
              </div>
            )}
            <button className="primary" disabled={startBusy} onClick={() => start(preview.slug)}>
              {startBusy ? "Creating file…" : "Start practising"}
            </button>
            <p className="muted small">
              Creates your practice file{" "}
              <code>{preview.number ? preview.number.padStart(4, "0") : "custom"}_…py</code> (or reuses it) and
              opens it in the editor.
            </p>
          </section>
        )}
        {!preview && !previewBusy && <p className="muted">Pick a problem to see it here.</p>}
      </aside>
    </div>
  );
}

function Suggestions({ onPreview }: { onPreview: (q: string) => void }) {
  const [items, setItems] = useState<Suggestion[] | null>(null);
  const [learned, setLearned] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newPattern, setNewPattern] = useState("");

  const load = async (refresh = false) => {
    setBusy(true);
    try {
      const r = await api.suggest(refresh);
      setItems(r.suggestions);
      setLearned(r.learned_patterns || []);
      setError(r.error);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    load();
  }, []);

  const savePatterns = async (patterns: string[]) => {
    const r = await api.setLearned(patterns);
    setLearned(r.learned_patterns);
    load();
  };

  return (
    <section className="card">
      <div className="card-head">
        <h3>Suggested next</h3>
        <button className="link" disabled={busy} onClick={() => load(true)}>
          {busy ? "loading…" : "refresh from LeetCode"}
        </button>
      </div>
      <div className="row gap wrap small">
        <span className="muted">Patterns I know:</span>
        {learned.map((p) => (
          <span key={p} className="chip">
            {p}
            <button title="remove" onClick={() => savePatterns(learned.filter((x) => x !== p))}>
              ×
            </button>
          </span>
        ))}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (newPattern.trim()) savePatterns([...learned, newPattern.trim()]);
            setNewPattern("");
          }}
        >
          <input
            className="small-input"
            placeholder="add a pattern"
            value={newPattern}
            onChange={(e) => setNewPattern(e.target.value)}
          />
        </form>
      </div>
      {error && <p className="warn-text">{error} Suggestions use the cached problem list.</p>}
      {busy && !items && <Spinner label="Finding problems…" />}
      {items && items.length === 0 && <p className="muted">No suggestions yet. Try “refresh from LeetCode”.</p>}
      <ul className="suggestions">
        {items?.map((s) => (
          <li key={s.slug} onClick={() => onPreview(s.slug)}>
            <div className="row gap">
              <b>
                {num(s.number)} {s.title}
              </b>
              <Difficulty value={s.difficulty} rating={s.rating} />
            </div>
            <div className="muted small">{s.reasons.join(" · ")}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function FetchBox({ onPreview, busy }: { onPreview: (q: string) => void; busy: boolean }) {
  const [text, setText] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim()) onPreview(text.trim());
  };
  return (
    <section className="card">
      <h3>Open a problem</h3>
      <form className="row gap" onSubmit={submit}>
        <input
          className="grow"
          placeholder="LeetCode URL, slug (two-sum) or number (1)"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button className="primary" disabled={busy || !text.trim()}>
          Fetch
        </button>
      </form>
    </section>
  );
}

function Browse({ onPreview }: { onPreview: (q: string) => void }) {
  const [tags, setTags] = useState<Tag[]>([]);
  const [difficulty, setDifficulty] = useState("");
  const [tag, setTag] = useState("");
  const [search, setSearch] = useState("");
  const [skip, setSkip] = useState(0);
  const [rows, setRows] = useState<ProblemSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [hiddenPaid, setHiddenPaid] = useState(0);
  const [source, setSource] = useState("leetcode");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .tags()
      .then((r) => setTags(r.tags))
      .catch(() => setTags([]));
  }, []);

  const load = async (newSkip = 0) => {
    setBusy(true);
    try {
      const r = await api.problems({ difficulty, tag, search, skip: newSkip, limit: PAGE });
      setRows(r.questions);
      setTotal(r.total);
      setHiddenPaid(r.hidden_paid);
      setSource(r.source);
      setError(r.error);
      setSkip(newSkip);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    load(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [difficulty, tag]);

  return (
    <section className="card">
      <div className="card-head">
        <h3>Browse free problems</h3>
        {busy && <Spinner />}
      </div>
      <form
        className="row gap wrap"
        onSubmit={(e) => {
          e.preventDefault();
          load(0);
        }}
      >
        <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
          <option value="">Any difficulty</option>
          <option value="easy">Easy</option>
          <option value="medium">Medium</option>
          <option value="hard">Hard</option>
        </select>
        <select value={tag} onChange={(e) => setTag(e.target.value)}>
          <option value="">Any topic</option>
          {tags.map((t) => (
            <option key={t.slug} value={t.slug}>
              {t.name}
            </option>
          ))}
        </select>
        <input className="grow" placeholder="Search titles" value={search} onChange={(e) => setSearch(e.target.value)} />
        <button>Search</button>
      </form>
      {source === "cache" && (
        <p className="warn-text">
          {error} Showing problems saved on this computer instead.
        </p>
      )}
      {source !== "cache" && error && <p className="warn-text">{error}</p>}
      <table className="list">
        <tbody>
          {rows.map((r) => (
            <tr key={r.slug} onClick={() => onPreview(r.slug)}>
              <td className="muted">{r.number}</td>
              <td>{r.title}</td>
              <td>
                <Difficulty value={r.difficulty} rating={r.rating} />
              </td>
              <td>
                <Tags tags={r.tags} max={3} />
              </td>
              <td>{r.progress && <StatusPill status={r.progress.status} />}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && !busy && <p className="muted">No problems match.</p>}
      <div className="row gap pager">
        <button disabled={skip === 0 || busy} onClick={() => load(Math.max(0, skip - PAGE))}>
          ← Prev
        </button>
        <span className="muted small">
          {total ? `${skip + 1}–${Math.min(skip + PAGE, total)} of ${total}` : ""}
          {hiddenPaid ? ` · ${hiddenPaid} paid-only hidden` : ""}
        </span>
        <button disabled={skip + PAGE >= total || busy} onClick={() => load(skip + PAGE)}>
          Next →
        </button>
      </div>
    </section>
  );
}

function ManualForm({ onCreated }: { onCreated: (slug: string) => void }) {
  const [f, setF] = useState({
    title: "",
    number: "",
    difficulty: "",
    statement: "",
    examples: "",
    method: "solve",
    params: "nums",
    tags: "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.manualProblem({
        ...f,
        number: f.number || undefined,
        difficulty: f.difficulty || undefined,
        tags: f.tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      onCreated(r.problem.slug);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="manual" onSubmit={submit}>
      <ErrorBox>{error}</ErrorBox>
      <div className="row gap">
        <input className="grow" placeholder="Title" value={f.title} onChange={set("title")} required />
        <input className="small-input" placeholder="LeetCode # (optional)" value={f.number} onChange={set("number")} />
        <select value={f.difficulty} onChange={set("difficulty")}>
          <option value="">Difficulty</option>
          <option>Easy</option>
          <option>Medium</option>
          <option>Hard</option>
        </select>
      </div>
      <textarea placeholder="Problem statement" rows={6} value={f.statement} onChange={set("statement")} required />
      <textarea
        placeholder={"Examples, one per line: arguments -> expected\n[1,1,2] -> 2\n[0,0,1,1,1,2,2,3,3,4] -> 5"}
        rows={4}
        value={f.examples}
        onChange={set("examples")}
      />
      <div className="row gap">
        <label className="small">
          Method name <input value={f.method} onChange={set("method")} />
        </label>
        <label className="small">
          Parameters <input value={f.params} onChange={set("params")} />
        </label>
        <input className="grow" placeholder="Topics, comma separated" value={f.tags} onChange={set("tags")} />
      </div>
      <button className="primary" disabled={busy}>
        {busy ? "Creating…" : "Create practice file"}
      </button>
    </form>
  );
}
