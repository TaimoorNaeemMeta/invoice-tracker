// Every call to the API goes through this file (SPEC.md section 11).
// It adds the login token, turns error responses into ApiError, and sends
// the user to the login page on any 401.

export const API_URL = "http://127.0.0.1:8000";

const TOKEN_KEY = "token";

export type Role = "admin" | "staff";

export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

// ---------------------------------------------------------------- token

// sessionStorage: a refresh keeps you logged in, closing the tab logs you out.
export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  sessionStorage.removeItem(TOKEN_KEY);
}

// What to do on a 401. auth.tsx replaces this with "forget the user and go
// to /login" through the router; the default is a full page load.
let onUnauthorized: () => void = () => {
  window.location.assign("/login");
};

export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

// ---------------------------------------------------------------- errors

export const NETWORK_ERROR = "Can't reach the API. Is 'uvicorn api:app --reload' running?";
export const FORM_ERROR = "Please check the form.";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// The text to show in red for an error from request().
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return NETWORK_ERROR;
}

async function readDetail(response: Response): Promise<string> {
  // 400, 404 and 409 carry {"detail": "<message>"}. A 422 carries FastAPI's
  // own list, which isn't meant for people, so the page shows FORM_ERROR.
  if (response.status === 422) {
    return FORM_ERROR;
  }
  try {
    const body = await response.json();
    if (typeof body.detail === "string") {
      return body.detail;
    }
  } catch {
    // Not JSON: fall through to a general message.
  }
  return `Something went wrong (error ${response.status}).`;
}

// ---------------------------------------------------------------- requests

interface Options {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  // POST /auth/login answers 401 for a wrong password. That must show the
  // message, not log the user out, so login turns this off.
  redirectOn401?: boolean;
}

// Send a request and return the raw Response (the CSV export needs it).
export async function send(path: string, options: Options = {}): Promise<Response> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let response: Response;
  try {
    response = await fetch(API_URL + path, {
      method: options.method ?? "GET",
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, NETWORK_ERROR);
  }

  if (response.status === 401 && options.redirectOn401 !== false) {
    clearToken();
    onUnauthorized();
  }
  if (!response.ok) {
    throw new ApiError(response.status, await readDetail(response));
  }
  return response;
}

// Send a request and return the JSON body.
export async function request<T>(path: string, options: Options = {}): Promise<T> {
  const response = await send(path, options);
  return (await response.json()) as T;
}

// ---------------------------------------------------------------- auth

export function login(email: string, password: string): Promise<LoginResponse> {
  return request<LoginResponse>("/auth/login", {
    method: "POST",
    body: { email, password },
    redirectOn401: false,
  });
}

export function getMe(): Promise<User> {
  return request<User>("/auth/me");
}

// ---------------------------------------------------------------- paging

// Every list endpoint answers in this shape (SPEC.md section 5.2).
export interface Paged<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
  pages: number;
}

// Build "?a=1&b=x", leaving out empty values.
function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

// ---------------------------------------------------------------- users (admin only)

export interface NewUser {
  email: string;
  name: string;
  role: Role;
  password: string;
}

export type UserChanges = Partial<{ name: string; role: Role; is_active: boolean; password: string }>;

export function listUsers(page: number): Promise<Paged<User>> {
  return request<Paged<User>>(`/users${query({ page })}`);
}

export function createUser(user: NewUser): Promise<User> {
  return request<User>("/users", { method: "POST", body: user });
}

export function updateUser(id: number, changes: UserChanges): Promise<User> {
  return request<User>(`/users/${id}`, { method: "PATCH", body: changes });
}

// ---------------------------------------------------------------- clients

export interface Client {
  id: number;
  name: string;
  email: string;
  invoice_count: number;
  created_at: string;
  updated_at: string;
}

export type ClientChanges = Partial<{ name: string; email: string }>;

