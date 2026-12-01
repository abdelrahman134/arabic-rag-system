import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { AuditRow, Conversation, ConversationDetail, FeedbackRow, Page, Source, Usage } from "../../api/types";
import { CitationViewer } from "../../components/CitationViewer";
import { Badge, Card, Dialog, Empty, ErrorText, Input, PageTitle, Pager, Select } from "../../components/ui";
import { formatDate, pct } from "../../lib/format";
import { MessageView } from "../Chat";

export function History() {
  const { t, i18n } = useTranslation();
  const [page, setPage] = useState<Page<Conversation>>({ items: [], total: 0 });
  const [q, setQ] = useState("");
  const [deleted, setDeleted] = useState(false);
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState<ConversationDetail | null>(null);
  const [viewer, setViewer] = useState<Source | null>(null);
  const [error, setError] = useState<unknown>(null);
  const limit = 50;

  const load = useCallback(async () => {
    const p = new URLSearchParams({ limit: String(limit), offset: String(offset), include_deleted: String(deleted) });
    if (q) p.set("q", q);
    try {
      setPage(await api<Page<Conversation>>(`/admin/conversations?${p.toString()}`));
    } catch (e) {
      setError(e);
    }
  }, [q, deleted, offset]);
  useEffect(() => void load(), [load]);

  return (
    <div>
      <PageTitle>{t("nav.history")}</PageTitle>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Input className="max-w-xs" type="search" placeholder={t("history.search")} value={q} onChange={(e) => { setOffset(0); setQ(e.target.value); }} />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={deleted} onChange={(e) => setDeleted(e.target.checked)} />
          {t("history.include_deleted")}
        </label>
      </div>
      <ErrorText error={error} />
      {!page.items.length ? <Empty>{t("history.none")}</Empty> : null}
      <ul className="space-y-1.5">
        {page.items.map((c) => (
          <li key={c.id}>
            <button
              type="button"
              className="flex w-full flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-start text-sm hover:border-teal-400"
              onClick={() => void api<ConversationDetail>(`/admin/conversations/${c.id}`).then(setOpen).catch(setError)}
            >
              <span dir="auto" className="font-medium">{c.title}</span>
              <span className="flex items-center gap-2 text-xs text-slate-500">
                {c.deleted ? <Badge tone="red">{t("history.deleted")}</Badge> : null}
                <span dir="ltr">{c.username}</span> · {formatDate(c.updated_at, i18n.language)}
              </span>
            </button>
          </li>
        ))}
      </ul>
      <Pager total={page.total} limit={limit} offset={offset} onChange={setOffset} />
      <Dialog open={!!open} title={open?.title ?? ""} onClose={() => setOpen(null)} wide>
        <p className="mb-2 text-xs text-slate-500">{t("history.viewing_audited")}</p>
        <div className="space-y-3">
          {open?.messages.map((m) => <MessageView key={m.id} m={m} onCite={setViewer} readOnly />)}
        </div>
      </Dialog>
      <CitationViewer source={viewer} onClose={() => setViewer(null)} />
    </div>
  );
}

