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
