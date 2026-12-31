import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { SsbImportStatus, SsbRun, SsbSourceTest } from "../../api/types";
import { Badge, Button, Card, Dialog, Empty, ErrorText, Field, Input, PageTitle, Select, Spinner } from "../../components/ui";
import { formatBytes, formatDate } from "../../lib/format";

const BASE = "/admin/ssb-import";
const TONES = { done: "green", failed: "red", cancelled: "amber", running: "blue" } as const;
const ZONES = ["Africa/Cairo", "UTC", "Asia/Riyadh", "Asia/Dubai", "Europe/London"];

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-2 border-t border-slate-100 py-1.5 first:border-0">
      <dt className="text-slate-600">{label}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}

function minutes(seconds: number): string {
  return seconds < 90 ? `${Math.round(seconds)} s` : `${(seconds / 60).toFixed(1)} min`;
}

function total(r: SsbRun, k: "added" | "corrected" | "repeated" | "rejected"): number {
  return Object.values(r.tables).reduce((n, x) => n + (x[k] ?? 0), 0);
}

function RunLine({ run }: { run: SsbRun }) {
  const { t, i18n } = useTranslation();
  const reasons = Object.entries(run.reasons).flatMap(([table, why]) => Object.entries(why).map(([w, n]) => `${table}: ${w} (${n})`));
  return (
    <tr className="border-t border-slate-100 align-top">
      <td className="py-1.5 pe-3">{formatDate(run.started_at, i18n.language)}</td>
      <td className="pe-3">
        {t(`ssb.kind.${run.kind}`)} {run.by ? <bdi>({run.by})</bdi> : null} {run.dry_run ? <Badge>{t("ssb.dry_run")}</Badge> : null}
      </td>
      <td className="pe-3">
        <Badge tone={TONES[run.state]}>{t(`ssb.state.${run.state}`)}</Badge>
        {run.error && run.state === "failed" ? (
          <p className="mt-1 text-xs text-red-800">
            {t(`ssb.error.${run.error}`)} {run.detail ? <bdi dir="ltr">{run.detail}</bdi> : null}
          </p>
        ) : null}
        {reasons.length ? <p className="mt-1 text-xs text-slate-500" dir="ltr">{reasons.join("; ")}</p> : null}
      </td>
      {(["added", "corrected", "repeated", "rejected"] as const).map((k) => (
        <td key={k} className="pe-3"><bdi>{total(run, k).toLocaleString("en")}</bdi></td>
      ))}
      <td><bdi dir="ltr">{run.finished_at ? minutes(run.seconds) : "…"}</bdi></td>
    </tr>
  );
}

function ScheduleForm({ s, act }: { s: SsbImportStatus; act: (path: string, method?: string, json?: unknown) => Promise<void> }) {
  const { t } = useTranslation();
  const plan = s.schedule;
  const hours = plan.every_minutes % 60 === 0;
  const [kind, setKind] = useState(plan.kind);
  const [n, setN] = useState(String(hours ? plan.every_minutes / 60 : plan.every_minutes));
  const [unit, setUnit] = useState(hours ? 60 : 1);
  const [times, setTimes] = useState(plan.times.join(", "));
  const [zone, setZone] = useState(plan.zone);
  const save = (on: boolean) =>
    act("/schedule", "PUT", {
      on,
      kind,
      every_minutes: Math.round(Number(n) * unit) || 0,
      times: times.split(/[\s,،;]+/).filter(Boolean),
      zone,
    });
  return (
    <Card>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="font-semibold">{t("ssb.schedule")}</h2>
        <Badge tone={plan.on && !plan.paused ? "green" : "slate"}>{t(plan.on ? (plan.paused ? "ssb.paused" : "ssb.on") : "ssb.off")}</Badge>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("ssb.how")}>
          <Select value={kind} onChange={(e) => setKind(e.target.value as "every" | "at")} className="w-full">
            <option value="every">{t("ssb.every")}</option>
            <option value="at">{t("ssb.at")}</option>
          </Select>
        </Field>
        {kind === "every" ? (
          <Field label={t("ssb.interval")}>
            <span className="flex gap-2">
              <Input type="number" min={1} value={n} onChange={(e) => setN(e.target.value)} dir="ltr" />
              <Select value={unit} onChange={(e) => setUnit(Number(e.target.value))} aria-label={t("ssb.unit")}>
                <option value={60}>{t("ssb.hours")}</option>
                <option value={1}>{t("ssb.minutes")}</option>
              </Select>
            </span>
          </Field>
        ) : (
          <Field label={t("ssb.times")} hint={t("ssb.times_hint")}>
            <Input value={times} onChange={(e) => setTimes(e.target.value)} dir="ltr" placeholder="06:00, 18:00" />
          </Field>
        )}
        <Field label={t("ssb.zone")}>
          <Select value={zone} onChange={(e) => setZone(e.target.value)} className="w-full" dir="ltr">
            {[...new Set([zone, ...ZONES])].map((z) => <option key={z}>{z}</option>)}
          </Select>
        </Field>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button onClick={() => void save(true)}>{t(plan.on ? "ssb.save" : "ssb.turn_on")}</Button>
        {plan.on ? (
          <>
            <Button variant="secondary" onClick={() => void act(plan.paused ? "/resume" : "/pause")}>{t(plan.paused ? "ssb.resume" : "ssb.pause")}</Button>
            <Button variant="ghost" onClick={() => void save(false)}>{t("ssb.turn_off")}</Button>
          </>
        ) : null}
      </div>
      {s.usual_seconds ? <p className="mt-2 text-xs text-slate-500">{t("ssb.usual")} <bdi dir="ltr">{minutes(s.usual_seconds)}</bdi></p> : null}
    </Card>
  );
}

