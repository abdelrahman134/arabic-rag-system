import { useId, useState } from "react";
import type { PointerEvent } from "react";
import { useTranslation } from "react-i18next";

import type { VesselData as Data } from "../api/types";
import { saveCsv } from "../lib/csv";
import { Button } from "./ui";

// One vessel, so one series colour (the app's teal); the silent periods are a neutral band.
const INK = "#0f766e";
const MUTED = "#64748b";
const GRID = "#e2e8f0";
const BAND = "#fde7c7";
const W = 640;
const H = 200;
const M = { l: 36, r: 12, t: 10, b: 24 };

const ms = (s: string) => Date.parse(`${s.replace(" ", "T")}Z`);

/** Round axis steps: 0, 5, 10 ... */
export function ticks(max: number, n = 4): number[] {
  const raw = Math.max(max, 1e-9) / n;
  const p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * p).find((s) => s >= raw) ?? raw;
  const out = [];
  for (let v = 0; v < max + step; v += step) out.push(Number(v.toFixed(6)));
  return out;
}

function SpeedChart({ d }: { d: Data }) {
  const { t } = useTranslation();
  const [at, setAt] = useState<number | null>(null);
  const pts = (d.speed ?? []).map(([time, v]) => ({ x: ms(time), time, v }));
  const gaps = (d.gaps ?? []).map(([a, b, h]) => ({ a: ms(a), b: ms(b), from: a, to: b, h }));
  if (pts.length < 2) return null;
  const x0 = Math.min(...pts.map((p) => p.x), ...gaps.map((g) => g.a));
  const x1 = Math.max(...pts.map((p) => p.x), ...gaps.map((g) => g.b), x0 + 1);
  const ys = ticks(Math.max(...pts.map((p) => p.v), 1));
  const top = ys[ys.length - 1] ?? 1;
  const X = (v: number) => M.l + ((v - x0) / (x1 - x0)) * (W - M.l - M.r);
  const Y = (v: number) => H - M.b - (v / top) * (H - M.t - M.b);
  // the line is not drawn across a silent period
  const inGap = (a: number, b: number) => gaps.some((g) => g.a >= a - 60000 && g.b <= b + 60000);
  const path = pts.map((p, i) => `${i === 0 || inGap(pts[i - 1]!.x, p.x) ? "M" : "L"}${X(p.x).toFixed(1)},${Y(p.v).toFixed(1)}`).join("");
  const move = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const x = x0 + ((((e.clientX - box.left) / Math.max(1, box.width)) * W - M.l) / (W - M.l - M.r)) * (x1 - x0);
    setAt(pts.reduce((best, p, i) => (Math.abs(p.x - x) < Math.abs(pts[best]!.x - x) ? i : best), 0));
  };
  const p = at === null ? null : pts[at];
  const gap = p ? gaps.find((g) => Math.abs(g.a - p.x) < 60000 || Math.abs(g.b - p.x) < 60000) : undefined;
  return (
    <figure className="mt-3">
      <figcaption className="text-xs font-medium text-slate-600">
        {t("data.speed_title")}
        {gaps.length ? (
          <span className="ms-3 inline-flex items-center gap-1 font-normal text-slate-500">
            <span className="inline-block h-2.5 w-4 rounded-sm" style={{ background: BAND }} /> {t("data.gap_band", { n: gaps.length })}
          </span>
        ) : null}
      </figcaption>
      <svg style={{ direction: "ltr" }} viewBox={`0 0 ${W} ${H}`} className="w-full touch-pan-y" role="img" aria-label={t("data.speed_title")} onPointerMove={move} onPointerLeave={() => setAt(null)}>
        {gaps.map((g) => (
          <rect key={g.from} data-testid="gap" x={X(g.a)} width={Math.max(2, X(g.b) - X(g.a))} y={M.t} height={H - M.t - M.b} fill={BAND} />
        ))}
        {ys.map((v) => (
          <g key={v}>
            <line x1={M.l} x2={W - M.r} y1={Y(v)} y2={Y(v)} stroke={GRID} />
            <text x={M.l - 6} y={Y(v) + 3.5} textAnchor="end" fontSize="11" fill={MUTED}>{v}</text>
          </g>
        ))}
        <text x={M.l} y={H - 6} fontSize="11" fill={MUTED}>{new Date(x0).toISOString().slice(0, 10)}</text>
        <text x={W - M.r} y={H - 6} textAnchor="end" fontSize="11" fill={MUTED}>{new Date(x1).toISOString().slice(0, 10)}</text>
        <path d={path} fill="none" stroke={INK} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        {p ? (
          <g>
            <line x1={X(p.x)} x2={X(p.x)} y1={M.t} y2={H - M.b} stroke={MUTED} />
            <circle cx={X(p.x)} cy={Y(p.v)} r="4.5" fill={INK} stroke="#fff" strokeWidth="2" />
          </g>
        ) : null}
      </svg>
      <p className="h-4 text-xs text-slate-600" aria-live="polite">
        {p ? <bdi dir="ltr">{`${p.time} UTC · ${p.v} kn${gap ? ` · ${gap.h} h` : ""}`}</bdi> : null}
      </p>
    </figure>
  );
}

