// Users (admin only; main.tsx wraps this page in <AdminOnly>). List,
// create, and edit name, role, active and password (SPEC.md 5.4).

import { useState } from "react";
import type { FormEvent } from "react";

import * as api from "../api";
import type { NewUser, Role, User, UserChanges } from "../api";
import { useAuth } from "../auth";
import { ErrorText, Pager, dateTime, useLoad } from "../ui";

export default function UsersPage() {
  const { user: me } = useAuth();
  const [page, setPage] = useState(1);
  const list = useLoad(() => api.listUsers(page), String(page));
  const [actionError, setActionError] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);

  async function run(action: () => Promise<unknown>): Promise<boolean> {
    setActionError("");
    try {
      await action();
      list.reload();
      return true;
    } catch (err) {
      setActionError(api.errorMessage(err));
      return false;
    }
  }

  const data = list.data;
  return (
    <section>
      <h1>Users</h1>

      <AddUserForm onAdd={(user) => run(() => api.createUser(user))} />

      <ErrorText message={actionError} />
      <ErrorText message={list.error} />

      {data && (
        <>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Active</th>
                <th>Created</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {data.items.map((user) =>
                editingId === user.id ? (
                  <EditUserRow
                    key={user.id}
                    user={user}
                    isMe={user.id === me?.id}
                    onCancel={() => {
                      setEditingId(null);
                      setActionError("");
                    }}
                    onSave={async (changes) => {
                      if (await run(() => api.updateUser(user.id, changes))) setEditingId(null);
                    }}
                  />
                ) : (
                  <tr key={user.id} className={user.is_active ? "" : "inactive"}>
                    <td>
                      {user.name}
                      {user.id === me?.id && <span className="muted"> (you)</span>}
                    </td>
                    <td>{user.email}</td>
                    <td>{user.role}</td>
                    <td>{user.is_active ? "yes" : "no"}</td>
                    <td>{dateTime(user.created_at)}</td>
                    <td className="actions">
                      <button
                        type="button"
                        className="link"
                        onClick={() => {
                          setEditingId(user.id);
                          setActionError("");
                        }}
                      >
                        Edit
                      </button>
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
          <Pager page={page} pages={data.pages} onPage={setPage} />
        </>
      )}
    </section>
  );
}

const EMPTY_USER: NewUser = { email: "", name: "", role: "staff", password: "" };

function AddUserForm({ onAdd }: { onAdd: (user: NewUser) => Promise<boolean> }) {
  const [form, setForm] = useState<NewUser>(EMPTY_USER);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    if (await onAdd(form)) {
      setForm(EMPTY_USER);
    }
    setBusy(false);
  }

  return (
    <form className="inline-form card" onSubmit={handleSubmit}>
      <label>
        Email
        <input value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} />
      </label>
      <label>
        Name
        <input value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} />
      </label>
      <label>
        Role
        <select value={form.role} onChange={(event) => setForm({ ...form, role: event.target.value as Role })}>
          <option value="staff">staff</option>
          <option value="admin">admin</option>
        </select>
      </label>
      <label>
        Password
        <input
          type="password"
          autoComplete="new-password"
          value={form.password}
          onChange={(event) => setForm({ ...form, password: event.target.value })}
        />
      </label>
      <button type="submit" disabled={busy}>
        Add user
      </button>
    </form>
  );
}

function EditUserRow({
  user,
  isMe,
  onSave,
  onCancel,
}: {
  user: User;
  isMe: boolean;
  onSave: (changes: UserChanges) => Promise<void>;
  onCancel: () => void;
}) {
  const [name, setName] = useState(user.name);
  const [role, setRole] = useState<Role>(user.role);
  const [isActive, setIsActive] = useState(user.is_active);
  const [password, setPassword] = useState("");

  function handleSave() {
    // Send only what changed. An empty password box means "keep it".
    const changes: UserChanges = {};
    if (name !== user.name) changes.name = name;
    if (role !== user.role) changes.role = role;
    if (isActive !== user.is_active) changes.is_active = isActive;
    if (password !== "") changes.password = password;
    if (Object.keys(changes).length === 0) {
      onCancel();
      return;
    }
    void onSave(changes);
  }

  // The API refuses to let an admin change their own role or deactivate
  // themselves, so those controls are locked on your own row.
  const lockedTitle = isMe ? "You can't change your own role or deactivate yourself." : undefined;

  return (
    <tr className="editing">
      <td>
        <input aria-label="Name" value={name} onChange={(event) => setName(event.target.value)} />
      </td>
      <td>{user.email}</td>
      <td>
        <select
          aria-label="Role"
          value={role}
          disabled={isMe}
          title={lockedTitle}
          onChange={(event) => setRole(event.target.value as Role)}
        >
          <option value="staff">staff</option>
          <option value="admin">admin</option>
        </select>
      </td>
      <td>
        <input
          type="checkbox"
          aria-label="Active"
          checked={isActive}
          disabled={isMe}
          title={lockedTitle}
          onChange={(event) => setIsActive(event.target.checked)}
        />
      </td>
      <td>
        <input
          type="password"
          aria-label="New password"
          placeholder="New password (optional)"
          autoComplete="new-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </td>
      <td className="actions">
        <button type="button" onClick={handleSave}>
          Save
        </button>
        <button type="button" className="link" onClick={onCancel}>
          Cancel
        </button>
      </td>
    </tr>
  );
}