export function Audit() {
  const { t, i18n } = useTranslation();
  const [page, setPage] = useState<Page<AuditRow>>({ items: [], total: 0 });
  const [actions, setActions] = useState<string[]>([]);
  const [action, setAction] = useState("");
  const [user, setUser] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<unknown>(null);
  const limit = 100;

  useEffect(() => {
    api<string[]>("/admin/audit/actions").then(setActions).catch(setError);
  }, []);
  useEffect(() => {
    const p = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (action) p.set("action", action);
    if (user) p.set("username", user);
    api<Page<AuditRow>>(`/admin/audit?${p.toString()}`).then(setPage).catch(setError);
  }, [action, user, offset]);

  return (
    <div>
      <PageTitle>{t("nav.audit")}</PageTitle>
      <div className="mb-3 flex flex-wrap gap-2">
        <Select value={action} onChange={(e) => { setOffset(0); setAction(e.target.value); }} aria-label={t("audit.action")}>
          <option value="">{t("audit.all_actions")}</option>
          {actions.map((a) => <option key={a} value={a}>{t(`audit_actions.${a}`, { defaultValue: a })}</option>)}
        </Select>
        <Input className="max-w-xs" dir="ltr" placeholder={t("audit.user")} value={user} onChange={(e) => { setOffset(0); setUser(e.target.value); }} />
      </div>
      <ErrorText error={error} />
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
        <table className="min-w-full text-sm">
          <thead className="bg-slate-50 text-xs text-slate-500">
            <tr>
              <th className="px-3 py-2 text-start">{t("audit.time")}</th>
              <th className="px-3 py-2 text-start">{t("audit.user")}</th>
              <th className="px-3 py-2 text-start">{t("audit.action")}</th>
              <th className="px-3 py-2 text-start">{t("audit.target")}</th>
              <th className="px-3 py-2 text-start">{t("audit.details")}</th>
            </tr>
          </thead>
          <tbody>
            {page.items.map((a) => (
              <tr key={a.id} className="border-t border-slate-100 align-top">
                <td className="whitespace-nowrap px-3 py-2 text-xs">{formatDate(a.at, i18n.language)}</td>
                <td className="px-3 py-2" dir="ltr">{a.username}</td>
                <td className="px-3 py-2">{t(`audit_actions.${a.action}`, { defaultValue: a.action })}</td>
                <td className="px-3 py-2 text-xs text-slate-500" dir="ltr">{a.target_type ? `${a.target_type}:${(a.target_id ?? "").slice(0, 8)}` : ""}</td>
                <td className="px-3 py-2"><code className="break-all text-xs text-slate-600" dir="ltr">{Object.keys(a.details).length ? JSON.stringify(a.details) : ""}{a.ip ? ` · ${a.ip}` : ""}</code></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager total={page.total} limit={limit} offset={offset} onChange={setOffset} />
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <Card>
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold">
        <bdi dir="ltr">{value}</bdi>
      </div>
    </Card>
  );
}

export function UsageDashboard() {
  const { t, i18n } = useTranslation();
  const [days, setDays] = useState(30);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [feedback, setFeedback] = useState<FeedbackRow[]>([]);
  const [rating, setRating] = useState("");
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    api<Usage>(`/admin/usage?days=${days}`).then(setUsage).catch(setError);
  }, [days]);
  useEffect(() => {
    api<FeedbackRow[]>(`/admin/feedback${rating ? `?rating=${rating}` : ""}`).then(setFeedback).catch(setError);
  }, [rating]);

  const max = Math.max(1, ...(usage?.per_day.map((d) => d.questions) ?? [1]));
  return (
    <div className="space-y-4">
      <PageTitle
        actions={
          <Select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t("usage.period")}>
            {[7, 30, 90, 365].map((d) => <option key={d} value={d}>{t("usage.last_days", { n: d })}</option>)}
          </Select>
        }
      >
        {t("nav.usage")}
      </PageTitle>
      <ErrorText error={error} />
      {usage ? (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label={t("usage.questions")} value={usage.questions} />
            <Stat label={t("usage.active_users")} value={`${usage.active_users} / ${usage.users.active}`} />
            <Stat label={t("usage.not_found_rate")} value={pct(usage.not_found_rate)} />
            <Stat label={t("usage.latency")} value={usage.latency_s.p50 === null ? "—" : `${usage.latency_s.p50.toFixed(1)} / ${usage.latency_s.p95?.toFixed(1) ?? "—"} s`} />
            <Stat label={t("usage.errors")} value={pct(usage.error_rate)} />
            <Stat label={t("usage.feedback")} value={`👍 ${usage.feedback.up} · 👎 ${usage.feedback.down}`} />
            <Stat label={t("usage.documents")} value={usage.documents.total} />
            <Stat label={t("usage.languages")} value={Object.entries(usage.languages).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"} />
          </div>
          <Card>
            <h2 className="mb-2 font-semibold">{t("usage.per_day")}</h2>
            {usage.per_day.length ? (
              <div className="flex h-40 items-end gap-1 overflow-x-auto" dir="ltr" role="img" aria-label={t("usage.per_day")}>
                {usage.per_day.map((d) => (
                  <div key={d.date} className="flex min-w-6 max-w-12 flex-1 flex-col items-center gap-1" title={`${d.date}: ${d.questions}`}>
                    <div className="w-full rounded-t bg-teal-600" style={{ height: `${(d.questions / max) * 120}px` }} />
                    <span className="text-[10px] text-slate-500">{d.date.slice(5)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <Empty>{t("usage.no_data")}</Empty>
            )}
          </Card>
          <Card>
            <h2 className="mb-2 font-semibold">{t("usage.documents_by_status")}</h2>
            <div className="flex flex-wrap gap-2">
              {Object.entries(usage.documents.versions_by_status).map(([s, n]) => <Badge key={s}>{t(`status.${s}`)}: {n}</Badge>)}
            </div>
          </Card>
        </>
      ) : null}
      <Card>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">{t("usage.feedback_list")}</h2>
          <Select value={rating} onChange={(e) => setRating(e.target.value)} aria-label={t("usage.rating")}>
            <option value="">{t("usage.all_ratings")}</option>
            <option value="1">👍</option>
            <option value="-1">👎</option>
          </Select>
        </div>
        {!feedback.length ? <Empty>{t("usage.no_feedback")}</Empty> : null}
        <ul className="space-y-2">
          {feedback.map((f) => (
            <li key={f.id} className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="mb-1 flex flex-wrap justify-between gap-2 text-xs text-slate-500">
                <span>{f.rating > 0 ? "👍" : "👎"} <span dir="ltr">{f.username}</span></span>
                <span>{formatDate(f.at, i18n.language)}</span>
              </div>
              <p className="font-medium" dir="auto">{f.question}</p>
              <p className="mt-1 line-clamp-3 text-slate-600" dir="auto">{f.answer}</p>
              {f.comment ? <p className="mt-1 rounded bg-amber-50 px-2 py-1 text-amber-900" dir="auto">{f.comment}</p> : null}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
