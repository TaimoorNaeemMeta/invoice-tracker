// Clients: list, search, paging, add, and inline edit (SPEC.md section 11).
// Delete is shown only to admins; the API refuses staff anyway.

import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import * as api from "../api";
import type { Client, ClientChanges } from "../api";
import { useAuth } from "../auth";
import { ErrorText, Pager, useLoad } from "../ui";

export default function ClientsPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useLoad(() => api.listClients(q, page), `${q}|${page}`);

  // The message from the last add, save or delete. Cleared on the next try.
  const [actionError, setActionError] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);

  // A delete can empty the last page: step back to the new last page.
  const data = list.data;
  useEffect(() => {
    if (data && data.items.length === 0 && page > 1) {
      setPage(Math.max(data.pages, 1));
    }
  }, [data, page]);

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

  async function handleDelete(client: Client) {
    await run(() => api.deleteClient(client.id));
  }

  return (
    <section>
      <h1>Clients</h1>

      <AddClientForm onAdd={(name, email) => run(() => api.createClient(name, email))} />

      <div className="toolbar">
        <input
          type="search"
          placeholder="Search name or email"
          aria-label="Search clients"
          value={q}
          onChange={(event) => {
            setQ(event.target.value);
            setPage(1);
          }}
        />
      </div>

      <ErrorText message={actionError} />
      <ErrorText message={list.error} />

      {data && (
        <>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th className="num">Invoices</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {data.items.map((client) =>
                editingId === client.id ? (
                  <EditClientRow
                    key={client.id}
                    client={client}
                    onCancel={() => {
                      setEditingId(null);
                      setActionError("");
                    }}
                    onSave={async (changes) => {
                      const saved = await run(() => api.updateClient(client.id, changes));
                      if (saved) setEditingId(null);
                    }}
                  />
                ) : (
                  <tr key={client.id}>
                    <td>{client.name}</td>
                    <td>{client.email || <span className="muted">—</span>}</td>
                    <td className="num">{client.invoice_count}</td>
                    <td className="actions">
                      <button
                        type="button"
                        className="link"
                        onClick={() => {
                          setEditingId(client.id);
                          setActionError("");
                        }}
                      >
                        Edit
                      </button>
                      {isAdmin && (
                        <button type="button" className="link danger" onClick={() => handleDelete(client)}>
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                ),
              )}
              {data.items.length === 0 && (
                <tr>
                  <td colSpan={4} className="muted">
                    {q ? "No clients match your search." : "No clients yet."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <Pager page={page} pages={data.pages} onPage={setPage} />
        </>
      )}
    </section>
  );
}

function AddClientForm({ onAdd }: { onAdd: (name: string, email: string) => Promise<boolean> }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    // Keep what was typed if the API says no, so it can be corrected.
    if (await onAdd(name, email)) {
      setName("");
      setEmail("");
    }
    setBusy(false);
  }

  return (
    <form className="inline-form card" onSubmit={handleSubmit}>
      <label>
        Name
        <input value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      <label>
        Email (optional)
        <input value={email} onChange={(event) => setEmail(event.target.value)} />
      </label>
      <button type="submit" disabled={busy}>
        Add client
      </button>
    </form>
  );
}

function EditClientRow({
  client,
  onSave,
  onCancel,
}: {
  client: Client;
  onSave: (changes: ClientChanges) => Promise<void>;
  onCancel: () => void;
}) {
  const [name, setName] = useState(client.name);
  const [email, setEmail] = useState(client.email);

  function handleSave() {
    // Send only what changed (PATCH).
    const changes: ClientChanges = {};
    if (name !== client.name) changes.name = name;
    if (email !== client.email) changes.email = email;
    if (Object.keys(changes).length === 0) {
      onCancel();
      return;
    }
    void onSave(changes);
  }

  return (
    <tr className="editing">
      <td>
        <input aria-label="Name" value={name} onChange={(event) => setName(event.target.value)} />
      </td>
      <td>
        <input aria-label="Email" value={email} onChange={(event) => setEmail(event.target.value)} />
      </td>
      <td className="num">{client.invoice_count}</td>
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