function SourceTest({ result }: { result: SsbSourceTest }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-4 text-sm">
      <p role="status">
        <Badge tone={result.ok ? "green" : "red"}>{t(result.ok ? "ssb.test_ok" : "ssb.test_bad")}</Badge>{" "}
        {result.error ? t(`ssb.error.${result.error}`) : null} <bdi dir="ltr">{result.detail}</bdi>
      </p>
      {result.tables.map((x) => (
        <section key={x.table} dir="ltr">
          <h3 className="font-semibold">{x.table}</h3>
          {x.missing.length ? <p className="text-red-800">{t("ssb.missing")} {x.missing.join(", ")}</p> : null}
          <p className="text-xs text-slate-500">{Object.entries(x.mapping).map(([a, b]) => `${a} ← ${b}`).join(", ")}</p>
          <div className="overflow-x-auto">
            <table className="text-xs">
              <thead><tr>{x.columns.map((c) => <th key={c} className="px-2 py-1 text-start">{c}</th>)}</tr></thead>
              <tbody>
                {x.rows.map((r, i) => (
                  <tr key={i} className="border-t border-slate-100">{r.map((v, k) => <td key={k} className="whitespace-nowrap px-2 py-1">{v}</td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </div>
  );
}

export function SsbImport() {
  const { t, i18n } = useTranslation();
  const [s, setS] = useState<SsbImportStatus | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [test, setTest] = useState<SsbSourceTest | "loading" | null>(null);
  const [months, setMonths] = useState<string | null>(null);
  const load = useCallback(() => {
    api<SsbImportStatus>(BASE).then(setS).catch(setError);
  }, []);
  const busy = !!s && (s.running || s.requested);
  useEffect(() => {
    load();
    const timer = setInterval(load, busy ? 2000 : 15000);
    return () => clearInterval(timer);
  }, [load, busy]);
  const act = async (path: string, method = "POST", json?: unknown) => {
    setError(null);
    try {
      setS(await api<SsbImportStatus>(`${BASE}${path}`, { method, ...(json === undefined ? {} : { json }) }));
    } catch (e) {
      setError(e);
    }
  };
  if (!s) return <><PageTitle>{t("nav.ssb_import")}</PageTitle><ErrorText error={error} /><Spinner label={t("common.loading")} /></>;
  const current = s.running ? s.runs[0] : undefined;
  const last = s.runs.find((r) => r.finished_at && !r.dry_run);
  const kept = months ?? (s.retention_months === null ? "" : String(s.retention_months));
  return (
    <div className="space-y-4">
      <PageTitle
        actions={
          <>
            <Button disabled={busy} onClick={() => void act("/start")}>{t("ssb.import_now")}</Button>
            <Button variant="secondary" disabled={busy} onClick={() => void act("/start?dry_run=true")}>{t("ssb.dry_run")}</Button>
            {busy ? <Button variant="danger" onClick={() => void act("/cancel")}>{t("ssb.cancel")}</Button> : null}
            <Button
              variant="secondary"
              onClick={() => {
                setTest("loading");
                api<SsbSourceTest>(`${BASE}/test`, { method: "POST" }).then(setTest).catch((e: unknown) => {
                  setTest(null);
                  setError(e);
                });
              }}
            >
              {t("ssb.test")}
            </Button>
          </>
        }
      >
        {t("nav.ssb_import")}
      </PageTitle>
      <ErrorText error={error} />
      {s.warnings.map((w) => (
        <p key={w} role="alert" className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">{t(`ssb.warning.${w}`)}</p>
      ))}
      {busy ? (
        <Card>
          <Spinner label={current ? `${t(`ssb.step.${current.step || "connect"}`)} ${current.table}` : t("ssb.waiting")} />
          {current?.fetched ? <p className="mt-1 text-sm text-slate-600">{t("ssb.fetched")} <bdi dir="ltr">{current.fetched.toLocaleString("en")}</bdi></p> : null}
        </Card>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <h2 className="mb-2 font-semibold">{t("ssb.now")}</h2>
          <dl className="text-sm">
            <Row label={t("ssb.until")}><bdi dir="ltr">{s.data_until ? `${s.data_until.slice(0, 16).replace("T", " ")} (UTC)` : "—"}</bdi></Row>
            <Row label={t("ssb.last")}>
              {last ? <>{formatDate(last.finished_at, i18n.language)} <Badge tone={TONES[last.state]}>{t(`ssb.state.${last.state}`)}</Badge></> : "—"}
            </Row>
            <Row label={t("ssb.next")}>{formatDate(s.next_planned, i18n.language)}</Row>
            {s.retry_at ? <Row label={t("ssb.retry")}>{formatDate(s.retry_at, i18n.language)}</Row> : null}
            <Row label={t("ssb.rows")}>
              <bdi dir="ltr">{Object.entries(s.rows).map(([k, v]) => `${k} ${v.toLocaleString("en")}`).join(", ") || "0"}</bdi>
            </Row>
            <Row label={t("ssb.size")}><bdi dir="ltr">{formatBytes(s.data_bytes)}</bdi></Row>
            <Row label={t("ssb.free")}><bdi dir="ltr">{formatBytes(s.free_bytes)}</bdi></Row>
          </dl>
          <Button
            variant="secondary"
            className="mt-3"
            disabled={!s.can_undo || busy}
            onClick={() => window.confirm(t("ssb.confirm_undo")) && void act("/undo")}
          >
            {t("ssb.undo")}
          </Button>
        </Card>
        <ScheduleForm key={JSON.stringify(s.schedule)} s={s} act={act} />
      </div>
      <Card>
        <h2 className="mb-1 font-semibold">{t("ssb.retention")}</h2>
        <p className="mb-2 text-xs text-slate-500">{t("ssb.retention_help")}</p>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Input type="number" min={1} max={240} value={kept} placeholder="—" onChange={(e) => setMonths(e.target.value)} aria-label={t("ssb.retention")} className="max-w-28" dir="ltr" />
          <Button
            variant="secondary"
            onClick={() =>
              (kept === "" || window.confirm(t("ssb.confirm_retention", { n: kept }))) &&
              void act("/retention", "PUT", { months: kept === "" ? null : Number(kept) }).then(() => setMonths(null))
            }
          >
            {t("common.save")}
          </Button>
        </div>
      </Card>
      <Card>
        <h2 className="mb-2 font-semibold">{t("ssb.history")}</h2>
        {!s.runs.length ? <Empty>{t("ssb.none")}</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-xs text-slate-500">
                <tr>{["started", "by", "result", "added", "corrected", "repeated", "rejected", "took"].map((k) => <th key={k} className="py-1 pe-3 text-start">{t(`ssb.col.${k}`)}</th>)}</tr>
              </thead>
              <tbody>{s.runs.map((r) => <RunLine key={r.id} run={r} />)}</tbody>
            </table>
          </div>
        )}
      </Card>
      <Dialog open={test !== null} title={t("ssb.test")} onClose={() => setTest(null)} wide>
        {test === "loading" ? <Spinner label={t("common.loading")} /> : test ? <SourceTest result={test} /> : null}
      </Dialog>
    </div>
  );
}
