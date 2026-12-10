import { describe, expect, it } from "vitest";
import { formatDuration, formatNumber, formatPace, formatTicks, slotLabel } from "./format";

describe("slotLabel", () => {
  it("gives the first and last month of a 13-month year different labels", () => {
    const first = slotLabel("2025-12-01", "month", true);
    const last = slotLabel("2026-12-01", "month", false);

    expect(first).toEqual({ primary: "Dec", secondary: "2025" });
    expect(last).toEqual({ primary: "Dec", secondary: null });
  });

  it("marks January with its year", () => {
    expect(slotLabel("2026-01-01", "month", false)).toEqual({ primary: "Jan", secondary: "2026" });
  });

  it("labels days by weekday and date in the owner's calendar, not the browser's", () => {
    expect(slotLabel("2026-12-10", "day", false)).toEqual({ primary: "Thu", secondary: "10" });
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
  });

  it("formats a run's duration and pace like a watch", () => {
    expect(formatDuration(1209)).toBe("20:09");
    expect(formatDuration(6696)).toBe("1:51:36");
    expect(formatPace(7.07)).toBe("7:04 /km");
  });
});
