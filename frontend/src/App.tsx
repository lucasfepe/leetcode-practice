import { useEffect, useState } from "react";
import { api } from "./api";
import FindView from "./components/FindView";
import PracticeView from "./components/PracticeView";
import ProgressView from "./components/ProgressView";

type Tab = "practice" | "find" | "progress";

export default function App() {
  const [tab, setTab] = useState<Tab>(() => (localStorage.getItem("tab") as Tab) || "find");
  const [slug, setSlug] = useState<string | null>(() => localStorage.getItem("slug"));
  const [health, setHealth] = useState<{ coach_available: boolean; model: string } | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    localStorage.setItem("tab", tab);
  }, [tab]);
  useEffect(() => {
    if (slug) localStorage.setItem("slug", slug);
    else localStorage.removeItem("slug");
  }, [slug]);
  useEffect(() => {
    api
      .health()
      .then(setHealth)
      .catch((e: Error) => setHealthError(e.message));
  }, []);

  const openPractice = (s: string) => {
    setSlug(s);
    setTab("practice");
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">LeetCode coach</div>
        <nav>
          {(["practice", "find", "progress"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "tab active" : "tab"} onClick={() => setTab(t)}>
              {t === "practice" ? "Practice" : t === "find" ? "Find problems" : "Progress"}
            </button>
          ))}
        </nav>
        <div className="status">
          {healthError ? (
            <span className="badge bad">{healthError}</span>
          ) : health ? (
            health.coach_available ? (
              <span className="badge good" title="Model used by the coach">
                Coach: {health.model}
              </span>
            ) : (
              <span className="badge warn" title="Add ANTHROPIC_API_KEY to .env and restart">
                Coach off: no API key
              </span>
            )
          ) : null}
        </div>
      </header>
      <main>
        {tab === "find" && <FindView onStart={openPractice} />}
        {tab === "practice" && <PracticeView slug={slug} onSelect={setSlug} onFind={() => setTab("find")} />}
        {tab === "progress" && <ProgressView onOpen={openPractice} />}
      </main>
    </div>
  );
}
