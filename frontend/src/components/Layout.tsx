import { useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Outlet } from "react-router-dom";

import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { applyLanguage } from "../i18n";
import { Button } from "./ui";

export interface NavItem {
  to: string;
  key: string;
  any: string[]; // shown when the user holds one of these permissions ([] = everyone)
}

export const NAV: NavItem[] = [
  { to: "/chat", key: "nav.chat", any: ["chat", "view_own_history"] },
  { to: "/documents", key: "nav.documents", any: [] },
  { to: "/admin/users", key: "nav.users", any: ["manage_users"] },
  { to: "/admin/roles", key: "nav.roles", any: ["manage_roles"] },
  { to: "/admin/history", key: "nav.history", any: ["view_all_history"] },
  { to: "/admin/audit", key: "nav.audit", any: ["view_audit_log"] },
  { to: "/admin/usage", key: "nav.usage", any: ["view_usage_dashboard"] },
  { to: "/admin/quality", key: "nav.quality", any: ["view_usage_dashboard"] },
  { to: "/admin/evaluation", key: "nav.evaluation", any: ["run_evaluation", "view_evaluation"] },
  { to: "/admin/ssb-import", key: "nav.ssb_import", any: ["manage_settings"] },
  { to: "/admin/settings", key: "nav.settings", any: ["manage_settings"] },
];

export function visibleNav(can: (p: string) => boolean): NavItem[] {
  return NAV.filter((n) => n.any.length === 0 || n.any.some(can));
}

export function LanguageToggle() {
  const { t, i18n } = useTranslation();
  const { me } = useAuth();
  const next = i18n.language === "ar" ? "en" : "ar";
  return (
    <Button
      variant="ghost"
      onClick={() => {
        applyLanguage(next);
        if (me) void api("/auth/me", { method: "PATCH", json: { ui_language: next } }).catch(() => undefined);
      }}
      aria-label={t("nav.switch_language")}
    >
      {next === "ar" ? "العربية" : "English"}
    </Button>
  );
}

export function Layout() {
  const { t } = useTranslation();
  const { me, can, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const items = visibleNav(can);
  const link = ({ isActive }: { isActive: boolean }) =>
    `block rounded-lg px-3 py-2 text-sm font-medium ${isActive ? "bg-teal-50 text-teal-800" : "text-slate-700 hover:bg-slate-100"}`;
  return (
    <div className="flex min-h-dvh flex-col bg-slate-50">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center gap-2 px-3 py-2">
          <Button variant="ghost" className="xl:hidden" onClick={() => setOpen((v) => !v)} aria-label={t("nav.menu")} aria-expanded={open}>
            ☰
          </Button>
          <span className="me-2 truncate whitespace-nowrap font-semibold text-teal-800">{t("app.name")}</span>
          <nav className="hidden flex-1 gap-1 xl:flex" aria-label={t("nav.main")}>
            {items.map((n) => (
              <NavLink key={n.to} to={n.to} className={link}>
                {t(n.key)}
              </NavLink>
            ))}
          </nav>
          <div className="ms-auto flex shrink-0 items-center gap-1">
            <LanguageToggle />
            <NavLink to="/account/password" className="hidden rounded-lg px-2 py-1 text-sm text-slate-600 hover:bg-slate-100 sm:inline" dir="auto" title={t("password.title")}>
              {me?.display_name || me?.username}
            </NavLink>
            <Button variant="ghost" className="whitespace-nowrap" onClick={() => void logout()}>
              {t("nav.logout")}
            </Button>
          </div>
        </div>
        {open ? (
          <nav className="border-t border-slate-200 px-3 py-2 xl:hidden" aria-label={t("nav.main")}>
            {items.map((n) => (
              <NavLink key={n.to} to={n.to} className={link} onClick={() => setOpen(false)}>
                {t(n.key)}
              </NavLink>
            ))}
          </nav>
        ) : null}
      </header>
      <main className="mx-auto w-full max-w-7xl flex-1 px-3 py-4 sm:px-4">
        <Outlet />
      </main>
    </div>
  );
}

export function RequirePermission({ any, children }: { any: string[]; children: ReactNode }) {
  const { can } = useAuth();
  const { t } = useTranslation();
  if (any.length && !any.some(can)) {
    return <p className="p-6 text-center text-slate-600">{t("errors.permission_denied")}</p>;
  }
  return <>{children}</>;
}
