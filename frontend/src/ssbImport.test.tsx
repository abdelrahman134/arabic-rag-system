import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SsbImportStatus } from "./api/types";
import { visibleNav } from "./components/Layout";
import { applyLanguage } from "./i18n";
import { SsbImport } from "./pages/admin/SsbImport";

const idle: SsbImportStatus = {
  schedule: { on: false, paused: false, kind: "every", every_minutes: 360, times: [], zone: "Africa/Cairo" },
  next_planned: null, retry_at: null, scheduler_alive: true, running: false, requested: false, warnings: ["failed"],
  runs: [{
    id: "1", started_at: "2026-12-01T06:00:00Z", finished_at: "2026-12-01T06:02:00Z", kind: "manual", by: "sara", dry_run: false,
    state: "failed", step: "", table: "", fetched: 0, error: "column_missing", detail: "positions: sog", seconds: 120,
    tables: { positions: { added: 1200, repeated: 30, rejected: 4 } }, reasons: {}, until: "",
  }],
  data_until: "2026-12-01T05:58:00Z", rows: { positions: 5000 }, data_bytes: 2048, free_bytes: 9e9, can_undo: true, usual_seconds: 120, retention_months: null,
};
let calls: { url: string; method: string; body: unknown }[] = [];
let answer: (url: string) => { status: number; body: unknown };

beforeEach(() => {
  applyLanguage("en");
  calls = [];
  answer = () => ({ status: 200, body: idle });
  vi.stubGlobal("fetch", (url: string, o: RequestInit = {}) => {
    calls.push({ url, method: o.method ?? "GET", body: typeof o.body === "string" ? JSON.parse(o.body) : undefined });
    const a = answer(url);
    return Promise.resolve(new Response(JSON.stringify(a.body), { status: a.status, headers: { "Content-Type": "application/json" } }));
  });
});
afterEach(() => vi.unstubAllGlobals());

describe("vessel data import page", () => {
  it("is in the menu only for administrators", () => {
    const has = (p: string) => visibleNav((x) => x === p).some((n) => n.to === "/admin/ssb-import");
    expect([has("manage_settings"), has("view_audit_log"), has("chat")]).toEqual([true, false, false]);
  });
  it("shows the failure, the counts and the warning", async () => {
    render(<SsbImport />);
    expect(await screen.findByText(/The last import failed/)).toBeTruthy();
    expect(screen.getByText("positions: sog")).toBeTruthy();
    expect(screen.getByText("1,200")).toBeTruthy();
    expect(screen.getByText("(sara)")).toBeTruthy();
  });
  it("saves another interval and shows why a short one is refused", async () => {
    render(<SsbImport />);
    const n = await screen.findByRole("spinbutton", { name: /Every/ });
    await userEvent.clear(n);
    await userEvent.type(n, "1");
    answer = (url) => (url.endsWith("/schedule") ? { status: 422, body: { detail: "schedule_too_short:4000" } } : { status: 200, body: idle });
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText(/shorter than one import takes/)).toBeTruthy();
    expect(screen.getByText(/4000/)).toBeTruthy();
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ on: true, kind: "every", every_minutes: 60, times: [], zone: "Africa/Cairo" });
  });
  it("cannot start a second import while one is running", async () => {
    render(<SsbImport />);
    const button = await screen.findByRole("button", { name: "Import now" });
    answer = () => ({ status: 200, body: { ...idle, requested: true } });
    await userEvent.click(button);
    await waitFor(() => expect((screen.getByRole("button", { name: "Import now" }) as HTMLButtonElement).disabled).toBe(true));
    expect(calls.filter((c) => c.url.endsWith("/start"))).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Stop the import" })).toBeTruthy();
  });
  it("is complete in Arabic", async () => {
    applyLanguage("ar");
    const { container } = render(<SsbImport />);
    await screen.findByText("استيراد الآن");
    expect(container.textContent).not.toMatch(/ssb\.|errors\./);
  });
});
