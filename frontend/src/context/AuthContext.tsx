import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { docketApi } from "../api/client";
import type { UserOut } from "../types/api";

interface AuthContextValue {
  token: string | null;
  user: UserOut | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  registerEmployee: (email: string, fullName: string, password: string) => Promise<void>;
  bootstrapAdmin: (email: string, fullName: string, password: string) => Promise<void>;
  logout: () => void;
}

const TOKEN_STORAGE_KEY = "docket_token";

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<UserOut | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(token));
  const verifiedTokenRef = useRef<string | null>(null);

  useEffect(() => {
    if (!token) {
      verifiedTokenRef.current = null;
      setUser(null);
      setLoading(false);
      return;
    }

    if (verifiedTokenRef.current === token) {
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    docketApi
      .me(token)
      .then((profile) => {
        if (!cancelled) {
          verifiedTokenRef.current = token;
          setUser(profile);
        }
      })
      .catch(() => {
        if (!cancelled) {
          localStorage.removeItem(TOKEN_STORAGE_KEY);
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [token]);

  const login = useCallback(async (email: string, password: string) => {
    const res = await docketApi.login(email, password);
    localStorage.setItem(TOKEN_STORAGE_KEY, res.access_token);
    verifiedTokenRef.current = res.access_token;
    setUser(res.user);
    setToken(res.access_token);
  }, []);

  const registerEmployee = useCallback(
    async (email: string, fullName: string, password: string) => {
      await docketApi.registerEmployee(email, fullName, password);
      await login(email, password);
    },
    [login]
  );

  const bootstrapAdmin = useCallback(
    async (email: string, fullName: string, password: string) => {
      await docketApi.bootstrapAdmin(email, fullName, password);
      await login(email, password);
    },
    [login]
  );

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        loading,
        login,
        registerEmployee,
        bootstrapAdmin,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return ctx;
}
