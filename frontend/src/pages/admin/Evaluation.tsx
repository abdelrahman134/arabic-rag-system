import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { EvalItem, EvalRun, EvalRunDetail, EvalSet, EvalSetDetail, SettingsPage } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, Dialog, Empty, ErrorText, Field, Input, PageTitle, Select } from "../../components/ui";
import { formatDate, pct } from "../../lib/format";
import { RolePicker } from "../Documents";

const blankItem = (): EvalItem => ({ question: "", expected_answer: "", must_contain: [], expected_files: [], expect_not_found: false, role_names: [] });
const csv = (v: string) => v.split("|").length > 1 ? [v] : v.split(/[,،]\s*/).map((x) => x.trim()).filter(Boolean);

function RunSummary({ run }: { run: EvalRun }) {
  const { t } = useTranslation();
  const s = run.summary;
  const metrics: [string, string][] = [
    ["eval.accuracy", pct(s.accuracy)],
    ["eval.not_found_correct", pct(s.not_found_correct)],
    ["eval.citation_correct", pct(s.citation_correct)],
    ["eval.language_match", pct(s.language_match)],
    ["eval.numbers_supported", pct(s.numbers_supported)],
    ["eval.false_refusals", String(s.false_refusals ?? "—")],
    ["eval.latency", s.latency_p50_ms ? `${((s.latency_p50_ms ?? 0) / 1000).toFixed(1)} s` : "—"],
  ];
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {metrics.map(([k, v]) => (
        <div key={k} className="rounded-lg bg-slate-50 px-2 py-1.5">
          <div className="text-[11px] text-slate-500">{t(k)}</div>
          <div className="font-semibold">{v}</div>
        </div>
      ))}
    </div>
  );
}

