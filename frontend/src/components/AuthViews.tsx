import { FormEvent, useEffect, useState } from "react";
import { api, User } from "../api";
import { ErrorBox, Spinner } from "./common";

export function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [noAccounts, setNoAccounts] = useState(false);

  useEffect(() => {
    api
      .authStatus()
      .then((s) => setNoAccounts(!s.has_users))
      .catch(() => undefined);
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.login(username, password);
      onLogin(r.user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <form className="card auth-card" onSubmit={submit}>
        <h2>LeetCode coach</h2>
        <p className="muted">Sign in to practise.</p>
        {noAccounts && (
          <div className="error-box">
            <span>
              There are no accounts yet. Create the first admin from the app folder with{" "}
              <code>python -m app.manage create-user --admin --username NAME --email EMAIL</code>, then open the
              link it prints.
            </span>
          </div>
        )}
        <ErrorBox>{error}</ErrorBox>
        <label>
          Username or email
          <input autoFocus autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button className="primary" disabled={busy || !username || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="muted small">
          No account, or forgot your password? Ask the person who runs this site for a set-password link.
        </p>
      </form>
    </div>
  );
}

export function SetPassword({ onDone }: { onDone: (u: User) => void }) {
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token") || "";
  const [info, setInfo] = useState<{ username: string; email: string; has_password: boolean } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setLoadError("This link is incomplete. Copy the whole link you were sent.");
      return;
    }
    api
      .inviteInfo(token)
      .then(setInfo)
      .catch((e: Error) => setLoadError(e.message));
  }, [token]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const r = await api.acceptInvite(token, password);
      onDone(r.user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="card auth-card">
        <h2>{info?.has_password ? "Choose a new password" : "Welcome to LeetCode coach"}</h2>
        {loadError ? (
          <>
            <ErrorBox>{loadError}</ErrorBox>
            <a href="/">Go to the sign-in page</a>
          </>
        ) : !info ? (
          <Spinner label="Checking your link…" />
        ) : (
          <form onSubmit={submit}>
            <p>
              Your username is <b>{info.username}</b> ({info.email}). Pick a password to finish setting up your
              account.
            </p>
            <ErrorBox>{error}</ErrorBox>
            <input type="text" autoComplete="username" value={info.username} readOnly hidden />
            <label>
              New password (at least 8 characters)
              <input
                type="password"
                autoFocus
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <label>
              The same password again
              <input
                type="password"
                autoComplete="new-password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
              />
            </label>
            <button className="primary" disabled={busy || password.length < 8 || !confirm}>
              {busy ? "Saving…" : "Save password and sign in"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
