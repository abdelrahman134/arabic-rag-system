import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { LanguageToggle } from "../components/Layout";
import { Button, ErrorText, Field, Input } from "../components/ui";

export function Login() {
  const { t } = useTranslation();
  const { login, signedOutReason } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username.trim(), password);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-dvh items-center justify-center bg-slate-50 px-4">
      <form onSubmit={(e) => void submit(e)} className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center justify-between">
          <h1 className="text-lg font-semibold text-teal-800">{t("app.name")}</h1>
          <LanguageToggle />
        </div>
        <p className="text-sm text-slate-600">{t("login.intro")}</p>
        {signedOutReason === "session_expired" ? (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800" role="status">
            {t("login.session_expired")}
          </p>
        ) : null}
        <Field label={t("login.username")}>
          <Input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required dir="ltr" />
        </Field>
        <Field label={t("login.password")}>
          <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required dir="ltr" />
        </Field>
        <ErrorText error={error} />
        <Button type="submit" className="w-full" disabled={busy || !username || !password}>
          {busy ? t("common.loading") : t("login.submit")}
        </Button>
      </form>
    </div>
  );
}

export function ChangePassword({ forced = false }: { forced?: boolean }) {
  const { t } = useTranslation();
  const { reload, logout } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (next !== confirm) {
      setError(new ApiError(422, "passwords_differ"));
      return;
    }
    try {
      await api("/auth/password", { json: { current_password: current, new_password: next } });
      setDone(true);
      await reload();
    } catch (err) {
      setError(err);
    }
  }

  return (
    <div className="mx-auto max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <h1 className="text-lg font-semibold">{t("password.title")}</h1>
      {forced ? <p className="text-sm text-amber-700">{t("password.must_change")}</p> : null}
      <p className="text-xs text-slate-500">{t("password.policy")}</p>
      <form onSubmit={(e) => void submit(e)} className="space-y-3">
        <Field label={t("password.current")}>
          <Input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required dir="ltr" />
        </Field>
        <Field label={t("password.new")}>
          <Input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required dir="ltr" />
        </Field>
        <Field label={t("password.confirm")}>
          <Input type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required dir="ltr" />
        </Field>
        <ErrorText error={error} />
        {done ? <p className="text-sm text-emerald-700">{t("password.changed")}</p> : null}
        <div className="flex gap-2">
          <Button type="submit">{t("common.save")}</Button>
          {forced ? (
            <Button variant="ghost" onClick={() => void logout()}>
              {t("nav.logout")}
            </Button>
          ) : null}
        </div>
      </form>
    </div>
  );
}
