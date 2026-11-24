"use client";

import { notFound } from "next/navigation";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-context";
import {
  ApiError,
  createUser,
  listUsers,
  resetUserPassword,
  updateUser,
  type AdminUser,
} from "@/lib/api";

type Reveal = { username: string; password: string; reason: "created" | "reset" };

const when = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : "never";

/**
 * The user list with its actions, the create form, and the one-time reveal of a temporary
 * password (shown once, never fetched again: the backend does not keep it).
 */
export function AdminUsers() {
  const { auth } = useAuth();
  const me = auth?.user ?? null;
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [reveal, setReveal] = useState<Reveal | null>(null);
  const [copied, setCopied] = useState(false);
  const isAdmin = me?.role === "admin";

  useEffect(() => {
    if (!isAdmin) return;
    let active = true;
    listUsers()
      .then((rows) => {
        if (active) setUsers(rows);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof ApiError ? err.message : "Could not load users");
      });
    return () => {
      active = false;
    };
  }, [isAdmin]);

  if (!me) return <p className="muted">Checking access…</p>;
  if (!isAdmin) notFound();

  const replace = (row: AdminUser) =>
    setUsers((rows) => (rows ? rows.map((r) => (r.id === row.id ? row : r)) : rows));

  const act = async (row: AdminUser, run: () => Promise<void>) => {
    setBusyId(row.id);
    setError(null);
    try {
      await run();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {reveal && (
        <section className="card" aria-labelledby="reveal-heading">
          <h2 id="reveal-heading">
            {reveal.reason === "created" ? "Account created" : "Password reset"} for @
            {reveal.username}
          </h2>
          <p className="muted">
            Give them this temporary password out of band. It is shown once and must be replaced
            at their next sign-in.
          </p>
          <p className="row">
            <code className="temp-password" data-testid="temporary-password">
              {reveal.password}
            </code>
            <button
              type="button"
              className="btn btn-quiet btn-small"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(reveal.password);
                  setCopied(true);
                } catch {
                  setCopied(false);
                }
              }}
            >
              {copied ? "Copied" : "Copy"}
            </button>
            <button
              type="button"
              className="btn btn-quiet btn-small"
              onClick={() => {
                setReveal(null);
                setCopied(false);
              }}
            >
              Done
            </button>
          </p>
        </section>
      )}

      <CreateUserForm
        onCreated={(row, password) => {
          setUsers((rows) => (rows ? [...rows, row] : [row]));
          setCopied(false);
          setReveal({ username: row.username, password, reason: "created" });
        }}
        onError={setError}
      />

      <section className="card" aria-labelledby="users-heading">
        <h2 id="users-heading">Accounts</h2>
        {users === null ? (
          <p className="muted">Loading…</p>
        ) : (
          <table className="data-table users-table">
            <thead>
              <tr>
                <th scope="col">User</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                <th scope="col">Last sign-in</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {users.map((row) => {
                const self = row.id === me.id;
                const busy = busyId === row.id;
                return (
                  <tr key={row.id} aria-label={`@${row.username}`}>
                    <td>
                      <strong>{row.display_name}</strong>
                      <br />
                      <span className="muted">@{row.username}</span>
                      {self && <span className="muted"> (you)</span>}
                    </td>
                    <td>{row.role}</td>
                    <td>
                      {row.is_active ? "active" : "deactivated"}
                      {row.must_change_password && " · temporary password"}
                    </td>
                    <td>Last sign-in {when(row.last_login_at)}</td>
                    <td className="users-actions">
                      <button
                        type="button"
                        className="btn btn-quiet btn-small"
                        disabled={busy || self}
                        title={self ? "You cannot deactivate your own account" : undefined}
                        onClick={() =>
                          act(row, async () =>
                            replace(await updateUser(row.id, { is_active: !row.is_active })),
                          )
                        }
                      >
                        {row.is_active ? "Deactivate" : "Reactivate"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-quiet btn-small"
                        disabled={busy}
                        onClick={() =>
                          act(row, async () => {
                            const res = await resetUserPassword(row.id);
                            replace(res.user);
                            setCopied(false);
                            setReveal({
                              username: row.username,
                              password: res.temporary_password,
                              reason: "reset",
                            });
                          })
                        }
                      >
                        Reset password
                      </button>
                      <button
                        type="button"
                        className="btn btn-quiet btn-small"
                        disabled={busy || self}
                        title={self ? "You cannot demote your own account" : undefined}
                        onClick={() =>
                          act(row, async () =>
                            replace(
                              await updateUser(row.id, {
                                role: row.role === "admin" ? "member" : "admin",
                              }),
                            ),
                          )
                        }
                      >
                        {row.role === "admin" ? "Make member" : "Make admin"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

function CreateUserForm({
  onCreated,
  onError,
}: {
  onCreated: (row: AdminUser, temporaryPassword: string) => void;
  onError: (message: string | null) => void;
}) {
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<"admin" | "member">("member");
  const [busy, setBusy] = useState(false);

  return (
    <form
      className="card"
      aria-labelledby="create-heading"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        onError(null);
        try {
          const res = await createUser({
            username: username.trim(),
            display_name: displayName.trim() || undefined,
            role,
          });
          setUsername("");
          setDisplayName("");
          setRole("member");
          onCreated(res.user, res.temporary_password);
        } catch (err) {
          onError(err instanceof ApiError ? err.message : "Could not create the user");
        } finally {
          setBusy(false);
        }
      }}
    >
      <h2 id="create-heading">Create a user</h2>
      <label htmlFor="new-username">Username</label>
      <input
        id="new-username"
        type="text"
        autoCapitalize="none"
        autoComplete="off"
        spellCheck={false}
        value={username}
        maxLength={40}
        placeholder="letters, digits, . - _"
        onChange={(e) => setUsername(e.target.value)}
        required
      />
      <label htmlFor="new-display-name">Display name (optional)</label>
      <input
        id="new-display-name"
        type="text"
        autoComplete="off"
        value={displayName}
        maxLength={80}
        onChange={(e) => setDisplayName(e.target.value)}
      />
      <label htmlFor="new-role">Role</label>
      <select
        id="new-role"
        value={role}
        onChange={(e) => setRole(e.target.value === "admin" ? "admin" : "member")}
      >
        <option value="member">member</option>
        <option value="admin">admin</option>
      </select>
      <div className="row">
        <button type="submit" className="btn" disabled={busy || !username.trim()}>
          {busy ? "Creating…" : "Create user"}
        </button>
      </div>
    </form>
  );
}