export function listClients(q: string, page: number, pageSize?: number): Promise<Paged<Client>> {
  return request<Paged<Client>>(`/clients${query({ q, page, page_size: pageSize })}`);
}

export function createClient(name: string, email: string): Promise<Client> {
  return request<Client>("/clients", { method: "POST", body: { name, email } });
}

export function updateClient(id: number, changes: ClientChanges): Promise<Client> {
  return request<Client>(`/clients/${id}`, { method: "PATCH", body: changes });
}

export function deleteClient(id: number): Promise<Client> {
  return request<Client>(`/clients/${id}`, { method: "DELETE" });
}

// ---------------------------------------------------------------- audit log (admin only)

export interface AuditRow {
  id: number;
  created_at: string;
  user_id: number | null;
  user_email: string;
  action: string;
  entity_type: string;
  entity_id: number | null;
  // {"field": [old, new]}, or {"password": "changed"}.
  details: Record<string, unknown>;
}

export interface AuditFilters {
  entity_type?: string;
  entity_id?: string;
  user_id?: string;
  action?: string;
}

export function listAudit(filters: AuditFilters, page: number): Promise<Paged<AuditRow>> {
  return request<Paged<AuditRow>>(`/audit${query({ ...filters, page })}`);
}

// Every client, for the drop-downs: fetched 100 at a time until done.
export async function allClients(): Promise<Client[]> {
  const clients: Client[] = [];
  for (let page = 1; ; page++) {
    const result = await listClients("", page, 100);
    clients.push(...result.items);
    if (page >= result.pages) return clients;
  }
}

// ---------------------------------------------------------------- invoices

export type Status = "draft" | "sent" | "paid" | "void";
export const STATUSES: Status[] = ["draft", "sent", "paid", "void"];

export interface Invoice {
  id: number;
  number: string;
  client: { id: number; name: string };
  issue_date: string;
  due_date: string;
  amount_pence: number;
  amount_display: string;
  description: string;
  status: Status;
  is_overdue: boolean;
  created_by: { id: number; name: string };
  created_at: string;
  updated_at: string;
}

// The list also carries the total and overdue count over ALL matching invoices.
export interface InvoiceList extends Paged<Invoice> {
  total_pence: number;
  total_display: string;
  overdue_count: number;
}

// Filter values exactly as in the URL; "" means "not set".
export interface InvoiceFilters {
  q: string;
  status: string; // a Status or "overdue"
  client_id: string;
  issued_from: string;
  issued_to: string;
}

// The amount is a string ("1200.00"): the page never does money maths.
export type InvoiceFields = Partial<{
  client_id: number;
  amount: string;
  issue_date: string;
  due_date: string;
  description: string;
  status: Status;
}>;

export function listInvoices(filters: InvoiceFilters, page: number): Promise<InvoiceList> {
  return request<InvoiceList>(`/invoices${query({ ...filters, page })}`);
}

export function getInvoice(id: number): Promise<Invoice> {
  return request<Invoice>(`/invoices/${id}`);
}

export function createInvoice(fields: InvoiceFields): Promise<Invoice> {
  return request<Invoice>("/invoices", { method: "POST", body: fields });
}

export function updateInvoice(id: number, changes: InvoiceFields): Promise<Invoice> {
  return request<Invoice>(`/invoices/${id}`, { method: "PATCH", body: changes });
}

export function deleteInvoice(id: number): Promise<Invoice> {
  return request<Invoice>(`/invoices/${id}`, { method: "DELETE" });
}

// Download the CSV for these filters. A plain link can't send the token,
// so fetch it and save it through a Blob. The file name comes from the
// Content-Disposition header (the API exposes it through CORS).
export async function exportInvoices(filters: InvoiceFilters): Promise<void> {
  const response = await send(`/invoices/export.csv${query({ ...filters })}`);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const filename = /filename="([^"]+)"/.exec(disposition)?.[1] ?? "invoices.csv";
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
