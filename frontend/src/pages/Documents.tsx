import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, blobUrl, download } from "../api/client";
import type { DocumentDetail, DocumentSummary, Page, RoleRow, TrashedDocument, Unit, UploadResult, Version } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, Dialog, Empty, ErrorText, Field, Input, PageTitle, Pager, Select, Spinner } from "../components/ui";
import { formatBytes, formatDate } from "../lib/format";

const STATES = ["uploaded", "parsing", "ocr", "chunking", "embedding", "ready", "failed", "needs_review"];
const BUSY = new Set(["uploaded", "parsing", "ocr", "chunking", "embedding"]);

export function StatusBadge({ v }: { v: Version | null }) {
  const { t } = useTranslation();
  if (!v) return <Badge>—</Badge>;
  const tone = v.status === "ready" ? "green" : v.status === "failed" ? "red" : v.status === "needs_review" ? "amber" : "blue";
  return (
    <Badge tone={tone}>
      {t(`status.${v.status}`)}
      {v.needs_review_units ? ` · ${t("documents.review_units", { n: v.needs_review_units })}` : ""}
    </Badge>
  );
}

export function RolePicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const { t } = useTranslation();
  const [roles, setRoles] = useState<RoleRow[]>([]);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => {
    api<RoleRow[]>("/roles").then(setRoles).catch(setError);
  }, []);
  return (
    <fieldset>
      <legend className="mb-1 text-sm font-medium text-slate-700">{t("documents.visible_to")}</legend>
      <ErrorText error={error} />
      <div className="flex flex-wrap gap-2">
        {roles.map((r) => (
          <label key={r.id} className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-2 py-1 text-sm">
            <input
              type="checkbox"
              checked={value.includes(r.name)}
              onChange={(e) => onChange(e.target.checked ? [...value, r.name] : value.filter((x) => x !== r.name))}
            />
            <span title={r.description}>{t(`roles.${r.name}`, { defaultValue: r.name })}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function UploadDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const { t } = useTranslation();
  const { can } = useAuth();
  const [files, setFiles] = useState<File[]>([]);
  const [roles, setRoles] = useState<string[]>([]);
  const [results, setResults] = useState<UploadResult[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    setError(null);
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    roles.forEach((r) => form.append("roles", r));
    try {
      setResults(await api<UploadResult[]>("/documents", { form }));
      onDone();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} title={t("documents.upload")} onClose={() => { setFiles([]); setResults(null); onClose(); }}>
      <div className="space-y-3">
        <Field label={t("documents.files")} hint={t("documents.files_hint")}>
          <input type="file" multiple onChange={(e) => setFiles(Array.from(e.target.files ?? []))} className="block w-full text-sm" />
        </Field>
        {can("set_document_visibility") ? (
          <>
            <RolePicker value={roles} onChange={setRoles} />
            <p className="text-xs text-slate-500">{t("documents.default_visibility")}</p>
          </>
        ) : null}
        <ErrorText error={error} />
        {results ? (
          <ul className="space-y-1 text-sm">
            {results.map((r, i) => (
              <li key={i} className="flex justify-between gap-2">
                <span dir="auto" className="truncate">{r.file_name}</span>
                <Badge tone={r.outcome === "rejected" ? "red" : r.outcome === "duplicate" || r.outcome === "in_trash" ? "amber" : "green"}>{t(`upload.${r.outcome}`)}</Badge>
              </li>
            ))}
          </ul>
        ) : null}
        <Button disabled={!files.length || busy} onClick={() => void submit()}>
          {busy ? t("common.loading") : t("documents.upload_n", { count: files.length })}
        </Button>
      </div>
    </Dialog>
  );
}

function TrashDialog({ open, onClose, onChange }: { open: boolean; onClose: () => void; onChange: () => void }) {
  const { t, i18n } = useTranslation();
  const [items, setItems] = useState<TrashedDocument[]>([]);
  const [error, setError] = useState<unknown>(null);
  const load = useCallback(() => {
    api<TrashedDocument[]>("/documents-trash").then(setItems).catch(setError);
  }, []);
  useEffect(() => {
    if (open) load();
  }, [open, load]);
  async function act(path: string, method: string) {
    setError(null);
    try {
      await api(path, { method });
      load();
      onChange();
    } catch (e) {
      setError(e);
    }
  }
  return (
    <Dialog open={open} title={t("trash.title")} onClose={onClose}>
      <ErrorText error={error} />
      {!items.length ? <Empty>{t("trash.empty")}</Empty> : null}
      <ul className="space-y-2">
        {items.map((d) => (
          <li key={d.id} className="rounded-lg border border-slate-200 p-3 text-sm">
            <div className="font-medium" dir="auto">{d.title}</div>
            <div className="mt-1 text-xs text-slate-500">
              {t("trash.deleted", { by: d.deleted_by ?? "—" })} <bdi>{formatDate(d.deleted_at, i18n.language)}</bdi> · {t("trash.purge_on")} <bdi>{formatDate(d.purge_at, i18n.language)}</bdi>
            </div>
            <div className="mt-2 flex gap-2">
              <Button variant="secondary" onClick={() => void act(`/documents/${d.id}/restore`, "POST")}>{t("trash.restore")}</Button>
              <Button variant="danger" onClick={() => { if (window.confirm(t("trash.confirm_permanent", { title: d.title }))) void act(`/documents/${d.id}?permanent=true`, "DELETE"); }}>
                {t("trash.delete_now")}
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}

export function Documents() {
  const { t, i18n } = useTranslation();
  const { can, config } = useAuth();
  const [page, setPage] = useState<Page<DocumentSummary>>({ items: [], total: 0 });
  const [q, setQ] = useState("");
  const [state, setState] = useState("");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<unknown>(null);
  const [upload, setUpload] = useState(false);
  const [trashOpen, setTrashOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const limit = 25;

  const load = useCallback(async () => {
    const p = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (q) p.set("q", q);
    if (state) p.set("state", state);
    try {
      setPage(await api<Page<DocumentSummary>>(`/documents?${p.toString()}`));
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }, [q, state, offset]);

  useEffect(() => {
    void load();
  }, [load]);

  // poll while something is processing
  useEffect(() => {
    const busy = page.items.some((d) => BUSY.has((d.newest ?? d.latest)?.status ?? ""));
    if (!busy) return;
    const h = setInterval(() => void load(), 5000);
    return () => clearInterval(h);
  }, [page, load]);

  return (
    <div>
      <PageTitle
        actions={
          <>
            {can("delete_document") && config.document_delete_mode === "trash" ? (
              <Button variant="secondary" onClick={() => setTrashOpen(true)}>{t("trash.title")}</Button>
            ) : null}
            {can("upload_document") ? <Button onClick={() => setUpload(true)}>{t("documents.upload")}</Button> : null}
          </>
        }
      >
        {t("nav.documents")}
      </PageTitle>
      <div className="mb-3 flex flex-wrap gap-2">
        <Input className="max-w-xs" type="search" placeholder={t("documents.search")} value={q} onChange={(e) => { setOffset(0); setQ(e.target.value); }} />
        <Select value={state} onChange={(e) => { setOffset(0); setState(e.target.value); }} aria-label={t("documents.status")}>
          <option value="">{t("documents.all_states")}</option>
          {STATES.map((s) => <option key={s} value={s}>{t(`status.${s}`)}</option>)}
        </Select>
      </div>
      <ErrorText error={error} />
      {loading ? <Spinner label={t("common.loading")} /> : null}
      {!loading && !page.items.length ? <Empty>{t("documents.none")}</Empty> : null}
      <ul className="space-y-2">
        {page.items.map((d) => {
          const v = d.newest ?? d.latest;
          return (
            <li key={d.id}>
              <Link to={`/documents/${d.id}`} className="block rounded-xl border border-slate-200 bg-white p-3 shadow-sm hover:border-teal-400">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium" dir="auto">{d.title}</span>
                  <StatusBadge v={v} />
                </div>
                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500">
                  <span dir="auto">{v?.file_name}</span>
                  <span>{t("documents.version_n", { n: v?.version_no ?? 0 })}</span>
                  <bdi>{formatDate(d.updated_at, i18n.language)}</bdi>
                  <span>{d.roles.map((r) => t(`roles.${r}`, { defaultValue: r })).join("، ")}</span>
                </div>
              </Link>
            </li>
          );
        })}
      </ul>
      <Pager total={page.total} limit={limit} offset={offset} onChange={setOffset} />
      <UploadDialog open={upload} onClose={() => setUpload(false)} onDone={() => void load()} />
      <TrashDialog open={trashOpen} onClose={() => setTrashOpen(false)} onChange={() => void load()} />
    </div>
  );
}

function UnitPreview({ unit }: { unit: Unit }) {
  const { t } = useTranslation();
  const [img, setImg] = useState<string | null>(null);
  useEffect(() => {
    if (!unit.has_image) return;
    let url: string | null = null;
    blobUrl(`/units/${unit.id}/image`).then((u) => { url = u; setImg(u); }).catch(() => setImg(null));
    return () => { if (url) URL.revokeObjectURL(url); };
  }, [unit]);
  const flags = (unit.quality_flags.quality as { reasons?: string[] } | undefined)?.reasons ?? [];
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase text-slate-500">{t("documents.original")}</h4>
        {unit.has_image ? (
          img ? <img src={img} alt={t("chat.page_image")} className="w-full rounded-lg border border-slate-200" /> : <Spinner />
        ) : (
          <Empty>{t("documents.no_page_image")}</Empty>
        )}
      </div>
      <div>
        <h4 className="mb-1 flex flex-wrap items-center gap-2 text-xs font-semibold uppercase text-slate-500">
          {t("documents.extracted")}
          <Badge tone={unit.needs_review ? "amber" : "green"}>
            {t("documents.quality", { score: unit.quality_score === null ? "—" : unit.quality_score.toFixed(2) })}
          </Badge>
          <Badge>{t(`extraction.${unit.extraction_path}`, { defaultValue: unit.extraction_path })}</Badge>
        </h4>
        {flags.length ? <p className="mb-1 text-xs text-amber-700">{flags.join(" · ")}</p> : null}
        <pre dir="auto" className="max-h-[70vh] overflow-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-3 font-sans text-sm leading-relaxed">
          {unit.markdown || t("documents.no_text")}
        </pre>
      </div>
    </div>
  );
}

export function DocumentPage() {
  const { t, i18n } = useTranslation();
  const { id } = useParams();
  const navigate = useNavigate();
  const { can, config } = useAuth();
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [version, setVersion] = useState<string | null>(null);
  const [units, setUnits] = useState<Unit[]>([]);
  const [unitIdx, setUnitIdx] = useState(0);
  const [stages, setStages] = useState<string[]>([]);
  const [stage, setStage] = useState("parse");
  const [error, setError] = useState<unknown>(null);
  const [editRoles, setEditRoles] = useState<string[] | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const d = await api<DocumentDetail>(`/documents/${id}`);
      setDoc(d);
      setVersion((cur) => cur ?? (d.latest ?? d.versions[0])?.id ?? null);
    } catch (e) {
      setError(e);
    }
  }, [id]);

  useEffect(() => {
    void load();
    api<string[]>("/stages").then(setStages).catch(() => undefined);
  }, [load]);

  useEffect(() => {
    if (!version) return;
    setUnitIdx(0);
    api<Unit[]>(`/versions/${version}/units`).then(setUnits).catch(setError);
  }, [version]);

  useEffect(() => {
    if (!doc || !doc.versions.some((v) => BUSY.has(v.status))) return;
    const h = setInterval(() => void load(), 5000);
    return () => clearInterval(h);
  }, [doc, load]);

  if (!doc) return error ? <ErrorText error={error} /> : <Spinner label={t("common.loading")} />;
  const v = doc.versions.find((x) => x.id === version) ?? null;
  const unit = units[unitIdx];

  async function act<T>(fn: () => Promise<T>, message?: string) {
    setError(null);
    setNotice(null);
    try {
      await fn();
      if (message) setNotice(message);
      await load();
    } catch (e) {
      setError(e);
    }
  }

  return (
    <div className="space-y-4">
      <PageTitle
        actions={
          <>
            {v ? <Button variant="secondary" onClick={() => void download(`/versions/${v.id}/original`, v.file_name)}>{t("documents.download")}</Button> : null}
            {can("update_document") ? (
              <Button variant="secondary" onClick={() => { const title = window.prompt(t("documents.rename"), doc.title); if (title?.trim()) void act(() => api(`/documents/${doc.id}`, { method: "PATCH", json: { title: title.trim() } })); }}>
                {t("documents.rename")}
              </Button>
            ) : null}
            {can("upload_document") ? (
              <>
                <Button variant="secondary" onClick={() => fileRef.current?.click()}>{t("documents.new_version")}</Button>
                <input ref={fileRef} type="file" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (!f) return; const form = new FormData(); form.append("file", f); void act(() => api(`/documents/${doc.id}/versions`, { form }), t("documents.version_uploaded")); e.target.value = ""; }} />
              </>
            ) : null}
            {can("delete_document") ? (
              <Button variant="danger" onClick={() => { if (window.confirm(config.document_delete_mode === "trash" ? t("documents.confirm_trash", { title: doc.title, days: config.trash_retention_days ?? 30 }) : t("documents.confirm_delete", { title: doc.title }))) void api(`/documents/${doc.id}`, { method: "DELETE" }).then(() => navigate("/documents")).catch(setError); }}>
                {t("common.delete")}
              </Button>
            ) : null}
          </>
        }
      >
        <span dir="auto">{doc.title}</span>
      </PageTitle>
      <ErrorText error={error} />
      {notice ? <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{notice}</p> : null}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <h2 className="mb-2 font-semibold">{t("documents.versions")}</h2>
          <ul className="space-y-1.5">
            {doc.versions.map((x) => (
              <li key={x.id}>
                <button type="button" onClick={() => setVersion(x.id)} className={`flex w-full flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-start text-sm ${x.id === version ? "border-teal-500 bg-teal-50" : "border-slate-200 hover:bg-slate-50"}`}>
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{t("documents.version_n", { n: x.version_no })}</span>
                    {x.is_latest ? <Badge tone="green">{t("documents.latest")}</Badge> : null}
                    <span dir="auto" className="text-slate-600">{x.file_name}</span>
                  </span>
                  <span className="flex items-center gap-2 text-xs text-slate-500">
                    <bdi dir="ltr">{formatBytes(x.size_bytes)}</bdi> · <bdi>{formatDate(x.created_at, i18n.language)}</bdi> <StatusBadge v={x} />
                  </span>
                </button>
                {x.id === version && (x.status_reason || x.error) ? <p className="mt-1 px-3 text-xs text-red-700" dir="auto">{x.error ?? x.status_reason}</p> : null}
              </li>
            ))}
          </ul>
          {can("update_document") && v ? (
            <div className="mt-3 flex flex-wrap items-end gap-2">
              <Field label={t("documents.reprocess_from")}>
                <Select value={stage} onChange={(e) => setStage(e.target.value)}>
                  {stages.map((s) => <option key={s} value={s}>{t(`stages.${s}`, { defaultValue: s })}</option>)}
                </Select>
              </Field>
              <Button variant="secondary" onClick={() => void act(() => api(`/versions/${v.id}/reprocess`, { json: { from_stage: stage } }), t("documents.reprocess_queued"))}>
                {t("documents.reprocess")}
              </Button>
            </div>
          ) : null}
        </Card>
        <Card>
          <h2 className="mb-2 font-semibold">{t("documents.visibility")}</h2>
          {editRoles ? (
            <div className="space-y-2">
              <RolePicker value={editRoles} onChange={setEditRoles} />
              <div className="flex gap-2">
                <Button disabled={!editRoles.length} onClick={() => void act(() => api(`/documents/${doc.id}/visibility`, { method: "PUT", json: { roles: editRoles } })).then(() => setEditRoles(null))}>{t("common.save")}</Button>
                <Button variant="ghost" onClick={() => setEditRoles(null)}>{t("common.cancel")}</Button>
              </div>
            </div>
          ) : (
            <>
              <div className="flex flex-wrap gap-1">{doc.roles.map((r) => <Badge key={r}>{t(`roles.${r}`, { defaultValue: r })}</Badge>)}</div>
              {can("set_document_visibility") ? <Button variant="secondary" className="mt-2" onClick={() => setEditRoles(doc.roles)}>{t("common.edit")}</Button> : null}
            </>
          )}
        </Card>
      </div>

      <Card>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">{t("documents.preview")}</h2>
          {units.length > 1 ? (
            <div className="flex items-center gap-2 text-sm">
              <Button variant="secondary" disabled={unitIdx === 0} onClick={() => setUnitIdx((i) => i - 1)}>{t("common.previous")}</Button>
              <Select value={unitIdx} onChange={(e) => setUnitIdx(Number(e.target.value))} aria-label={t("documents.unit")}>
                {units.map((u, i) => (
                  <option key={u.id} value={i}>
                    {u.page ? t("chat.page", { n: u.page }) : u.slide ? t("chat.slide", { n: u.slide }) : u.sheet ? t("chat.sheet", { name: u.sheet }) : `${i + 1}`}
                    {u.needs_review ? " ⚠" : ""}
                  </option>
                ))}
              </Select>
              <Button variant="secondary" disabled={unitIdx >= units.length - 1} onClick={() => setUnitIdx((i) => i + 1)}>{t("common.next")}</Button>
            </div>
          ) : null}
        </div>
        {unit ? <UnitPreview unit={unit} /> : <Empty>{v && BUSY.has(v.status) ? t("documents.processing") : t("documents.no_units")}</Empty>}
      </Card>
    </div>
  );
}
