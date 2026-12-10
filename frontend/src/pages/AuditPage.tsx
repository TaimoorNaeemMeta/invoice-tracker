// The audit log (admin only; main.tsx wraps this page in <AdminOnly>).
// A plain table with the four API filters and paging (SPEC.md 5.4, 12).

import { useState } from "react";

import * as api from "../api";
import type { AuditFilters } from "../api";
import { ErrorText, Pager, dateTime, useLoad } from "../ui";

const ENTITY_TYPES = ["invoice", "client", "user"];
const ACTIONS = ["create", "update", "delete", "login", "login_failed"];

export default function AuditPage() {
  const [filters, setFilters] = useState<AuditFilters>({});
  const [page, setPage] = useState(1);
  const list = useLoad(() => api.listAudit(filters, page), `${JSON.stringify(filters)}|${page}`);

  function setFilter(name: keyof AuditFilters, value: string) {
    setFilters({ ...filters, [name]: value });
    setPage(1);
  }

  const data = list.data;
  return (
    <section>
      <h1>Audit log</h1>

      <div className="toolbar">
        <label>
          Type
          <select value={filters.entity_type ?? ""} onChange={(event) => setFilter("entity_type", event.target.value)}>
            <option value="">All</option>
            {ENTITY_TYPES.map((type) => (
              <option key={type} value={type}>
                {type}
              </option>
            ))}
          </select>
        </label>
        <label>
          ID
          <input
            type="number"
            min={1}
            className="short"
            value={filters.entity_id ?? ""}
            onChange={(event) => setFilter("entity_id", event.target.value)}
          />
        </label>
        <label>
          User ID
          <input
            type="number"
            min={1}
            className="short"
            value={filters.user_id ?? ""}
            onChange={(event) => setFilter("user_id", event.target.value)}
          />
        </label>
        <label>
          Action
          <select value={filters.action ?? ""} onChange={(event) => setFilter("action", event.target.value)}>
            <option value="">All</option>
            {ACTIONS.map((action) => (
              <option key={action} value={action}>
                {action}
              </option>
            ))}
          </select>
        </label>
      </div>

      <ErrorText message={list.error} />

      {data && (
        <>
          <table>
            <thead>
              <tr>
                <th>When</th>
                <th>User</th>
                <th>Action</th>
                <th>Record</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.id}>
                  <td className="nowrap">{dateTime(row.created_at)}</td>
                  <td>
                    {row.user_email}
                    {row.user_id !== null && <span className="muted"> #{row.user_id}</span>}
                  </td>
                  <td>
                    <span className={row.action === "login_failed" ? "badge bad" : "badge"}>{row.action}</span>
                  </td>
                  <td className="nowrap">
                    {row.entity_type}
                    {row.entity_id !== null && ` #${row.entity_id}`}
                  </td>
                  <td>
                    <Details details={row.details} />
                  </td>
                </tr>
              ))}
              {data.items.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted">
                    No audit rows match.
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

// {"status": ["draft", "sent"]} -> "status: draft → sent".
// Creates show only the new value, deletes only the old one.
function Details({ details }: { details: Record<string, unknown> }) {
  const entries = Object.entries(details);
  if (entries.length === 0) {
    return <span className="muted">—</span>;
  }
  return (
    <ul className="details">
      {entries.map(([field, value]) => (
        <li key={field}>
          <strong>{field}</strong>: {describe(value)}
        </li>
      ))}
    </ul>
  );
}

function describe(value: unknown): string {
  if (Array.isArray(value) && value.length === 2) {
    const [before, after] = value;
    if (before === null) return show(after);
    if (after === null) return `${show(before)} (deleted)`;
    return `${show(before)} → ${show(after)}`;
  }
  return show(value); // e.g. "password": "changed"
}

function show(value: unknown): string {
  if (value === "") return '""';
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}
