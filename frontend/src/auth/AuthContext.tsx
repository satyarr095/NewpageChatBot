import { createContext, useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api, clearAccessToken, refreshOnce } from "../lib/apiClient";
import type { UserResponse } from "../types/api";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

export interface SignupOutcome {
  /** false when the account was created but the follow-up login did not land. */
  signedIn: boolean;
}

export interface AuthContextValue {
  status: AuthStatus;
  user: UserResponse | null;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string) => Promise<SignupOutcome>;
  logout: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<UserResponse | null>(null);

  /**
   * Session recovery. The access token is memory-only, so a reload always
   * starts with nothing; the httpOnly refresh cookie is the only thing that
   * survived. Status stays "loading" until this settles, which is what stops
   * `ProtectedRoute` from bouncing a signed-in user to the login page.
   *
   * `refreshOnce` is what makes this safe under React 19 StrictMode: the
   * effect runs twice in development, and the second run awaits the same
   * in-flight promise instead of presenting the just-rotated refresh token.
   */
  useEffect(() => {
    let active = true;

    const recover = async (): Promise<void> => {
      const session = await refreshOnce();
      if (!active) return;

      if (session === null) {
        setStatus("unauthenticated");
        return;
      }

      if (session.user !== null) {
        setUser(session.user);
        setStatus("authenticated");
        return;
      }

      // Backend did not embed the user with the tokens — ask for it.
      try {
        const me = await api.me();
        if (!active) return;
        setUser(me);
        setStatus("authenticated");
      } catch {
        if (!active) return;
        clearAccessToken();
        setUser(null);
        setStatus("unauthenticated");
      }
    };

    void recover();

    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string): Promise<void> => {
    const tokens = await api.login(email, password);
    const nextUser = tokens.user ?? (await api.me());
    setUser(nextUser);
    setStatus("authenticated");
  }, []);

  const signup = useCallback(
    async (email: string, password: string): Promise<SignupOutcome> => {
      await api.signup(email, password);
      // Signup returns 201 without tokens, so sign in straight away for a
      // seamless hand-off. If that second call is refused (rate limit, say)
      // the account still exists — tell the caller to fall back to the form.
      try {
        await login(email, password);
        return { signedIn: true };
      } catch {
        return { signedIn: false };
      }
    },
    [login],
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await api.logout();
    } catch {
      // Logging out locally matters more than the server's answer.
    } finally {
      clearAccessToken();
      setUser(null);
      setStatus("unauthenticated");
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, login, signup, logout }),
    [status, user, login, signup, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
