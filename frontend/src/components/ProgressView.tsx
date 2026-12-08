import { useEffect, useState } from "react";
import { api, Dashboard, MyProblem } from "../api";
import { Difficulty, ErrorBox, num, Spinner, StatusPill } from "./common";

export default function ProgressView({ onOpen }: { onOpen: (slug: string) => void }) {
  const [d, setD] = useState<Dashboard | null>(null);
  const [mine, setMine] = useState<MyProblem[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.dashboard().then(setD).catch((e: Error) => setError(e.message));
    api
      .myProblems()
      .then((r) => setMine(r.problems))
      .catch(() => undefined);
  }, []);

  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!d) return <Spinner label="Loading…" />;
  const maxTopic = Math.max(1, ...d.topics.map((t) => t.started));
  const maxSlip = Math.max(1, ...d.slips.map((s) => s.count));

  return (
    <div className="progress">
      <div className="totals">
        <div className="stat">
          <div className="stat-num">{d.totals.solved}</div>
          <div className="muted">solved</div>
        </div>
        <div className="stat">
          <div className="stat-num">{d.totals.started - d.totals.solved}</div>
          <div className="muted">in progress</div>
        </div>
        <div className="stat">
          <div className="stat-num">{d.totals.checks}</div>
          <div className="muted">file checks</div>
        </div>
      </div>

      <div className="grid2">
        <section className="card">
          <h3>Solved by topic</h3>
          {d.topics.length === 0 && <p className="muted">Nothing yet.</p>}
          {d.topics.map((t) => (
            <div key={t.topic} className="bar-row">
              <span className="bar-label">{t.topic}</span>
              <span className="bar-track">
                <span className="bar started" style={{ width: `${(t.started / maxTopic) * 100}%` }} />
                <span className="bar solved" style={{ width: `${(t.solved / maxTopic) * 100}%` }} />
              </span>
              <span className="bar-num">
                {t.solved}/{t.started}
              </span>
            </div>
          ))}
          <p className="muted small">Dark bar: solved. Light bar: started.</p>
        </section>

        <section className="card">
          <h3>Most frequent slips</h3>
          {d.slips.length === 0 && <p className="muted">No slips recorded yet.</p>}
          {d.slips.map((s) => (
            <div key={s.kind} className="bar-row">
              <span className="bar-label">{s.label}</span>
              <span className="bar-track">
                <span className="bar slip" style={{ width: `${(s.count / maxSlip) * 100}%` }} />
              </span>
              <span className="bar-num">{s.count}</span>
            </div>
          ))}
          {d.recent_slips.length > 0 && (
            <>
              <h4>Recent</h4>
              <ul className="slips small">
                {d.recent_slips.map((s, i) => (
                  <li key={i}>
                    <b>{s.title}</b>: {s.detail} <span className="muted">({s.source})</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>

      <section className="card">
        <h3>Problems</h3>
        <table className="list">
          <thead>
            <tr>
              <th>Problem</th>
              <th>Difficulty</th>
              <th>Status</th>
              <th>Checks</th>
              <th>Pattern</th>
              <th>Started</th>
              <th>Solved</th>
            </tr>
          </thead>
          <tbody>
            {mine.map((p) => (
              <tr key={p.slug} onClick={() => onOpen(p.slug)}>
                <td>
                  {num(p.number)} {p.title}
                </td>
                <td>
                  <Difficulty value={p.difficulty} rating={p.rating} />
                </td>
                <td>
                  <StatusPill status={p.status} />
                </td>
                <td>{p.attempts}</td>
                <td>{p.pattern || <span className="muted">-</span>}</td>
                <td className="small">{new Date(p.started_at).toLocaleDateString()}</td>
                <td className="small">{p.solved_at ? new Date(p.solved_at).toLocaleDateString() : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {d.patterns.length > 0 && (
          <p className="small">
            <span className="muted">Patterns used in solved problems: </span>
            {d.patterns.map((p) => `${p.pattern} (${p.count})`).join(", ")}
          </p>
        )}
      </section>
    </div>
  );
}
