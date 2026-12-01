import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { api, blobUrl, download } from "../api/client";
import type { Source, Unit } from "../api/types";
import { locationLabel } from "../lib/format";
import { matchBlocks } from "../lib/highlight";
import { Button, Dialog, ErrorText, Spinner } from "./ui";

/** Opens the cited page: the page image with the passage boxed (PDF pages), or the
 * extracted text with the passage highlighted (other formats). */
export function CitationViewer({ source, onClose }: { source: Source | null; onClose: () => void }) {
  const { t } = useTranslation();
  const [unit, setUnit] = useState<Unit | null>(null);
  const [img, setImg] = useState<string | null>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!source) return;
    let url: string | null = null;
    let cancelled = false;
    setUnit(null);
    setImg(null);
    setError(null);
    setLoading(true);
    const q = new URLSearchParams();
    for (const c of source.chunk_ids ?? []) q.append("chunk", c);
    if (source.page) q.set("page", String(source.page));
    else if (source.slide) q.set("slide", String(source.slide));
    else if (source.sheet) q.set("sheet", source.sheet);
    void (async () => {
      try {
        const u = await api<Unit>(`/versions/${source.version_id}/locate?${q.toString()}`);
        if (cancelled) return;
        setUnit(u);
        if (u.has_image) {
          url = await blobUrl(u.image_url ?? `/units/${u.id}/image`);
          if (!cancelled) setImg(url);
        }
      } catch (e) {
        if (!cancelled) setError(e);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [source]);

  const rendered = !!unit?.image_url; // Office page rendered at ingestion
  // boxes on the image: PDF blocks (PDF pages) or rendered lines (Office pages)
  const blocks = useMemo(() => {
    if (!unit) return [];
    if (unit.blocks.length) return unit.blocks;
    return unit.markdown.split(/\n{2,}/).map((text) => ({ kind: "paragraph", text, bbox: null }));
  }, [unit]);
  const hits = useMemo(() => {
    if (unit?.highlight) return new Set(unit.highlight); // mapped at ingestion
    return source && blocks.length ? new Set(matchBlocks(blocks.map((b) => b.text), source.excerpt)) : new Set<number>();
  }, [blocks, source, unit]);
  // text panel: for rendered Office pages the parser's text (PDF line text of Arabic can be
  // in visual order), highlighted by matching the excerpt
  const textBlocks = useMemo(
    () => (rendered && unit ? unit.markdown.split(/\n+/).filter((x) => x.trim()).map((text) => ({ kind: "paragraph", text, bbox: null })) : blocks),
    [rendered, unit, blocks],
  );
  const textHits = useMemo(
    () => (rendered && source ? new Set(matchBlocks(textBlocks.map((b) => b.text), source.excerpt)) : hits),
    [rendered, source, textBlocks, hits],
  );

  if (!source) return null;
  const boxes =
    unit?.page_w_pt && unit.page_h_pt && size
      ? blocks.flatMap((b, i) =>
          hits.has(i) && b.bbox && b.bbox.length === 4
            ? [
                {
                  left: ((b.bbox[0] ?? 0) / unit.page_w_pt!) * 100,
                  top: ((b.bbox[1] ?? 0) / unit.page_h_pt!) * 100,
                  width: (((b.bbox[2] ?? 0) - (b.bbox[0] ?? 0)) / unit.page_w_pt!) * 100,
                  height: (((b.bbox[3] ?? 0) - (b.bbox[1] ?? 0)) / unit.page_h_pt!) * 100,
                },
              ]
            : [],
        )
      : [];

  return (
    <Dialog open title={`${source.file_name} — ${locationLabel(source, t)}`} onClose={onClose} wide>
      <div className="mb-3 flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => void download(`/versions/${source.version_id}/original`, source.file_name)}>
          {t("chat.download_original")}
        </Button>
      </div>
      {loading ? <Spinner label={t("common.loading")} /> : null}
      {error ? (
        <>
          <ErrorText error={error} />
          <p className="mt-3 whitespace-pre-wrap rounded-lg bg-amber-50 p-3 text-sm" dir="auto">
            {source.excerpt}
          </p>
        </>
      ) : null}
      {unit ? (
        <div className={`grid gap-4 ${img ? "lg:grid-cols-2" : ""}`}>
          {img ? (
            <div className="relative self-start overflow-hidden rounded-lg border border-slate-200">
              <img
                src={img}
                alt={t("chat.page_image")}
                className="block w-full"
                onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              />
              {boxes.map((b, i) => (
                <span
                  key={i}
                  data-testid="highlight-box"
                  className="pointer-events-none absolute rounded-sm bg-yellow-300/40 ring-2 ring-yellow-500"
                  style={{ left: `${b.left}%`, top: `${b.top}%`, width: `${b.width}%`, height: `${b.height}%` }}
                />
              ))}
            </div>
          ) : null}
          <div className="space-y-2 text-sm leading-relaxed">
            <h3 className="font-semibold text-slate-700">{t("chat.extracted_text")}</h3>
            {source.kind === "sql" ? (
              <pre className="whitespace-pre-wrap rounded-lg bg-yellow-100 p-3 text-xs" dir="auto">
                {source.excerpt}
              </pre>
            ) : null}
            {textBlocks.map((b, i) => (
              <p
                key={i}
                dir="auto"
                className={`whitespace-pre-wrap rounded px-2 py-1 ${textHits.has(i) ? "bg-yellow-200" : ""}`}
                data-highlighted={textHits.has(i) || undefined}
              >
                {b.text}
              </p>
            ))}
          </div>
        </div>
      ) : null}
    </Dialog>
  );
}