export function Evaluation() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const canRun = can("run_evaluation");
  const [sets, setSets] = useState<EvalSet[]>([]);
  const [edit, setEdit] = useState<EvalSetDetail | "new" | null>(null);
  const [draft, setDraft] = useState<{ name: string; description: string; items: EvalItem[] }>({ name: "", description: "", items: [blankItem()] });
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [run, setRun] = useState<EvalRunDetail | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      setSets(await api<EvalSet[]>("/eval/sets"));
      setRuns(await api<EvalRun[]>("/eval/runs"));
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => void load(), [load]);

  // poll while a run is active
  useEffect(() => {
    if (!runs.some((r) => r.status === "queued" || r.status === "running")) return;
    const h = setInterval(() => void load(), 4000);
    return () => clearInterval(h);
  }, [runs, load]);

  async function openSet(s: EvalSet) {
    const d = await api<EvalSetDetail>(`/eval/sets/${s.id}`);
    setEdit(d);
    setDraft({ name: d.name, description: d.description, items: d.items.length ? d.items : [blankItem()] });
  }

  async function save() {
    setError(null);
    const body = { ...draft, items: draft.items.filter((i) => i.question.trim()) };
    try {
      if (edit === "new") await api("/eval/sets", { json: body });
      else if (edit) await api(`/eval/sets/${edit.id}`, { method: "PUT", json: body });
      setEdit(null);
      await load();
    } catch (e) {
      setError(e);
    }
  }

  async function start(s: EvalSet) {
    setError(null);
    await api(`/eval/sets/${s.id}/runs`, { method: "POST" }).catch(setError);
    await load();
  }

  const setItem = (i: number, patch: Partial<EvalItem>) =>
    setDraft((d) => ({ ...d, items: d.items.map((x, j) => (j === i ? { ...x, ...patch } : x)) }));

  return (
    <div className="space-y-4">
      <PageTitle actions={canRun ? <Button onClick={() => { setEdit("new"); setDraft({ name: "", description: "", items: [blankItem()] }); }}>{t("eval.new_set")}</Button> : null}>
        {t("nav.evaluation")}
      </PageTitle>
      <p className="text-sm text-slate-600">{t("eval.intro")}</p>
      <ErrorText error={edit ? null : error} />
      {!sets.length ? <Empty>{t("eval.no_sets")}</Empty> : null}
      <div className="grid gap-3 md:grid-cols-2">
        {sets.map((s) => (
          <Card key={s.id}>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <h2 className="font-semibold" dir="auto">{s.name}</h2>
                <p className="text-xs text-slate-500">{t("eval.items", { count: s.items_count })}</p>
              </div>
              <div className="flex gap-1">
                <Button variant="secondary" onClick={() => void openSet(s)}>{canRun ? t("common.edit") : t("common.view")}</Button>
                {canRun ? <Button onClick={() => void start(s)} disabled={s.last_run?.status === "running" || s.last_run?.status === "queued"}>{t("eval.run")}</Button> : null}
              </div>
            </div>
            {s.last_run ? (
              <div className="mt-3 space-y-2">
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <Badge tone={s.last_run.status === "finished" ? "green" : s.last_run.status === "failed" || s.last_run.status === "interrupted" ? "red" : "blue"}>{t(`eval.status.${s.last_run.status}`)}</Badge>
                  <span>{s.last_run.progress} / {s.last_run.total}</span>
                  <span>{formatDate(s.last_run.started_at, i18n.language)}</span>
                </div>
                <RunSummary run={s.last_run} />
              </div>
            ) : null}
          </Card>
        ))}
      </div>

      <Card>
        <h2 className="mb-2 font-semibold">{t("eval.runs")}</h2>
        {!runs.length ? <Empty>{t("eval.no_runs")}</Empty> : null}
        <ul className="space-y-1">
          {runs.map((r) => (
            <li key={r.id}>
              <button type="button" className="flex w-full flex-wrap items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-start text-sm hover:bg-slate-50" onClick={() => void api<EvalRunDetail>(`/eval/runs/${r.id}`).then(setRun).catch(setError)}>
                <span>{sets.find((s) => s.id === r.set_id)?.name ?? r.set_id.slice(0, 8)} · {formatDate(r.started_at, i18n.language)}</span>
                <span className="flex items-center gap-2 text-xs">
                  <span dir="ltr" className="text-slate-500">{r.model}</span>
                  <Badge>{pct(r.summary.accuracy)}</Badge>
                  <Badge tone={r.status === "finished" ? "green" : "blue"}>{t(`eval.status.${r.status}`)}</Badge>
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Card>

      <Dialog open={edit !== null} title={edit === "new" ? t("eval.new_set") : draft.name} onClose={() => setEdit(null)} wide>
        <fieldset disabled={!canRun} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label={t("eval.name")}><Input dir="auto" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></Field>
            <Field label={t("eval.description")}><Input dir="auto" value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></Field>
          </div>
          <p className="text-xs text-slate-500">{t("eval.item_help")}</p>
          {draft.items.map((it, i) => (
            <div key={i} className="space-y-2 rounded-lg border border-slate-200 p-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-500">#{i + 1}</span>
                <Button variant="ghost" onClick={() => setDraft((d) => ({ ...d, items: d.items.filter((_, j) => j !== i) }))}>{t("common.delete")}</Button>
              </div>
              <Field label={t("eval.question")}><Input dir="auto" value={it.question} onChange={(e) => setItem(i, { question: e.target.value })} /></Field>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={it.expect_not_found} onChange={(e) => setItem(i, { expect_not_found: e.target.checked, must_contain: [], expected_files: [] })} />
                {t("eval.expect_not_found")}
              </label>
              {!it.expect_not_found ? (
                <div className="grid gap-2 sm:grid-cols-3">
                  <Field label={t("eval.expected_answer")}><Input dir="auto" value={it.expected_answer} onChange={(e) => setItem(i, { expected_answer: e.target.value })} /></Field>
                  <Field label={t("eval.must_contain")} hint={t("eval.must_contain_hint")}><Input dir="auto" value={it.must_contain.join(", ")} onChange={(e) => setItem(i, { must_contain: csv(e.target.value) })} /></Field>
                  <Field label={t("eval.expected_files")}><Input dir="auto" value={it.expected_files.join(", ")} onChange={(e) => setItem(i, { expected_files: csv(e.target.value) })} /></Field>
                </div>
              ) : null}
              <details>
                <summary className="cursor-pointer text-xs text-slate-600">{t("eval.ask_as_roles")}</summary>
                <div className="mt-2"><RolePicker value={it.role_names} onChange={(r) => setItem(i, { role_names: r })} /></div>
              </details>
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setDraft((d) => ({ ...d, items: [...d.items, blankItem()] }))}>+ {t("eval.add_question")}</Button>
            <Button onClick={() => void save()} disabled={!draft.name.trim()}>{t("common.save")}</Button>
            {edit !== "new" && edit ? (
              <Button variant="danger" onClick={() => { if (window.confirm(t("eval.confirm_delete"))) void api(`/eval/sets/${edit.id}`, { method: "DELETE" }).then(() => { setEdit(null); void load(); }).catch(setError); }}>
                {t("common.delete")}
              </Button>
            ) : null}
          </div>
          <ErrorText error={error} />
        </fieldset>
      </Dialog>

      <Dialog open={!!run} title={t("eval.run_detail")} onClose={() => setRun(null)} wide>
        {run ? (
          <div className="space-y-3">
            <p className="text-xs text-slate-500" dir="ltr">{run.model}</p>
            {run.error ? <p className="text-sm text-red-700">{run.error}</p> : null}
            <RunSummary run={run} />
            <div className="overflow-x-auto">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-2 py-1 text-start">{t("eval.question")}</th>
                    <th className="px-2 py-1 text-start">{t("eval.answer")}</th>
                    <th className="px-2 py-1">{t("eval.result")}</th>
                  </tr>
                </thead>
                <tbody>
                  {run.rows.map((r, i) => (
                    <tr key={i} className="border-t border-slate-100 align-top">
                      <td className="px-2 py-1.5" dir="auto">{String(r.question)}</td>
                      <td className="px-2 py-1.5 text-slate-600" dir="auto">{String(r.answer ?? "")}</td>
                      <td className="px-2 py-1.5 text-center">{r.correct ? <Badge tone="green">✓</Badge> : <Badge tone="red">✗</Badge>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}
      </Dialog>
    </div>
  );
}

export function Settings() {
  const { t } = useTranslation();
  const [page, setPage] = useState<SettingsPage | null>(null);
  const [draft, setDraft] = useState<SettingsPage["editable"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    api<SettingsPage>("/admin/settings").then((p) => { setPage(p); setDraft(p.editable); }).catch(setError);
  }, []);

  async function save() {
    if (!draft) return;
    setError(null);
    setSaved(false);
    try {
      const p = await api<SettingsPage>("/admin/settings", { method: "PUT", json: draft });
      setPage(p);
      setDraft(p.editable);
      setSaved(true);
    } catch (e) {
      setError(e);
    }
  }

  if (!page || !draft) return <ErrorText error={error} />;
  return (
    <div className="space-y-4">
      <PageTitle>{t("nav.settings")}</PageTitle>
      <Card className="space-y-3">
        <h2 className="font-semibold">{t("settings.runtime")}</h2>
        <RolePicker value={draft.default_document_roles} onChange={(r) => setDraft({ ...draft, default_document_roles: r })} />
        <p className="-mt-1 text-xs text-slate-500">{t("settings.default_roles_hint")}</p>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={t("settings.ui_default_language")}>
            <Select value={draft.ui_default_language} onChange={(e) => setDraft({ ...draft, ui_default_language: e.target.value as "ar" | "en" })}>
              <option value="ar">العربية</option>
              <option value="en">English</option>
            </Select>
          </Field>
          <Field label={t("settings.digit_style")}>
            <Select value={draft.digit_style} onChange={(e) => setDraft({ ...draft, digit_style: e.target.value as "western" | "arabic_indic" })}>
              <option value="western">0123456789</option>
              <option value="arabic_indic">٠١٢٣٤٥٦٧٨٩</option>
            </Select>
          </Field>
          <Field label={t("settings.history_turns")}>
            <Input type="number" min={0} max={50} value={draft.history_turns} onChange={(e) => setDraft({ ...draft, history_turns: Number(e.target.value) })} />
          </Field>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={draft.admin_can_view_deleted_history} onChange={(e) => setDraft({ ...draft, admin_can_view_deleted_history: e.target.checked })} />
          {t("settings.admin_can_view_deleted_history")}
        </label>
        <ErrorText error={error} />
        {saved ? <p className="text-sm text-emerald-700">{t("settings.saved")}</p> : null}
        <Button onClick={() => void save()}>{t("common.save")}</Button>
      </Card>
      <Card>
        <h2 className="mb-2 font-semibold">{t("settings.effective")}</h2>
        <p className="mb-2 text-xs text-slate-500">{t("settings.effective_hint")}</p>
        <pre className="overflow-x-auto rounded-lg bg-slate-50 p-3 text-xs" dir="ltr">{JSON.stringify(page.effective, null, 2)}</pre>
      </Card>
    </div>
  );
}
