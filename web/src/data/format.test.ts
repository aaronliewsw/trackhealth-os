import { describe, expect, it } from "vitest";
import { axisLabels, formatDuration, formatNumber, formatPace, formatTicks, slotLabel } from "./format";

describe("axisLabels", () => {
  const year = ["2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01", "2026-05-01", "2026-06-01",
    "2026-07-01", "2026-08-01", "2026-09-01", "2026-10-01", "2026-11-01", "2026-12-01"].map((start) => slotLabel(start, "month"));

  it("gives the first and last month of a 13-month year different labels", () => {
    const labels = axisLabels(year, 1);

    expect(labels[0]).toEqual({ primary: "Dec", secondary: "2025" });
    expect(labels[1]).toEqual({ primary: "Jan", secondary: "2026" });
    expect(labels.at(-1)).toEqual({ primary: "Dec", secondary: null });
  });

  it("keeps the new year on a phone, where January's label is skipped", () => {
    const visible = axisLabels(year, 3).filter((label) => label !== null);

    expect(visible.map((label) => `${label.primary} ${label.secondary ?? ""}`.trim())).toEqual([
      "Dec 2025",
      "Mar 2026",
      "Jun",
      "Sep",
      "Dec",
    ]);
  });

  it("labels days by weekday and date in the owner's calendar, not the browser's", () => {
    expect(slotLabel("2026-12-10", "day")).toEqual({ primary: "Thu", secondary: "10" });
  });
});

describe("number formats", () => {
  it("rounds whole-number metrics", () => {
    expect(formatNumber(46.6)).toBe("47");
  });

  it("formats a set of axis ticks with one shared number of decimals", () => {
    expect(formatTicks([0, 2000, 4000])).toEqual(["0", "2,000", "4,000"]);
    expect(formatTicks([53.5, 54, 54.5])).toEqual(["53.5", "54.0", "54.5"]);
    expect(formatTicks([0, 50_000, 100_000])).toEqual(["0", "50K", "100K"]);
    expect(formatTicks([0, 5000, 10_000, 15_000])).toEqual(["0", "5K", "10K", "15K"]);
  });

  it("formats a run's duration and pace like a watch", () => {
    expect(formatDuration(1209)).toBe("20:09");
    expect(formatDuration(6696)).toBe("1:51:36");
    expect(formatPace(7.07)).toBe("7:04 /km");
  });
});
