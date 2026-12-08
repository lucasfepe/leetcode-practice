import { useEffect, useState } from "react";
import { api, flushAll, setSignedOutHandler, User } from "./api";
import AdminView from "./components/AdminView";
import { Login, SetPassword } from "./components/AuthViews";
import FindView from "./components/FindView";
import LeaderboardView from "./components/LeaderboardView";
import PracticeView from "./components/PracticeView";
import ProgressView from "./components/ProgressView";
import { Spinner } from "./components/common";
import { useTheme } from "./theme";

type Tab = "practice" | "find" | "progress" | "leaderboard" | "admin";

export default function App() {
  // undefined = still checking the session; null = signed out
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [onSetPassword, setOnSetPassword] = useState(() => window.location.pathname === "/set-password");

  useEffect(() => {
    setSignedOutHandler(() => setUser(null));
    if (onSetPassword) return;
    api
      .me()
      .then((r) => setUser(r.user))
      .catch(() => setUser(null));
  }, [onSetPassword]);

  if (onSetPassword) {
    return (
      <SetPassword
        onDone={(u) => {
          window.history.replaceState(null, "", "/");
          setOnSetPassword(false);
          setUser(u);
        }}
      />
    );
  }
  if (user === undefined) {
    return (
      <div className="auth-page">
        <Spinner label="Loading…" />
      </div>
    );
  }
  if (user === null) return <Login onLogin={setUser} />;
  return <SignedIn key={user.id} user={user} onSignOut={() => setUser(null)} />;
}

function SignedIn({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const store = (k: string) => `${k}:${user.id}`;
  const [tab, setTab] = useState<Tab>(() => (localStorage.getItem(store("tab")) as Tab) || "find");
  const [slug, setSlug] = useState<string | null>(() => localStorage.getItem(store("slug")));
  const [health, setHealth] = useState<{ coach_available: boolean; model: string; run_timeout: number } | null>(
    null,
  );
  const [healthError, setHealthError] = useState<string | null>(null);

  useEffect(() => {
    localStorage.setItem(store("tab"), tab);
  }, [tab]);
  useEffect(() => {
    if (slug) localStorage.setItem(store("slug"), slug);
    else localStorage.removeItem(store("slug"));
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

  const signOut = async () => {
    await flushAll(); // save the open file before the session ends
    await api.logout().catch(() => undefined);
    onSignOut();
  };

  const tabs: Tab[] = user.is_admin
    ? ["practice", "find", "progress", "leaderboard", "admin"]
    : ["practice", "find", "progress", "leaderboard"];
  const label = {
    practice: "Practice",
    find: "Find problems",
    progress: "Progress",
    leaderboard: "Leaderboard",
    admin: "Accounts",
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">LeetCode coach</div>
        <nav>
          {tabs.map((t) => (
            <button key={t} className={tab === t ? "tab active" : "tab"} onClick={() => setTab(t)}>
              {label[t]}
            </button>
          ))}
        </nav>
        <div className="status row gap">
          {healthError ? (
            <span className="badge bad">{healthError}</span>
          ) : health ? (
            health.coach_available ? (
              <span className="badge good" title="Model used by the coach">
                Coach: {health.model}
              </span>
            ) : (
              <span className="badge warn" title="The server has no ANTHROPIC_API_KEY">
                Coach off
              </span>
            )
          ) : null}
          <ThemeToggle />
          <span className="muted">{user.username}</span>
          <button className="link" onClick={signOut}>
            Sign out
          </button>
        </div>
      </header>
      <main>
        {tab === "find" && <FindView onStart={openPractice} />}
        {tab === "practice" && (
          <PracticeView
            slug={slug}
            onSelect={setSlug}
            onFind={() => setTab("find")}
            runTimeout={health?.run_timeout ?? 10}
          />
        )}
        {tab === "progress" && <ProgressView onOpen={openPractice} />}
        {tab === "leaderboard" && <LeaderboardView />}
        {tab === "admin" && user.is_admin && <AdminView me={user} />}
      </main>
    </div>
  );
}

function ThemeToggle() {
  const [theme, toggle] = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button className="link theme-toggle" onClick={toggle} title={`Switch to ${next} mode`} aria-label={`Switch to ${next} mode`}>
      {theme === "dark" ? "☀ Light" : "☾ Dark"}
    </button>
  );
}
