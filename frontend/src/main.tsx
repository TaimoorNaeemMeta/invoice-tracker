// Router setup (SPEC.md section 11). Every route except /login needs a
// token; /users and /audit show "Admin only." to staff.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Navigate, Outlet, Route, Routes } from "react-router-dom";

import "./App.css";
import { AdminOnly, AuthProvider, RequireLogin, useAuth } from "./auth";
import AuditPage from "./pages/AuditPage";
import ClientsPage from "./pages/ClientsPage";
import InvoiceFormPage from "./pages/InvoiceFormPage";
import InvoicesPage from "./pages/InvoicesPage";
import LoginPage from "./pages/LoginPage";
import UsersPage from "./pages/UsersPage";

// The frame around every logged-in page: nav links and who is logged in.
function Layout() {
  const { user, logOut } = useAuth();
  const isAdmin = user?.role === "admin";
  return (
    <>
      <header className="topbar">
        <nav>
          <NavLink to="/invoices">Invoices</NavLink>
          <NavLink to="/clients">Clients</NavLink>
          {/* Hidden for staff only for convenience; the API enforces it. */}
          {isAdmin && <NavLink to="/users">Users</NavLink>}
          {isAdmin && <NavLink to="/audit">Audit</NavLink>}
        </nav>
        <div className="who">
          <span>
            {user?.name} ({user?.role})
          </span>
          <button type="button" className="link" onClick={logOut}>
            Log out
          </button>
        </div>
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}

function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireLogin />}>
        <Route element={<Layout />}>
          <Route path="/invoices" element={<InvoicesPage />} />
          <Route path="/invoices/new" element={<InvoiceFormPage />} />
          <Route path="/invoices/:id" element={<InvoiceFormPage />} />
          <Route path="/clients" element={<ClientsPage />} />
          <Route path="/users" element={<AdminOnly><UsersPage /></AdminOnly>} />
          <Route path="/audit" element={<AdminOnly><AuditPage /></AdminOnly>} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/invoices" replace />} />
    </Routes>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
