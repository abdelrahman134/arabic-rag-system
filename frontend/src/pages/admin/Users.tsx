import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { PermissionRow, RoleRow, UserRow } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, Dialog, ErrorText, Field, Input, PageTitle } from "../../components/ui";
import { formatDate } from "../../lib/format";

function Checks({ options, value, onChange, label }: { options: { name: string; title: string }[]; value: string[]; onChange: (v: string[]) => void; label: string }) {
  return (
    <fieldset>
      <legend className="mb-1 text-sm font-medium text-slate-700">{label}</legend>
      <div className="grid gap-1 sm:grid-cols-2">
        {options.map((o) => (
          <label key={o.name} className="flex items-start gap-2 rounded-lg border border-slate-200 px-2 py-1 text-sm">
            <input type="checkbox" className="mt-1" checked={value.includes(o.name)} onChange={(e) => onChange(e.target.checked ? [...value, o.name] : value.filter((x) => x !== o.name))} />
            <span>{o.title}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function Users() {
  const { t, i18n } = useTranslation();
  const { me } = useAuth();
  const [users, setUsers] = useState<UserRow[]>([]);
  const [roles, setRoles] = useState<RoleRow[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [edit, setEdit] = useState<UserRow | "new" | null>(null);
  const [form, setForm] = useState({ username: "", display_name: "", password: "", roles: [] as string[] });

  const load = useCallback(async () => {
    try {
      setUsers(await api<UserRow[]>("/users"));
      setRoles(await api<RoleRow[]>("/roles"));
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => void load(), [load]);

  function open(u: UserRow | "new") {
    setError(null);
    setEdit(u);
    setForm(u === "new" ? { username: "", display_name: "", password: "", roles: ["chat_user"] } : { username: u.username, display_name: u.display_name, password: "", roles: u.roles });
  }

  async function save() {
    setError(null);
    try {
      if (edit === "new") await api("/users", { json: form });
      else if (edit) {
        await api(`/users/${edit.id}`, { method: "PATCH", json: { display_name: form.display_name, roles: edit.id === me?.id ? undefined : form.roles } });
        if (form.password) await api(`/users/${edit.id}/password`, { json: { password: form.password } });
      }
      setEdit(null);
      await load();
    } catch (e) {
      setError(e);
    }
  }

  async function patch(u: UserRow, body: Record<string, unknown>) {
    setError(null);
    await api(`/users/${u.id}`, { method: "PATCH", json: body }).catch(setError);
    await load();
  }

  const roleOpts = roles.map((r) => ({ name: r.name, title: t(`roles.${r.name}`, { defaultValue: r.name }) }));
  const locked = (u: UserRow) => !!u.locked_until && new Date(u.locked_until) > new Date();

  return (
    <div>
      <PageTitle actions={<Button onClick={() => open("new")}>{t("users.add")}</Button>}>{t("nav.users")}</PageTitle>
      <ErrorText error={edit ? null : error} />
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-start text-xs text-slate-500">
            <tr>
              <th className="px-3 py-2 text-start">{t("users.username")}</th>
              <th className="hidden px-3 py-2 text-start sm:table-cell">{t("users.roles")}</th>
              <th className="px-3 py-2 text-start">{t("users.status")}</th>
              <th className="hidden px-3 py-2 text-start md:table-cell">{t("users.last_login")}</th>
              <th className="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.id} className="border-t border-slate-100">
                <td className="px-3 py-2">
                  <div className="font-medium" dir="ltr">{u.username}</div>
                  <div className="text-xs text-slate-500" dir="auto">{u.display_name}</div>
                </td>
                <td className="hidden px-3 py-2 sm:table-cell">{u.roles.map((r) => <Badge key={r}>{t(`roles.${r}`, { defaultValue: r })}</Badge>)}</td>
                <td className="space-x-1 px-3 py-2">
                  <Badge tone={u.is_active ? "green" : "slate"}>{u.is_active ? t("users.active") : t("users.inactive")}</Badge>
                  {locked(u) ? <Badge tone="red">{t("users.locked")}</Badge> : null}
                  {u.must_change_password ? <Badge tone="amber">{t("users.temp_password")}</Badge> : null}
                </td>
                <td className="hidden px-3 py-2 text-xs text-slate-500 md:table-cell">{formatDate(u.last_login_at, i18n.language)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-end">
                  <Button variant="ghost" onClick={() => open(u)}>{t("common.edit")}</Button>
                  {locked(u) ? <Button variant="ghost" onClick={() => void patch(u, { unlock: true })}>{t("users.unlock")}</Button> : null}
                  {u.id !== me?.id ? (
                    <Button variant="ghost" onClick={() => void patch(u, { is_active: !u.is_active })}>{u.is_active ? t("users.deactivate") : t("users.activate")}</Button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Dialog open={edit !== null} title={edit === "new" ? t("users.add") : t("users.edit")} onClose={() => setEdit(null)}>
        <div className="space-y-3">
          <Field label={t("users.username")}>
            <Input dir="ltr" value={form.username} disabled={edit !== "new"} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </Field>
          <Field label={t("users.display_name")}>
            <Input dir="auto" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </Field>
          <Field label={edit === "new" ? t("users.temp_password") : t("users.reset_password")} hint={t("password.policy")}>
            <Input dir="ltr" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </Field>
          {edit !== "new" && edit?.id === me?.id ? (
            <p className="text-xs text-slate-500">{t("users.own_roles_locked")}</p>
          ) : (
            <Checks label={t("users.roles")} options={roleOpts} value={form.roles} onChange={(r) => setForm({ ...form, roles: r })} />
          )}
          <ErrorText error={error} />
          <Button disabled={!form.username || !form.roles.length || (edit === "new" && !form.password)} onClick={() => void save()}>
            {t("common.save")}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

export function Roles() {
  const { t } = useTranslation();
  const [roles, setRoles] = useState<RoleRow[]>([]);
  const [perms, setPerms] = useState<PermissionRow[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [edit, setEdit] = useState<RoleRow | "new" | null>(null);
  const [form, setForm] = useState({ name: "", description: "", permissions: [] as string[] });

  const load = useCallback(async () => {
    try {
      setRoles(await api<RoleRow[]>("/roles"));
      setPerms(await api<PermissionRow[]>("/permissions"));
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => void load(), [load]);

  async function save() {
    setError(null);
    try {
      if (edit === "new") await api("/roles", { json: form });
      else if (edit) await api(`/roles/${edit.id}`, { method: "PATCH", json: { description: form.description, permissions: edit.name === "super_admin" ? undefined : form.permissions } });
      setEdit(null);
      await load();
    } catch (e) {
      setError(e);
    }
  }

  async function remove(r: RoleRow) {
    if (!window.confirm(t("roles_page.confirm_delete", { name: r.name }))) return;
    await api(`/roles/${r.id}`, { method: "DELETE" }).catch(setError);
    await load();
  }

  const permOpts = perms.map((p) => ({ name: p.name, title: t(`permissions.${p.name}`, { defaultValue: p.description }) }));

  return (
    <div>
      <PageTitle actions={<Button onClick={() => { setEdit("new"); setForm({ name: "", description: "", permissions: ["chat", "view_own_history"] }); }}>{t("roles_page.add")}</Button>}>
        {t("nav.roles")}
      </PageTitle>
      <ErrorText error={edit ? null : error} />
      <div className="grid gap-3 md:grid-cols-2">
        {roles.map((r) => (
          <Card key={r.id}>
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="font-semibold">{t(`roles.${r.name}`, { defaultValue: r.name })}</h2>
                <p className="text-xs text-slate-500" dir="auto">{r.description}</p>
              </div>
              <div className="flex gap-1">
                <Button variant="ghost" onClick={() => { setEdit(r); setForm({ name: r.name, description: r.description, permissions: r.permissions }); }}>{t("common.edit")}</Button>
                {!r.seeded && !r.users && !r.documents ? <Button variant="ghost" onClick={() => void remove(r)}>{t("common.delete")}</Button> : null}
              </div>
            </div>
            <p className="mt-2 text-xs text-slate-500">{t("roles_page.usage", { users: r.users, documents: r.documents })}</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {r.permissions.map((p) => <Badge key={p} tone="blue">{t(`permissions.${p}`, { defaultValue: p })}</Badge>)}
              {!r.permissions.length ? <span className="text-xs text-slate-400">{t("roles_page.visibility_only")}</span> : null}
            </div>
          </Card>
        ))}
      </div>
      <Dialog open={edit !== null} title={edit === "new" ? t("roles_page.add") : t("roles_page.edit")} onClose={() => setEdit(null)}>
        <div className="space-y-3">
          <Field label={t("roles_page.name")} hint={t("roles_page.name_hint")}>
            <Input dir="ltr" value={form.name} disabled={edit !== "new"} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </Field>
          <Field label={t("roles_page.description")}>
            <Input dir="auto" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
          </Field>
          {edit !== "new" && edit?.name === "super_admin" ? (
            <p className="text-xs text-slate-500">{t("roles_page.super_admin_fixed")}</p>
          ) : (
            <Checks label={t("roles_page.permissions")} options={permOpts} value={form.permissions} onChange={(p) => setForm({ ...form, permissions: p })} />
          )}
          <ErrorText error={error} />
          <Button disabled={!form.name} onClick={() => void save()}>{t("common.save")}</Button>
        </div>
      </Dialog>
    </div>
  );
}
