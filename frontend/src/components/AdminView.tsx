import { FormEvent, useEffect, useState } from "react";
import { AdminUser, api, InviteResult, inviteLink, User } from "../api";
import { ErrorBox, Spinner } from "./common";

export default function AdminView({ me }: { me: User }) {
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [invite, setInvite] = useState<InviteResult | null>(null);

  const load = () =>
    api
      .users()
      .then((r) => setUsers(r.users))
      .catch((e: Error) => setError(e.message));

  useEffect(() => {
    load();
  }, []);

  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div className="admin">
      <ErrorBox onClose={() => setError(null)}>{error}</ErrorBox>
      <CreateUser
        onCreated={(r) => {
          setInvite(r);
          load();
        }}
        onError={setError}
      />
      {invite && <InviteBox invite={invite} onClose={() => setInvite(null)} />}
      <section className="card">
        <h3>Accounts</h3>
        {!users ? (
          <Spinner label="Loading…" />
        ) : (
          <table className="users">
            <thead>
              <tr>
                <th>Username</th>
                <th>Email</th>
                <th>Status</th>
                <th>Problems</th>
                <th>Last sign-in</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className={u.disabled ? "muted" : ""}>
                  <td>
                    {u.username} {u.is_admin && <span className="tag">admin</span>}
                  </td>
                  <td>{u.email}</td>
                  <td>
                    {u.disabled
                      ? "disabled"
                      : !u.has_password
                        ? u.invite_pending
                          ? "invited, no password yet"
                          : "link expired, no password yet"
                        : u.invite_pending
                          ? "active (reset link sent)"
                          : "active"}
                  </td>
                  <td>
                    {u.solved} solved / {u.started} started
                  </td>
                  <td className="small">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "never"}</td>
                  <td className="row gap wrap">
                    {!u.disabled && (
                      <button
                        className="small"
                        onClick={() =>
                          act(async () => setInvite(await api.newInvite(u.id)))
                        }
                      >
                        {u.has_password ? "Password reset link" : "New invite link"}
                      </button>
                    )}
                    {u.id !== me.id && (
                      <>
                        <button className="small" onClick={() => act(() => api.updateUser(u.id, { disabled: !u.disabled }))}>
                          {u.disabled ? "Enable" : "Disable"}
                        </button>
                        <button
                          className="link small"
                          onClick={() => act(() => api.updateUser(u.id, { is_admin: !u.is_admin }))}
                        >
                          {u.is_admin ? "remove admin" : "make admin"}
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}

function CreateUser({ onCreated, onError }: { onCreated: (r: InviteResult) => void; onError: (e: string) => void }) {
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await api.createUser(username, email, isAdmin);
      setUsername("");
      setEmail("");
      setIsAdmin(false);
      onCreated(r);
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card">
      <h3>Add a learner</h3>
      <p className="muted small">
        You'll get a one-time link to send them. They open it and choose their own password.
      </p>
      <form className="row gap wrap" onSubmit={submit}>
        <input placeholder="username" value={username} onChange={(e) => setUsername(e.target.value)} />
        <input
          className="grow"
          type="email"
          placeholder="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <label className="row gap small">
          <input type="checkbox" checked={isAdmin} onChange={(e) => setIsAdmin(e.target.checked)} /> admin
        </label>
        <button className="primary" disabled={busy || !username || !email}>
          {busy ? "Creating…" : "Create account"}
        </button>
      </form>
    </section>
  );
}

function InviteBox({ invite, onClose }: { invite: InviteResult; onClose: () => void }) {
  const link = inviteLink(invite.invite_token);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  return (
    <section className="card invite-box">
      <div className="card-head">
        <h3>Link for {invite.user.username}</h3>
        <button className="link" onClick={onClose}>
          close
        </button>
      </div>
      <p className="small">
        Send this to {invite.user.email}. It works once, expires in {invite.invite_days} days, and any older link for
        this account stops working. It isn't shown again, but you can always make a new one.
      </p>
      <div className="row gap">
        <input className="grow mono" readOnly value={link} onFocus={(e) => e.target.select()} />
        <button className="primary" onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
    </section>
  );
}
