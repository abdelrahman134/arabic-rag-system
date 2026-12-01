import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { api, ensureFresh, serverLogout, tokens } from "../api/client";
import type { Me } from "../api/types";
import { applyLanguage, storedLanguage } from "../i18n";

export interface AuthState {
  me: Me | null;
  loading: boolean;
  /** why the user was signed out (e.g. session_expired), shown on the login page */
  signedOutReason: string | null;
  config: {
    ui_default_language: "ar" | "en";
    digit_style: "western" | "arabic_indic";
    document_delete_mode?: "hard" | "trash";
    trash_retention_days?: number;
  };
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  reload: () => Promise<void>;
  can: (permission: string) => boolean;
}

export const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [signedOutReason, setSignedOutReason] = useState<string | null>(null);
  const [config, setConfig] = useState<AuthState["config"]>({
    ui_default_language: "ar",
    digit_style: "western",
  });

  const reload = useCallback(async () => {
    const m = await api<Me>("/auth/me");
    setMe(m);
    if (m.ui_language) applyLanguage(m.ui_language);
  }, []);

  useEffect(() => {
    tokens.onLogout((reason) => {
      setMe(null);
      setSignedOutReason(reason);
    });
    void (async () => {
      try {
        const cfg = await api<AuthState["config"]>("/config");
        setConfig(cfg);
        if (!storedLanguage()) applyLanguage(cfg.ui_default_language);
        else applyLanguage(storedLanguage() ?? cfg.ui_default_language);
        if (tokens.maybeSignedIn() && (await ensureFresh())) await reload();
      } catch {
        /* not logged in or API down: show the login page */
      } finally {
        setLoading(false);
      }
    })();
  }, [reload]);

  const login = useCallback(
    async (username: string, password: string) => {
      const t = await api<{ access_token: string }>("/auth/login", {
        json: { username, password },
      });
      tokens.set(t.access_token);
      setSignedOutReason(null);
      await reload();
    },
    [reload],
  );

  const logout = useCallback(async () => {
    try {
      await serverLogout();
    } finally {
      setMe(null);
      setSignedOutReason(null);
    }
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      me,
      loading,
      signedOutReason,
      config,
      login,
      logout,
      reload,
      can: (p: string) => !!me?.permissions.includes(p),
    }),
    [me, loading, signedOutReason, config, login, logout, reload],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
