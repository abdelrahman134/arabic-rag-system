import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import ar from "./i18n/locales/ar.json";
import en from "./i18n/locales/en.json";
import { parseSse } from "./api/client";
import type { Me, Message } from "./api/types";
import { AuthContext } from "./auth/AuthContext";
import type { AuthState } from "./auth/AuthContext";
import { visibleNav } from "./components/Layout";
import i18n, { applyLanguage } from "./i18n";
import { renderAnswer } from "./lib/answer";
import { toDigitStyle } from "./lib/format";
import { matchBlocks } from "./lib/highlight";
import { MessageView } from "./pages/Chat";
import { Documents } from "./pages/Documents";

const flat = (o: object, p = ""): string[] =>
  Object.entries(o).flatMap(([k, v]) => (typeof v === "object" ? flat(v as object, `${p}${k}.`) : [`${p}${k}`]));

function me(permissions: string[]): Me {
  return { id: "u1", username: "u", display_name: "U", roles: [], permissions, ui_language: null, must_change_password: false };
}

function withAuth(permissions: string[], ui: ReactNode) {
  const value: AuthState = {
    me: me(permissions),
    loading: false,
    signedOutReason: null,
    config: { ui_default_language: "ar", digit_style: "western" },
    login: vi.fn(),
    logout: vi.fn(),
    reload: vi.fn(),
    can: (p) => permissions.includes(p),
  };
  return render(
    <AuthContext.Provider value={value}>
      <MemoryRouter>{ui}</MemoryRouter>
    </AuthContext.Provider>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe("translations", () => {
  it("ar and en define the same keys", () => {
    expect(flat(ar).sort()).toEqual(flat(en).sort());
  });
  it("switching language flips the page direction", () => {
    applyLanguage("en");
    expect(document.documentElement.dir).toBe("ltr");
    applyLanguage("ar");
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
  });
});

describe("role-based UI", () => {
  it("chat users see chat and documents only", () => {
    const can = (p: string) => ["chat", "view_own_history"].includes(p);
    expect(visibleNav(can).map((n) => n.to)).toEqual(["/chat", "/documents"]);
  });
  it("auditors see history, audit, usage and evaluation, not chat or users", () => {
    const perms = ["view_all_history", "view_audit_log", "view_evaluation", "view_usage_dashboard"];
    const nav = visibleNav((p) => perms.includes(p)).map((n) => n.to);
    expect(nav).toEqual(["/documents", "/admin/history", "/admin/audit", "/admin/usage", "/admin/quality", "/admin/evaluation"]);
  });
  it("the upload button is shown only with upload_document", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
    await i18n.changeLanguage("en");
    const { unmount } = withAuth(["chat"], <Documents />);
    await waitFor(() => expect(screen.getByText(en.documents.none)).toBeTruthy());
    expect(screen.queryByText(en.documents.upload)).toBeNull();
    unmount();
    withAuth(["upload_document"], <Documents />);
    await waitFor(() => expect(screen.getByText(en.documents.upload)).toBeTruthy());
  });
});

describe("answers and citations", () => {
  it("parses server-sent events across chunk boundaries", () => {
    const { events, rest } = parseSse('event: queued\ndata: {"position": 2}\n\nevent: answer\ndata: {"id"');
    expect(events).toEqual([{ event: "queued", data: { position: 2 } }]);
    expect(rest).toBe('event: answer\ndata: {"id"');
  });
  it("renders citation markers as buttons only for real sources", () => {
    const onCite = vi.fn();
    render(<div>{renderAnswer("المدة 14 يوماً [1][2] و**مهم** [9].", onCite, new Set([1, 2]))}</div>);
    const buttons = screen.getAllByRole("button");
    expect(buttons.map((b) => b.textContent)).toEqual(["1", "2"]);
    buttons[1]?.click();
    expect(onCite).toHaveBeenCalledWith(2);
    expect(screen.getByText("مهم").tagName).toBe("STRONG");
  });
  it("renders pipe tables and bullet lists", () => {
    const { container } = render(<div>{renderAnswer("| a | b |\n|---|---|\n| 1 | 2 |\n\n- x [1]\n- y", null, new Set())}</div>);
    expect(container.querySelectorAll("td")).toHaveLength(2);
    expect(container.querySelectorAll("li")).toHaveLength(2);
  });
  it("keeps dates, coordinates and signs in reading order inside Arabic", () => {
    const { container } = render(
      <div dir="rtl">{renderAnswer("من 2026-11-05 07:53 UTC عند (27.5, 33.0) وخط -12.5 والعدد 1,454.\n\n| السفينة |\n|---|\n| PEARL KARIM |", null, new Set())}</div>,
    );
    expect([...container.querySelectorAll("p bdi[dir=ltr]")].map((b) => b.textContent)).toEqual(["2026-11-05 07:53 UTC", "27.5, 33.0", "-12.5"]);
    const cell = container.querySelector("td");
    expect(cell?.hasAttribute("dir")).toBe(false); // aligned with its header
    expect(cell?.querySelector("bdi")?.textContent).toBe("PEARL KARIM");
  });
  it("converts digits for Arabic answers only when configured", () => {
    expect(toDigitStyle("14 يوماً", "arabic_indic", "ar")).toBe("١٤ يوماً");
    expect(toDigitStyle("14 days", "arabic_indic", "en")).toBe("14 days");
    expect(toDigitStyle("14", "western", "ar")).toBe("14");
  });
  it("finds the cited passage despite Arabic spelling variants", () => {
    const blocks = ["# سياسة الإجازات", "يجب تقديم طلب الإجازة السنوية قبل 14 يوماً على الأقل.", "تُصرف البدلات شهرياً."];
    expect(matchBlocks(blocks, "يجب تقديم طلب الاجازة السنويه قبل 14 يوما على الاقل")).toEqual([1]);
  });
});

describe("clarification", () => {
  it("shows how the question was understood and asks the clicked choice", async () => {
    const onChoose = vi.fn();
    const m: Message = {
      id: "a", role: "assistant", content: "أي سفينة تقصد؟", language: "ar", route: "vessel_data", not_found: true,
      sources: [], error: null, created_at: "", latency_ms: 1, feedback: null,
      understood: "أقصى سرعة للسفينة BLUE HERON", choices: ["ما أقصى سرعة MMSI 249990012؟", "ما أقصى سرعة MMSI 371100013؟"],
    };
    withAuth(["chat"], <MessageView m={m} onCite={vi.fn()} onChoose={onChoose} />);
    expect(screen.getByText(/أقصى سرعة للسفينة BLUE HERON/)).toBeTruthy();
    screen.getByRole("button", { name: /371100013/ }).click();
    expect(onChoose).toHaveBeenCalledWith("ما أقصى سرعة MMSI 371100013؟");
  });
});

describe("chat page smoke", () => {
  it("streams an answer into the thread", async () => {
    const answer = { id: "m1", role: "assistant", content: "الجواب [1]", language: "ar", route: "fact", not_found: false, sources: [{ n: 1, kind: "section", file_name: "policy.docx", version_id: "v", document_id: "d", page: 2, slide: null, sheet: null, heading_path: null, excerpt: "x", cited: true }], error: null, created_at: "2026-12-01T00:00:00Z", latency_ms: 900, feedback: null };
    const question = { ...answer, id: "m0", role: "user", content: "ما المدة؟", sources: [], latency_ms: null };
    const sse = [
      'event: conversation\ndata: {"id": "c1", "title": "q"}\n\n',
      'event: started\ndata: {}\n\n',
      `event: answer\ndata: ${JSON.stringify(answer)}\n\n`,
      "event: done\ndata: {}\n\n",
    ].join("");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/chat")) return new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } });
      if (url.includes("/api/conversations/c1"))
        return new Response(JSON.stringify({ id: "c1", title: "q", language: "ar", created_at: "", updated_at: "", deleted: false, user_id: null, username: null, messages_count: 2, messages: [question, answer] }), { status: 200 });
      return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
    });
    const { Chat } = await import("./pages/Chat");
    const user = (await import("@testing-library/user-event")).default.setup();
    await i18n.changeLanguage("en");
    withAuth(["chat", "view_own_history", "delete_own_history"], <Chat />);
    await user.type(screen.getByLabelText(en.chat.placeholder), "ما المدة؟");
    await user.click(screen.getByRole("button", { name: en.common.send }));
    await waitFor(() => expect(screen.getAllByText("policy.docx").length).toBeGreaterThan(0));
  });
});
