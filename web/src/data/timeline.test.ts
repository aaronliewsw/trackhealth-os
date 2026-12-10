import { describe, expect, it } from "vitest";
import { niceTicks, presentValues, runSlots, seriesSlots, sumOf } from "./timeline";

const today = "2026-12-10";

describe("seriesSlots", () => {
  it("keeps a slot for today when the watch has not synced steps yet", () => {
    const points = [
      { at: "2026-12-04", value: 87 },
      { at: "2026-12-05", value: 148 },
      { at: "2026-12-06", value: 97 },
      { at: "2026-12-07", value: 4240 },
      { at: "2026-12-08", value: 58 },
      { at: "2026-12-09", value: 85 },
    ];

    const slots = seriesSlots("7d", today, points);

    expect(slots.map((slot) => slot.start)).toEqual([
      "2026-12-04",
      "2026-12-05",
      "2026-12-06",
      "2026-12-07",
      "2026-12-08",
      "2026-12-09",
      "2026-12-10",
    ]);
    expect(slots.at(-1)?.value).toBeNull();
  });

  it("leaves a gap for a month with no data instead of joining its neighbours", () => {
    const points = [
      { at: "2026-04-01", value: 54.4 },
      { at: "2026-06-01", value: 54.4 },
      { at: "2026-07-01", value: 53.6 },
    ];

    const slots = seriesSlots("1y", today, points);
    const april = slots.findIndex((slot) => slot.start === "2026-04-01");

    expect(slots[april + 1]).toEqual({ start: "2026-05-01", unit: "month", value: null, complete: true });
    expect(slots[april + 2].start).toBe("2026-06-01");
    expect(slots.at(-1)?.start).toBe("2026-12-01");
  });

  it("buckets 4w by Monday weeks and keeps any extra bucket the API returns", () => {
    const points = [
      { at: "2026-11-09", value: 210 },
      { at: "2026-11-16", value: 1645 },
      { at: "2026-12-07", value: 4383 },
    ];

    const slots = seriesSlots("4w", today, points);

    expect(slots.map((slot) => slot.start)).toEqual([
      "2026-11-09",
      "2026-11-16",
      "2026-11-23",
      "2026-11-30",
      "2026-12-07",
    ]);
    expect(slots.map((slot) => slot.value)).toEqual([210, 1645, null, null, 4383]);
  });

  it("gives 1d exactly one slot for the dashboard day", () => {
    expect(seriesSlots("1d", today, [{ at: today, value: 53 }])).toEqual([
      { start: today, unit: "day", value: 53, complete: true },
    ]);
  });

  it("marks a bucket the API flags as incomplete", () => {
    const slots = seriesSlots("4w", today, [
      { at: "2026-11-30", value: 7000, complete: true },
      { at: "2026-12-07", value: 3000, complete: false },
    ]);

    expect(slots.map((slot) => slot.complete)).toEqual([true, true, true, false]);
  });
});

describe("runSlots", () => {
  const runs = [
    { started_at: "2026-12-07T12:21:17", distance_km: 2.85 },
    { started_at: "2026-12-02T11:05:06", distance_km: 3.07 },
  ];

  it("totals 7d running from the runs in the window, not from week-to-date snapshots", () => {
    const slots = runSlots("7d", today, runs.slice(0, 1));

    expect(sumOf(presentValues(slots))).toBeCloseTo(2.85);
    expect(slots.find((slot) => slot.start === "2026-12-07")?.value).toBeCloseTo(2.85);
    expect(slots.filter((slot) => slot.value === 0)).toHaveLength(6);
  });

  it("puts each run in its own Monday week for 4w", () => {
    const slots = runSlots("4w", today, runs);

    expect(slots.find((slot) => slot.start === "2026-11-30")?.value).toBeCloseTo(3.07);
    expect(slots.find((slot) => slot.start === "2026-12-07")?.value).toBeCloseTo(2.85);
    expect(sumOf(presentValues(slots))).toBeCloseTo(5.92);
  });

  it("marks the running week and month in progress as so far, like the series", () => {
    expect(runSlots("4w", today, runs).map((slot) => slot.complete)).toEqual([true, true, true, false]);
    expect(runSlots("1y", today, runs).at(-1)?.complete).toBe(false);
    expect(runSlots("4w", "2026-12-13", runs).at(-1)?.complete).toBe(true);
    expect(runSlots("1y", "2026-12-31", runs).at(-1)?.complete).toBe(true);
    expect(runSlots("7d", today, runs).every((slot) => slot.complete)).toBe(true);
  });
});

describe("niceTicks", () => {
  it("never labels a whole-number axis with a decimal", () => {
    const ticks = niceTicks([0, 4240], { includeZero: true, integer: true });

    expect(ticks[0]).toBe(0);
    expect(ticks.every(Number.isInteger)).toBe(true);
    expect(ticks.at(-1)).toBeGreaterThanOrEqual(4240);
  });

  it("does not push a 0 to 100 score past 100", () => {
    const ticks = niceTicks([57, 76, 78, 80, 99], { includeZero: false, integer: true, ceiling: 100 });

    expect(ticks.at(-1)).toBe(100);
    expect(ticks[0]).toBeLessThanOrEqual(57);
    expect(niceTicks([93, 100], { includeZero: false, integer: true, ceiling: 100 })).toEqual([90, 95, 100]);
    expect(niceTicks([100, 100], { includeZero: false, integer: true, ceiling: 100 }).at(-1)).toBe(100);
  });

  it("keeps whole-number ticks on round steps", () => {
    for (const ticks of [
      niceTicks([93, 100], { includeZero: false, integer: true }),
      niceTicks([45, 49], { includeZero: false, integer: true }),
    ]) {
      const step = ticks[1] - ticks[0];
      expect([1, 2, 5, 10, 20, 50]).toContain(step);
    }
  });

  it("spreads a flat series around its value", () => {
    const ticks = niceTicks([53.6, 53.6], { includeZero: false, integer: false });

    expect(ticks[0]).toBeLessThan(53.6);
    expect(ticks.at(-1)).toBeGreaterThan(53.6);
  });
});
