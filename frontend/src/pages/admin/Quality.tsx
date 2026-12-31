import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { QualityReport, QualityRow, ReviewRow } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, Empty, ErrorText, PageTitle, Select } from "../../components/ui";
import { formatDate, pct } from "../../lib/format";

function Questions({ rows, none }: { rows: QualityRow[]; none: string }) {
  const { t, i18n } = useTranslation();
  if (!rows.length) return <Empty>{none}</Empty>;
  return (
    <ul className="divide-y divide-slate-100 text-sm">
      {rows.map((r) => (
        <li key={`${r.message_id}-${r.why}`} className="flex flex-wrap items-center gap-2 py-1.5">
          <Badge tone={r.why === "error" ? "red" : undefined}>{t(`quality.why.${r.why}`)}</Badge>
          <span dir="auto" className="min-w-0 flex-1">{r.question ?? t("quality.hidden")}</span>
          {r.seconds === null ? null : <span dir="ltr" className="text-xs text-slate-500">{r.seconds} s</span>}
          <span className="text-xs text-slate-500">{formatDate(r.at, i18n.language)}</span>
        </li>
      ))}
    </ul>
  );
}

/** One disliked answer: see how it was understood, correct it, confirm it as an example. */
function Review({ row, onDone }: { row: ReviewRow; onDone: () => void }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [meaning, setMeaning] = useState<string | null>(null);
  const [understood, setUnderstood] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const run = async (f: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await f();
    } catch (e) {
      setError(e instanceof SyntaxError ? new Error(t("quality.bad_json")) : e);
    } finally {
      setBusy(false);
    }
  };
  const confirm = (m: string | null) =>
    run(async () => {
      const body = { meaning: m === null ? null : (JSON.parse(m) as unknown) };
      await api(`/admin/review/${row.message_id}/confirm`, { method: "POST", json: body });
      onDone();
    });
  return (
    <li className="rounded-lg border border-slate-200 p-3 text-sm">
      <p className="font-medium" dir="auto">{row.question}</p>
      <p className="mt-1 line-clamp-3 text-slate-600" dir="auto">{row.answer}</p>
      {row.comment ? <p className="mt-1 rounded bg-amber-50 px-2 py-1 text-amber-900" dir="auto">{row.comment}</p> : null}
      {understood ? <p className="mt-2 text-xs text-slate-500" dir="auto">{t("chat.understood")} {understood}</p> : null}
      {meaning !== null ? (
        <textarea dir="ltr" rows={6} value={meaning} onChange={(e) => setMeaning(e.target.value)} aria-label={t("quality.meaning")} className="mt-2 w-full rounded-lg border border-slate-300 p-2 font-mono text-xs" />
      ) : null}
      <div className="mt-2 flex flex-wrap gap-2">
        {meaning === null ? (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                const r = await api<{ meaning: unknown; understood: string | null }>(`/admin/review/${row.message_id}/understand`, { method: "POST" });
                setMeaning(JSON.stringify(r.meaning, null, 1));
                setUnderstood(r.understood);
              })
            }
          >
            {t("quality.see_meaning")}
          </Button>
        ) : can("manage_settings") ? (
          <Button disabled={busy} onClick={() => void confirm(meaning)}>{t("quality.confirm")}</Button>
        ) : null}
        {can("manage_settings") ? (
          <Button variant="ghost" disabled={busy} onClick={() => void confirm(null)}>{t("quality.dismiss")}</Button>
        ) : null}
      </div>
      <ErrorText error={error} />
    </li>
  );
}

export function Quality() {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [days, setDays] = useState(30);
  const [q, setQ] = useState<QualityReport | null>(null);
  const [review, setReview] = useState<ReviewRow[]>([]);
  const [error, setError] = useState<unknown>(null);
  const mayReview = can("view_all_history");
  useEffect(() => {
    api<QualityReport>(`/admin/quality?days=${days}`).then(setQ).catch(setError);
  }, [days]);
  const load = useCallback(() => {
    if (mayReview) api<ReviewRow[]>("/admin/review").then(setReview).catch(setError);
  }, [mayReview]);
  useEffect(load, [load]);
  const rows = ["questions", "not_found", "disliked", "errors", "p50_s", "p95_s"] as const;
  return (
    <div className="space-y-4">
      <PageTitle
        actions={
          <Select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t("usage.period")}>
            {[7, 30, 90, 365].map((d) => <option key={d} value={d}>{t("usage.last_days", { n: d })}</option>)}
          </Select>
        }
      >
        {t("nav.quality")}
      </PageTitle>
      <ErrorText error={error} />
      {q ? (
        <>
          <Card>
            <h2 className="mb-2 font-semibold">{t("quality.languages")}</h2>
            <table className="w-full text-sm">
              <thead className="text-xs text-slate-500">
                <tr><th /><th className="py-1 text-start">العربية</th><th className="py-1 text-start">English</th></tr>
              </thead>
              <tbody>
                {rows.map((k) => (
                  <tr key={k} className="border-t border-slate-100">
                    <td className="py-1.5 text-slate-600">{t(`quality.${k}`)}</td>
                    {(["ar", "en"] as const).map((l) => {
                      const v = q.languages[l][k];
                      return <td key={l}><bdi dir="ltr">{v === null ? "—" : k === "questions" ? v : k.endsWith("_s") ? `${v} s` : pct(v)}</bdi></td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card><h2 className="mb-2 font-semibold">{t("quality.failed")}</h2><Questions rows={q.failed} none={t("quality.none")} /></Card>
          <Card><h2 className="mb-2 font-semibold">{t("quality.slowest")}</h2><Questions rows={q.slowest} none={t("quality.none")} /></Card>
          <Card>
            <h2 className="mb-2 font-semibold">{t("quality.pages", { n: q.low_confidence_total, of: q.scanned_pages })}</h2>
            {!q.low_confidence_pages.length ? <Empty>{t("quality.none")}</Empty> : null}
            <ul className="divide-y divide-slate-100 text-sm">
              {q.low_confidence_pages.map((p) => (
                <li key={`${p.document_id}-${p.page}`} className="flex flex-wrap items-center gap-2 py-1.5">
                  <a className="text-teal-800 underline-offset-2 hover:underline" href={`/documents/${p.document_id}`} dir="auto">{p.file_name}</a>
                  {p.page ? <span className="text-slate-500">{t("chat.page", { n: p.page })}</span> : null}
                  {p.score !== null ? <span className="text-xs text-slate-500">{pct(p.score)}</span> : null}
                  {p.uncertain_numbers.length ? <span className="text-xs text-amber-800">{t("quality.uncertain")} <bdi dir="ltr">{p.uncertain_numbers.join(", ")}</bdi></span> : null}
                </li>
              ))}
            </ul>
          </Card>
        </>
      ) : null}
      {mayReview ? (
        <Card>
          <h2 className="mb-1 font-semibold">{t("quality.review")}</h2>
          <p className="mb-2 text-xs text-slate-500">{t("quality.review_help")}</p>
          {!review.length ? <Empty>{t("quality.none")}</Empty> : null}
          <ul className="space-y-2">{review.map((r) => <Review key={r.message_id} row={r} onDone={load} />)}</ul>
        </Card>
      ) : null}
    </div>
  );
}
