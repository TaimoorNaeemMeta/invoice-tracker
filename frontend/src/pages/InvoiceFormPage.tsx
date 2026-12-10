// New and edit share one form (SPEC.md section 11). /invoices/new shows
// "New invoice"; /invoices/:id shows the number and sends only the fields
// that changed (PATCH).

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import * as api from "../api";
import type { Client, Invoice, InvoiceFields, Status } from "../api";
import { useAuth } from "../auth";
import { ErrorText } from "../ui";

// What the inputs hold. Everything is text; the API checks it.
interface FormValues {
  client_id: string;
  amount: string;
  issue_date: string;
  due_date: string;
  description: string;
  status: Status;
}

const NEW_VALUES: FormValues = {
  client_id: "",
  amount: "",
  issue_date: "",
  due_date: "",
  description: "",
  status: "draft",
};

// "£1,200.00" -> "1200.00": the amount to put back in the input. This
// only removes characters; the page never calculates with money.
function plainAmount(display: string): string {
  return display.replace(/[£,]/g, "");
}

function valuesOf(invoice: Invoice): FormValues {
  return {
    client_id: String(invoice.client.id),
    amount: plainAmount(invoice.amount_display),
    issue_date: invoice.issue_date,
    due_date: invoice.due_date,
    description: invoice.description,
    status: invoice.status,
  };
}

export default function InvoiceFormPage() {
  const { id } = useParams();
  const isNew = id === undefined;
  const { user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  // Back to the list with the filters it had (set by the Invoices page).
  const listUrl = `/invoices${(location.state as { back?: string } | null)?.back ?? ""}`;

  const [clients, setClients] = useState<Client[]>([]);
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [values, setValues] = useState<FormValues>(NEW_VALUES);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(!isNew);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.allClients().then(setClients, (err) => setError(api.errorMessage(err)));
  }, []);

  useEffect(() => {
    if (isNew) {
      setInvoice(null);
      setValues(NEW_VALUES);
      setLoading(false);
      return;
    }
    if (!/^\d+$/.test(id)) {
      setError(`no invoice with ID ${id}.`);
      setLoading(false);
      return;
    }
    setLoading(true);
    api
      .getInvoice(Number(id))
      .then((found) => {
        setInvoice(found);
        setValues(valuesOf(found));
      })
      .catch((err) => setError(api.errorMessage(err)))
      .finally(() => setLoading(false));
  }, [id, isNew]);

  function set(name: keyof FormValues, value: string) {
    setValues({ ...values, [name]: value });
  }

  // New: send what was filled in; empty dates are left out so the API's
  // defaults apply (today, and issue date + 30 days).
  // Edit: send only the fields that differ from the saved invoice.
  function fieldsToSend(): InvoiceFields {
    const before = invoice ? valuesOf(invoice) : null;
    const fields: InvoiceFields = {};
    const changed = (name: keyof FormValues) => (before ? values[name] !== before[name] : true);

    if (values.client_id !== "" && changed("client_id")) fields.client_id = Number(values.client_id);
    if (changed("amount")) fields.amount = values.amount;
    // On edit a cleared date IS sent, so the API explains why it's refused.
    if ((before || values.issue_date !== "") && changed("issue_date")) fields.issue_date = values.issue_date;
    if ((before || values.due_date !== "") && changed("due_date")) fields.due_date = values.due_date;
    if (changed("description")) fields.description = values.description;
    if (changed("status")) fields.status = values.status;
    return fields;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");
    if (values.client_id === "") {
      setError("Please choose a client.");
      return;
    }
    setBusy(true);
    try {
      if (invoice) {
        const changes = fieldsToSend();
        if (Object.keys(changes).length > 0) {
          await api.updateInvoice(invoice.id, changes);
        }
      } else {
        await api.createInvoice(fieldsToSend());
      }
      navigate(listUrl);
    } catch (err) {
      setError(api.errorMessage(err));
      setBusy(false);
    }
  }

  async function handleDelete() {
    if (!invoice || !window.confirm(`Delete ${invoice.number}? This can't be undone.`)) {
      return;
    }
    setError("");
    setBusy(true);
    try {
      await api.deleteInvoice(invoice.id);
      navigate(listUrl);
    } catch (err) {
      setError(api.errorMessage(err));
      setBusy(false);
    }
  }

  if (loading) {
    return <p className="muted">Loading…</p>;
  }
  if (!isNew && invoice === null) {
    // Not found, or the id isn't a number.
    return (
      <section>
        <ErrorText message={error} />
        <p>
          <Link to={listUrl}>Back to invoices</Link>
        </p>
      </section>
    );
  }

  const canDelete = user?.role === "admin" && invoice?.status === "draft";

  return (
    <section className="narrow">
      <p>
        <Link to={listUrl}>← Invoices</Link>
      </p>
      <h1>
        {invoice ? invoice.number : "New invoice"}
        {invoice?.is_overdue && <span className="badge bad">Overdue</span>}
      </h1>
      {invoice && (
        <p className="muted">
          Created by {invoice.created_by.name}. Amount saved: {invoice.amount_display}.
        </p>
      )}

      <form className="card" onSubmit={handleSubmit}>
        <label>
          Client
          <select value={values.client_id} onChange={(event) => set("client_id", event.target.value)}>
            <option value="">Choose a client…</option>
            {clients.map((client) => (
              <option key={client.id} value={client.id}>
                {client.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Amount (£)
          <input
            inputMode="decimal"
            placeholder="e.g. 1200.00"
            value={values.amount}
            onChange={(event) => set("amount", event.target.value)}
          />
        </label>
        <div className="row">
          <label>
            Issue date
            <input type="date" value={values.issue_date} onChange={(event) => set("issue_date", event.target.value)} />
            {isNew && <span className="hint">Empty: today</span>}
          </label>
          <label>
            Due date
            <input type="date" value={values.due_date} onChange={(event) => set("due_date", event.target.value)} />
            {isNew && <span className="hint">Empty: issue date + 30 days</span>}
          </label>
        </div>
        <label>
          Description
          <textarea
            rows={3}
            maxLength={500}
            value={values.description}
            onChange={(event) => set("description", event.target.value)}
          />
        </label>
        <label>
          Status
          <select value={values.status} onChange={(event) => set("status", event.target.value)}>
            {api.STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
          </select>
        </label>

        <ErrorText message={error} />

        <div className="buttons">
          <button type="submit" disabled={busy}>
            {isNew ? "Create invoice" : "Save"}
          </button>
          <Link to={listUrl}>Cancel</Link>
          {canDelete && (
            <button type="button" className="link danger push-right" onClick={handleDelete} disabled={busy}>
              Delete
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