function TrackPlot({ d }: { d: Data }) {
  const { t } = useTranslation();
  const [at, setAt] = useState<number | null>(null);
  const clip = useId();
  const pts = d.track ?? [];
  if (pts.length < 2) return null;
  const lat = pts.map((p) => p[0]);
  const lon = pts.map((p) => p[1]);
  const [a0, a1, o0, o1] = [Math.min(...lat), Math.max(...lat), Math.min(...lon), Math.max(...lon)];
  const mid = Math.cos((((a0 + a1) / 2) * Math.PI) / 180);
  const size = 260;
  const pad = 26;
  // the same scale in both directions, so the shape of the voyage is right
  const span = Math.max((o1 - o0) * mid, a1 - a0, 0.01);
  const k = (size - 2 * pad) / span;
  const w = Math.max(200, (o1 - o0) * mid * k + 2 * pad);
  const h = Math.max(120, (a1 - a0) * k + 2 * pad);
  const X = (o: number) => w / 2 + (o - (o0 + o1) / 2) * mid * k;
  const Y = (a: number) => h / 2 - (a - (a0 + a1) / 2) * k;
  const first = pts[0]!;
  const last = pts[pts.length - 1]!;
  const near = (e: PointerEvent<SVGSVGElement>) => {
    const b = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - b.left) / Math.max(1, b.width)) * w;
    const y = ((e.clientY - b.top) / Math.max(1, b.height)) * h;
    const dist = (p: [number, number, string]) => (X(p[1]) - x) ** 2 + (Y(p[0]) - y) ** 2;
    setAt(pts.reduce((best, p, i) => (dist(p) < dist(pts[best]!) ? i : best), 0));
  };
  const p = at === null ? null : pts[at];
  const km = [500, 200, 100, 50, 20, 10, 5, 2, 1].find((v) => (v / 111.2) * k <= w / 3) ?? 1;
  return (
    <figure className="mt-3">
      <figcaption className="text-xs font-medium text-slate-600">{t("data.track_title")}</figcaption>
      <svg style={{ direction: "ltr" }} viewBox={`0 0 ${w} ${h}`} width={w * 1.1} className="h-auto max-w-full rounded-lg bg-slate-50" role="img" aria-label={t("data.track_title")} onPointerMove={near} onPointerLeave={() => setAt(null)}>
        <defs><clipPath id={clip}><rect width={w} height={h} /></clipPath></defs>
        <polyline clipPath={`url(#${clip})`} points={pts.map((q) => `${X(q[1]).toFixed(1)},${Y(q[0]).toFixed(1)}`).join(" ")} fill="none" stroke={INK} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={X(first[1])} cy={Y(first[0])} r="4.5" fill="#fff" stroke={INK} strokeWidth="2" />
        <circle cx={X(last[1])} cy={Y(last[0])} r="5" fill={INK} stroke="#fff" strokeWidth="2" />
        <line x1={10} x2={10 + (km / 111.2) * k} y1={h - 8} y2={h - 8} stroke={MUTED} strokeWidth="1.5" />
        <text x={10} y={h - 12} fontSize="10" fill={MUTED}>{km} km</text>
        <text x={w - 6} y={12} textAnchor="end" fontSize="10" fill={MUTED}>N ↑</text>
        {p ? <circle cx={X(p[1])} cy={Y(p[0])} r="4.5" fill={INK} stroke="#fff" strokeWidth="2" /> : null}
      </svg>
      <p className="text-xs text-slate-500">○ {t("data.start")} · ● {t("data.end")}</p>
      <p className="h-4 text-xs text-slate-600" aria-live="polite">{p ? <bdi dir="ltr">{`${p[2]} UTC · ${p[0]}, ${p[1]}`}</bdi> : null}</p>
    </figure>
  );
}

/** What belongs to a vessel answer: the rows, the speed with its silent periods, the track. */
export function VesselData({ data }: { data: Data }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const table = data.table;
  const drawn = (data.speed?.length ?? 0) > 1 || (data.track?.length ?? 0) > 1;
  return (
    <div className="mt-3">
      {table ? (
        <>
          <div className="max-h-64 overflow-auto rounded-lg border border-slate-200">
            <table className="min-w-full text-xs">
              <thead className="sticky top-0 bg-slate-50 text-slate-600">
                <tr>{table.columns.map((c, i) => <th key={i} className="px-2 py-1.5 text-start font-medium">{c}</th>)}</tr>
              </thead>
              <tbody>
                {table.rows.map((r, i) => (
                  <tr key={i} className="border-t border-slate-100">
                    {r.map((v, j) => <td key={j} className="px-2 py-1 tabular-nums"><bdi dir="auto">{v ?? "—"}</bdi></td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {table.more ? <p className="mt-1 text-xs text-slate-500">{t("data.more", { n: table.more })}</p> : null}
        </>
      ) : null}
      <div className="mt-2 flex flex-wrap gap-2">
        {table ? (
          <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => saveCsv("answer.csv", table.columns, table.rows)}>
            {t("data.csv")}
          </Button>
        ) : null}
        {drawn ? (
          <Button variant="secondary" className="px-2 py-1 text-xs" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            {open ? t("data.hide") : t("data.show")}
          </Button>
        ) : null}
        {data.track?.length ? (
          <Button
            variant="secondary"
            className="px-2 py-1 text-xs"
            onClick={() => saveCsv("track.csv", ["time_utc", "lat", "lon"], data.track!.map((p) => [p[2], p[0], p[1]]))}
          >
            {t("data.track_csv")}
          </Button>
        ) : null}
      </div>
      {open ? (
        <>
          <SpeedChart d={data} />
          <TrackPlot d={data} />
          {data.of && data.track && data.of > data.track.length ? (
            <p className="text-xs text-slate-500">{t("data.sampled", { n: data.track.length, of: data.of })}</p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
