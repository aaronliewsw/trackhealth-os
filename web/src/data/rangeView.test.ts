import { describe, expect, it } from "vitest";
import type { Run } from "../types";
import { buildRangeView, shownRangeView, showsBaselineBand } from "./rangeView";
import { RANGE_KEYS } from "./timeline";

const today = "2026-12-10";

const treadmillRun: Run = {
  activity_id: "25316390906",
  started_at: "2026-12-07T12:21:17",
  distance_km: 2.85,
  duration_s: 1209,
  avg_pace_min_per_km: 7.07,
  avg_hr: 129,
  max_hr: 143,
  activity_type: "treadmill_running",
  elevation_gain_m: null,
  avg_cadence: 173,
};

describe("buildRangeView", () => {
  it("totals 7d running from /api/runs, not by adding up week-to-date snapshots", () => {
    const view = buildRangeView({
      range: "7d",
      endDay: today,
      data: { kind: "runs", runs: [treadmillRun] },
      agg: "last",
      format: "decimal2",
      unit: "km",
    });

    expect(view.summaryLabel).toBe("Total");
    expect(view.summaryValue).toBe("2.85 km");
    expect(view.caption).toBe("1 run, Dec 4 to Dec 10");
  });

  it("reports a day with no run as 0 km, not as missing data", () => {
    const view = buildRangeView({
      range: "1d",
      endDay: today,
      data: { kind: "runs", runs: [] },
      agg: "last",
      format: "decimal2",
      unit: "km",
    });

    expect(view.summaryValue).toBe("0.00 km");
    expect(view.emptyMessage).toBe("No runs on Thu, Dec 10.");
  });

  it("shows the day's value on 1d instead of a 'not enough history' message", () => {
    const view = buildRangeView({
      range: "1d",
      endDay: today,
      data: { kind: "series", points: [{ at: today, value: 53 }] },
      agg: "last",
      format: "integer",
      unit: null,
    });

    expect(view.summaryLabel).toBe("Thu, Dec 10");
    expect(view.summaryValue).toBe("53");
    expect(view.emptyMessage).toBeNull();
  });

  it("says plainly that nothing is recorded yet when today's steps are not synced", () => {
    const view = buildRangeView({
      range: "1d",
      endDay: today,
      data: { kind: "series", points: [] },
      agg: "sum",
      format: "integer",
      unit: "steps",
    });

    expect(view.summaryValue).toBeNull();
    expect(view.emptyMessage).toBe("Nothing recorded for Thu, Dec 10 yet.");
  });

  it("summarises a 'last' metric by its low and high, not by repeating the headline", () => {
    const view = buildRangeView({
      range: "7d",
      endDay: today,
      data: {
        kind: "series",
        points: [
          { at: "2026-12-04", value: 99 },
          { at: "2026-12-09", value: 83 },
          { at: "2026-12-10", value: 73 },
        ],
      },
      agg: "last",
      format: "integer",
      unit: "ms",
    });

    expect(view.summaryLabel).toBe("Low to high");
    expect(view.summaryValue).toBe("73–99 ms");
  });

  it("names both ends of a 13-month year in the caption", () => {
    const view = buildRangeView({
      range: "1y",
      endDay: today,
      data: {
        kind: "series",
        points: [
          { at: "2025-12-01", value: 24539 },
          { at: "2026-12-01", value: 9593 },
        ],
      },
      agg: "sum",
      format: "integer",
      unit: "steps",
    });

    expect(view.caption).toBe("Dec 2025 to Dec 2026");
    expect(view.summaryValue).toBe("34,132 steps");
  });
});

describe("which range the popup shows", () => {
  const sevenDays = buildRangeView({
    range: "7d",
    endDay: today,
    data: { kind: "series", points: [{ at: "2026-12-09", value: 91 }] },
    agg: "last",
    format: "integer",
    unit: "ms",
  });

  it("drops the old range's chart when a newly picked range fails to load", () => {
    expect(shownRangeView(sevenDays, "4w", true)).toBeNull();
    expect(shownRangeView(sevenDays, "4w", false)).toBe(sevenDays);
    expect(shownRangeView(sevenDays, "7d", true)).toBe(sevenDays);
  });

  it("draws the HRV baseline band only where nightly values sit inside it", () => {
    expect(RANGE_KEYS.filter(showsBaselineBand)).toEqual(["7d"]);
  });
});
