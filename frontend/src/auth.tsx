// Who is logged in (SPEC.md section 11). The token lives in sessionStorage
// (see api.ts); the user object lives here in React context.

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";

import * as api from "./api";
import type { User } from "./api";

interface AuthState {
  user: User | null;
  // True while a token from an earlier visit is being checked with /auth/me.
  checking: boolean;
  // Why that check failed, if it wasn't a 401 (e.g. the API is down).
  checkError: string | null;
  retryCheck: () => void;
  logIn: (email: string, password: string) => Promise<void>;
  logOut: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(() => api.getToken() !== null);
  const [checkError, setCheckError] = useState<string | null>(null);

  // Any 401 from the API: forget the user and go to the login page.
  useEffect(() => {
    api.setUnauthorizedHandler(() => {
      setUser(null);
      navigate("/login", { replace: true });
    });
  }, [navigate]);

  // After a page refresh the token is still in sessionStorage: load the
  // user it belongs to. A bad or expired token gives 401, handled above.
  // Any other failure says nothing about the token, so keep it and show why.
  const checkToken = useCallback(() => {
    if (api.getToken() === null) {
      return;
    }
    setChecking(true);
    setCheckError(null);
    api
      .getMe()
      .then(setUser)
      .catch((error: unknown) => {
        if (!(error instanceof api.ApiError && error.status === 401)) {
          setCheckError(api.errorMessage(error));
        }
      })
      .finally(() => setChecking(false));
  }, []);

  useEffect(checkToken, [checkToken]);

  const logIn = useCallback(async (email: string, password: string) => {
    const result = await api.login(email, password);
    api.setToken(result.access_token);
    setCheckError(null);
    setUser(result.user);
  }, []);

  const logOut = useCallback(() => {
    // There is no logout endpoint: throwing the token away is logging out.
    api.clearToken();
    setUser(null);
    navigate("/login", { replace: true });
  }, [navigate]);

  const value = useMemo(
    () => ({ user, checking, checkError, retryCheck: checkToken, logIn, logOut }),
    [user, checking, checkError, checkToken, logIn, logOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const auth = useContext(AuthContext);
  if (auth === null) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return auth;
}

// Route guard: every route except /login needs a token.
export function RequireLogin() {
  const { user, checking, checkError, retryCheck } = useAuth();
  const location = useLocation();
  if (checking) {
    return <p className="muted">Loading…</p>;
  }
  if (checkError !== null) {
    return (
      <div>
        <p className="error">{checkError}</p>
        <button type="button" onClick={retryCheck}>
          Try again
        </button>
      </div>
    );
  }
  if (user === null) {
    // Remember where they were going, so login can send them back there.
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  return <Outlet />;
}

// /users and /audit: staff see a message instead. This only hides things;
// the API itself refuses staff with 403 either way.
export function AdminOnly({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (user?.role !== "admin") {
    return <p className="error">Admin only.</p>;
  }
  return <>{children}</>;
}
