import { useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { errorMessage } from "../api";
import { useAuth } from "../auth";
import { ErrorText } from "../ui";

export default function LoginPage() {
  const { user, checking, logIn } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Where to go after logging in: the page they asked for, or the invoices.
  const from = (location.state as { from?: string } | null)?.from ?? "/invoices";

  if (checking) {
    return <p className="muted">Loading…</p>;
  }
  if (user !== null) {
    return <Navigate to={from} replace />;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await logIn(email, password);
      navigate(from, { replace: true });
    } catch (err) {
      // A wrong email or password shows the API's own message:
      // "incorrect email or password."
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <h1>Invoice Tracker</h1>
      <form onSubmit={handleSubmit} className="card">
        <label>
          Email
          <input
            type="email"
            autoComplete="username"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
            autoFocus
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        <ErrorText message={error} />
        <button type="submit" disabled={busy}>
          {busy ? "Logging in…" : "Log in"}
        </button>
      </form>
    </main>
  );
}
