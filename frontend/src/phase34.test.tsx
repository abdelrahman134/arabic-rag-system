import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { VesselData, ticks } from "./components/VesselData";
import { applyLanguage } from "./i18n";
import { toCsv } from "./lib/csv";
import { Progress } from "./pages/Chat";

beforeEach(() => applyLanguage("en"));
afterEach(() => vi.useRealTimers());

describe("CSV", () => {
  it("keeps Arabic, quotes commas and disarms formulas", () => {
    const s = toCsv(["السفينة", "a,b"], [["=1+1", -2], [null, 'x"y']]);
    expect(s.startsWith("\uFEFFالسفينة,\"a,b\"")).toBe(true);
    expect(s).toContain("'=1+1,-2");
    expect(s).toContain(',"x""y"');
  });
});

describe("vessel data", () => {
  it("has round axis steps that reach the highest value", () => {
    expect(ticks(18.3)).toEqual([0, 5, 10, 15, 20]);
    expect(ticks(0.7).at(-1)).toBeGreaterThanOrEqual(0.7);
  });
  it("shows the table at once and draws the chart with its silent period on request", async () => {
    render(
      <VesselData
        data={{
          table: { columns: ["Vessel", "Value"], rows: [["PEARL KARIM", 12.5]], more: 3 },
          of: 900,
          speed: [["2026-01-01 00:00", 5], ["2026-01-01 01:00", 6], ["2026-01-02 01:00", 7]],
          track: [[30, 32, "2026-01-01 00:00"], [30.5, 32.4, "2026-01-02 01:00"]],
          gaps: [["2026-01-01 01:00", "2026-01-02 01:00", 24]],
        }}
      />,
    );
    expect(screen.getByText("PEARL KARIM")).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show chart and track" }));
    expect(screen.getAllByRole("img")).toHaveLength(2);
    expect(screen.getAllByTestId("gap")).toHaveLength(1);
    const line = screen.getAllByRole("img")[0]!.querySelector("path")!.getAttribute("d")!;
    expect(line.match(/M/g)).toHaveLength(2); // broken at the gap
  });
});

describe("progress", () => {
  it("names the step only after three seconds", () => {
    vi.useFakeTimers();
    render(<Progress stage="searching" />);
    expect(screen.queryByText(/Searching the documents…/)).toBeNull();
    act(() => void vi.advanceTimersByTime(3500));
    expect(screen.getByText(/Searching the documents…/)).toBeTruthy();
  });
});
