import type { ReactElement } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, Route, Routes } from "react-router-dom";

import { useAuth } from "./auth/AuthContext";
import { Layout, RequirePermission, visibleNav } from "./components/Layout";
import { Spinner } from "./components/ui";
import { Chat } from "./pages/Chat";
import { DocumentPage, Documents } from "./pages/Documents";
import { ChangePassword, Login } from "./pages/Login";
import { Evaluation, Settings } from "./pages/admin/Evaluation";
import { Audit, History, UsageDashboard } from "./pages/admin/Monitoring";
import { Quality } from "./pages/admin/Quality";
import { SsbImport } from "./pages/admin/SsbImport";
import { Roles, Users } from "./pages/admin/Users";

export function App() {
  const { me, loading, can } = useAuth();
  const { t } = useTranslation();
  if (loading) {
    return (
      <div className="flex min-h-dvh items-center justify-center">
        <Spinner label={t("common.loading")} />
      </div>
    );
  }
  if (!me) return <Login />;
  if (me.must_change_password) {
    return (
      <div className="min-h-dvh bg-slate-50 px-4 py-10">
        <ChangePassword forced />
      </div>
    );
  }
  const home = visibleNav(can)[0]?.to ?? "/documents";
  const guard = (any: string[], el: ReactElement) => <RequirePermission any={any}>{el}</RequirePermission>;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to={home} replace />} />
        <Route path="chat" element={guard(["chat", "view_own_history"], <Chat />)} />
        <Route path="chat/:id" element={guard(["chat", "view_own_history"], <Chat />)} />
        <Route path="documents" element={<Documents />} />
        <Route path="documents/:id" element={<DocumentPage />} />
        <Route path="account/password" element={<ChangePassword />} />
        <Route path="admin/users" element={guard(["manage_users"], <Users />)} />
        <Route path="admin/roles" element={guard(["manage_roles"], <Roles />)} />
        <Route path="admin/history" element={guard(["view_all_history"], <History />)} />
        <Route path="admin/audit" element={guard(["view_audit_log"], <Audit />)} />
        <Route path="admin/usage" element={guard(["view_usage_dashboard"], <UsageDashboard />)} />
        <Route path="admin/quality" element={guard(["view_usage_dashboard"], <Quality />)} />
        <Route path="admin/evaluation" element={guard(["run_evaluation", "view_evaluation"], <Evaluation />)} />
        <Route path="admin/ssb-import" element={guard(["manage_settings"], <SsbImport />)} />
        <Route path="admin/settings" element={guard(["manage_settings"], <Settings />)} />
        <Route path="*" element={<Navigate to={home} replace />} />
      </Route>
    </Routes>
  );
}
