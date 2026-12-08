import React, { useEffect, useMemo, useState } from "react";
import { api, Leaderboard, LeaderRow } from "../api";
import { Difficulty, ErrorBox, Spinner } from "./common";

type Period = "week" | "all";

interface Column {
  key: string;
  label: string;
  title: string;
  value: (r: LeaderRow, p: Period) => number | null;
  show?: (r: LeaderRow, p: Period) => React.ReactNode;
  allOnly?: boolean;
}

const HARDEST: Record<string, number> = { easy: 1, medium: 2, hard: 3 };

const COLUMNS: Column[] = [
  {
    key: "points",
    label: "Points",
    title: "Points for solved problems: Easy 1, Medium 3, Hard 5 (LeetCode's own labels)",
    value: (r, p) => (p === "week" ? r.points_week : r.points),
  },
  {
    key: "solved",
    label: "Solved",
    title: "Problems where every assert passed",
    value: (r, p) => (p === "week" ? r.solved_week : r.solved),
  },
  {
    key: "hardest",
    label: "Hardest",
    title: "Hardest LeetCode label solved (all time)",
    value: (r) => (r.hardest ? HARDEST[r.hardest.toLowerCase()] ?? 0 : null),
    show: (r) => (r.hardest ? <Difficulty value={r.hardest} /> : "–"),
    allOnly: true,
  },
  {
    key: "first_try",
    label: "First try",
    title: "Problems solved on the first Check my file (all time)",
    value: (r) => r.first_try,
    allOnly: true,
  },
  {
    key: "started",
    label: "Started",
    title: "Problems opened (all time)",
    value: (r) => r.started,
    allOnly: true,
  },
  {
    key: "checks",
    label: "Checks",
    title: "Times they clicked Check my file",
    value: (r, p) => (p === "week" ? r.checks_week : r.checks),
  },
  {
    key: "messages",
    label: "Coach chats",
    title: "Messages sent to the coach (including Look at my code and check reviews)",
    value: (r, p) => (p === "week" ? r.messages_week : r.messages),
  },
  {
    key: "streak",
    label: "Streak",
    title: "Days in a row with a check or a coach message, up to today (or yesterday)",
    value: (r) => r.streak,
    show: (r) => (r.streak ? `🔥 ${r.streak} day${r.streak === 1 ? "" : "s"}` : "–"),
  },
];

export default function LeaderboardView() {
  const [data, setData] = useState<Leaderboard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [period, setPeriod] = useState<Period>("week");
  const [sortKey, setSortKey] = useState("points");

  useEffect(() => {
    api
      .leaderboard()
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, []);

  const columns = COLUMNS.filter((c) => period === "all" || !c.allOnly);
  const sortCol = columns.find((c) => c.key === sortKey) ?? columns[0];

  const rows = useMemo(() => {
    if (!data) return [];
    const pts = COLUMNS[0];
    return [...data.rows].sort(
      (a, b) =>
        (sortCol.value(b, period) ?? -1) - (sortCol.value(a, period) ?? -1) ||
        (pts.value(b, period) ?? 0) - (pts.value(a, period) ?? 0) ||
        a.username.localeCompare(b.username),
    );
  }, [data, period, sortCol]);

  if (error) return <ErrorBox>{error}</ErrorBox>;
  if (!data) return <Spinner label="Loading…" />;

  const since = new Date(`${data.week_start}T00:00:00Z`).toLocaleDateString(undefined, {
    weekday: "long",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

  return (
    <div className="leaderboard">
      <div className="row gap wrap leaderboard-head">
        <h2>Leaderboard</h2>
        <div className="row gap">
          <button className={period === "week" ? "tab active" : "tab"} onClick={() => setPeriod("week")}>
            This week
          </button>
          <button className={period === "all" ? "tab active" : "tab"} onClick={() => setPeriod("all")}>
            All time
          </button>
        </div>
      </div>
      <p className="muted small">
        {period === "week" ? `Since ${since} (UTC). ` : ""}
        Points for each solved problem, by LeetCode's label: Easy 1, Medium 3, Hard 5.
        Click a column to sort by it.
      </p>
      <table className="list leaderboard-table">
        <thead>
          <tr>
            <th>#</th>
            <th>Name</th>
            {columns.map((c) => (
              <th
                key={c.key}
                title={c.title}
                className={c.key === sortCol.key ? "sortable sorted" : "sortable"}
                onClick={() => setSortKey(c.key)}
              >
                {c.label}
                {c.key === sortCol.key ? " ▾" : ""}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.user_id} className={r.user_id === data.me ? "me" : undefined}>
              <td className="rank">{i < 3 && (sortCol.value(r, period) ?? 0) > 0 ? ["🥇", "🥈", "🥉"][i] : i + 1}</td>
              <td>
                {r.username}
                {r.user_id === data.me && <span className="muted"> (you)</span>}
              </td>
              {columns.map((c) => (
                <td key={c.key} className={c.key === sortCol.key ? "num sorted" : "num"}>
                  {c.show ? c.show(r, period) : c.value(r, period) ?? "–"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length <= 1 && <p className="muted">Only you so far. Others show up here once they've set a password.</p>}
    </div>
  );
}
