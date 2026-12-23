"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import {
  api,
  refreshAccessTokenSingleFlight,
  setAccessToken,
  setTokenRefreshListener,
} from "./api";
import type { AuthResponse, User } from "./types";

interface AuthContextValue {
  user: User | null;
  token: string | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<User>;
  signup: (email: string, password: string, name: string) => Promise<User>;
  logout: () => Promise<void>;
  applyAuth: (auth: AuthResponse) => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  const applyAuth = useCallback((auth: AuthResponse) => {
    setAccessToken(auth.token);
    setToken(auth.token);
    setUser(auth.user);
  }, []);

  useEffect(() => {
    setTokenRefreshListener((auth) => {
      if (auth) {
        setToken(auth.token);
        setUser(auth.user);
      } else {
        setToken(null);
        setUser(null);
      }
    });

    // Attempt silent session restore from HttpOnly refresh cookie
    refreshAccessTokenSingleFlight().finally(() => {
      setReady(true);
    });

    return () => {
      setTokenRefreshListener(null);
    };
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const auth = await api.login({ email, password });
      applyAuth(auth);
      return auth.user;
    },
    [applyAuth]
  );

  const signup = useCallback(
    async (email: string, password: string, name: string) => {
      const auth = await api.signup({ email, password, name });
      applyAuth(auth);
      return auth.user;
    },
    [applyAuth]
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setAccessToken(null);
      setToken(null);
      setUser(null);
    }
  }, []);

  return (
    <AuthContext.Provider value={{ user, token, ready, login, signup, logout, applyAuth }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
