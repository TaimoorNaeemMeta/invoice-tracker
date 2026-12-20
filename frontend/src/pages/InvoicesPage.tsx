// Invoices: search, filters, table, paging, filtered total and Export CSV
// (SPEC.md section 11). The filters live in the URL query string, so a
// refresh, or the Back button, keeps them.

import { useEffect, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import * as api from "../api";
import type { Client, Invoice, InvoiceFilters } from "../api";
import { useAuth } from "../auth";
import { ErrorText, Pager, useLoad } from "../ui";

const FILTER_NAMES: (keyof InvoiceFilters)[] = ["q", "status", "client_id", "issued_from", "issued_to"];

export default function InvoicesPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const location = useLocation();
  const [params, setParams] = useSearchParams();

  const filters: InvoiceFilters = {
    q: params.get("q") ?? "",
    status: params.get("status") ?? "",
    client_id: params.get("client_id") ?? "",
    issued_from: params.get("issued_from") ?? "",
    issued_to: params.get("issued_to") ?? "",
  };
  const page = Math.max(Number(params.get("page")) || 1, 1);

  const list = useLoad(() => api.listInvoices(filters, page), params.toString());
  const [clients, setClients] = useState<Client[]>([]);
  const [actionError, setActionError] = useState("");
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    api.allClients().then(setClients, (err) => setActionError(api.errorMessage(err)));
  }, []);

  // A delete can empty the last page: step back to the new last page.
  const data = list.data;
  useEffect(() => {
    if (data && data.items.length === 0 && page > 1) {
      setPage(Math.max(data.pages, 1));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  // Write the filters and page into the URL. replace: typing in the search
  // box shouldn't add a history entry per letter.
  function update(changes: Partial<InvoiceFilters> & { page?: number }) {
    const next = new URLSearchParams();
    const merged = { ...filters, page: 1, ...changes };
    for (const name of FILTER_NAMES) {
      if (merged[name]) next.set(name, merged[name]);
    }
    if (merged.page > 1) next.set("page", String(merged.page));
    setParams(next, { replace: true });
  }

  function setFilter(name: keyof InvoiceFilters, value: string) {
    update({ [name]: value, page: 1 });
  }

  function setPage(newPage: number) {
    update({ page: newPage });
  }

  async function handleExport() {
    setActionError("");
    setExporting(true);
    try {
      await api.exportInvoices(filters);
    } catch (err) {
      setActionError(api.errorMessage(err));
    }
    setExporting(false);
  }

  async function handleDelete(invoice: Invoice) {
    // Deleted numbers are never given out again, so ask first.
    if (!window.confirm(`Delete ${invoice.number}? This can't be undone.`)) {
      return;
    }
    setActionError("");
    try {
      await api.deleteInvoice(invoice.id);
      list.reload();
    } catch (err) {
      setActionError(api.errorMessage(err));
    }
  }

  const anyFilter = FILTER_NAMES.some((name) => filters[name]);
  // The form links back here with the same filters.
  const back = { back: location.search };

  return (
    <section>
      <div className="title-row">
        <h1>Invoices</h1>
        <div className="buttons">
          <button type="button" className="secondary" onClick={handleExport} disabled={exporting}>
            {exporting ? "Exporting…" : "Export CSV"}
          </button>
          <Link className="button" to="/invoices/new" state={back}>
            New invoice
          </Link>
        </div>
      </div>

      <div className="toolbar">
        <input
          type="search"
          placeholder="Search number, client or description"
          aria-label="Search invoices"
          value={filters.q}
          onChange={(event) => setFilter("q", event.target.value)}
        />
        <label>
          Status
          <select value={filters.status} onChange={(event) => setFilter("status", event.target.value)}>
            <option value="">All</option>
            {api.STATUSES.map((status) => (
              <option key={status} value={status}>
                {status}
              </option>
            ))}
            <option value="overdue">Overdue</option>
          </select>
        </label>
        <label>
          Client
          <select value={filters.client_id} onChange={(event) => setFilter("client_id", event.target.value)}>
            <option value="">All</option>
            {clients.map((client) => (
              <option key={client.id} value={client.id}>
                {client.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Issued from
          <input type="date" value={filters.issued_from} onChange={(event) => setFilter("issued_from", event.target.value)} />
        </label>
        <label>
          to
          <input type="date" value={filters.issued_to} onChange={(event) => setFilter("issued_to", event.target.value)} />
        </label>
        {anyFilter && (
          <button type="button" className="link" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
            Clear filters
          </button>
        )}
      </div>

      <ErrorText message={actionError} />
      <ErrorText message={list.error} />

      {data && (
        <>
          <table>
            <thead>
              <tr>
                <th>Number</th>
                <th>Client</th>
                <th>Issue</th>
                <th>Due</th>
                <th>Status</th>
                <th className="num">Amount</th>
                <th>Created by</th>
                {isAdmin && <th aria-label="Actions" />}
              </tr>
            </thead>
            <tbody>
              {data.items.map((invoice) => (
                <tr key={invoice.id}>
                  <td className="nowrap">
                    <Link to={`/invoices/${invoice.id}`} state={back}>
                      {invoice.number}
                    </Link>
                  </td>
                  <td>{invoice.client.name}</td>
                  <td className="nowrap">{invoice.issue_date}</td>
                  <td className="nowrap">{invoice.due_date}</td>
                  <td className="nowrap">
                    {invoice.status}
                    {invoice.is_overdue && <span className="badge bad">Overdue</span>}
                  </td>
                  <td className="num nowrap">{invoice.amount_display}</td>
                  <td>{invoice.created_by.name}</td>
                  {isAdmin && (
                    <td className="actions">
                      {/* Only drafts can be deleted; the API refuses the rest. */}
                      {invoice.status === "draft" && (
                        <button type="button" className="link danger" onClick={() => handleDelete(invoice)}>
                          Delete
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
              {data.items.length === 0 && (
                <tr>
                  <td colSpan={isAdmin ? 8 : 7} className="muted">
                    {anyFilter ? "No invoices match these filters." : "No invoices yet."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <div className="list-footer">
            <Pager page={page} pages={data.pages} onPage={setPage} />
            <span>
              {anyFilter ? "Filtered total" : "Total"}: <strong>{data.total_display}</strong> ({data.total}{" "}
              {data.total === 1 ? "invoice" : "invoices"}), {data.overdue_count} overdue
            </span>
          </div>
        </>
      )}
    </section>
  );
}
