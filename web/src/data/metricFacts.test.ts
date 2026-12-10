import { describe, expect, it } from "vitest";
import { cardLine, emptyValueText, metricFacts, readableText } from "./metricFacts";

describe("metricFacts", () => {
  it("hides Garmin's raw HRV feedback code", () => {
    const facts = metricFacts("hrv", {
      last_night_avg: 73,
      weekly_avg: 88,
      status: "Unbalanced",
      baseline_low: 89,
      baseline_high: 109,
      feedback: "HRV_UNBALANCED_12",
    });

    expect(facts.map((item) => item.value)).not.toContain("HRV_UNBALANCED_12");
    expect(facts.filter((item) => item.card !== "hidden").map(cardLine)).toEqual([
      "Weekly avg 88 ms",
      "Baseline 89–109 ms",
    ]);
  });

  it("names sleep fields in words and shows the sleep window", () => {
    const facts = metricFacts("sleep", {
      score: 53,
      score_label: "Poor",
      hours: 5.1,
      duration_str: "5h 04m",
      hrv_overnight: null,
      start_local: "2026-12-10T00:35:10",
      end_local: "2026-12-10T06:51:10",
      in_bed_before_midnight: false,
    });

    expect(facts).toEqual([
      { label: "Asleep", value: "5h 04m", card: "labelled", inDetail: true },
      { label: "Window", value: "00:35 to 06:51", card: "value", inDetail: true },
      { label: "In bed before midnight", value: "No", card: "hidden", inDetail: true },
    ]);
  });

  it("counts one run as '1 run' and dates the week in words", () => {
    const facts = metricFacts("running", { km: 2.9, runs: 1, week_start: "2026-12-07", week_end: "2026-12-10" });

    expect(facts.filter((item) => item.card !== "hidden").map(cardLine)).toEqual(["1 run", "Since Mon, Dec 7"]);
    expect(facts.filter((item) => item.inDetail).map((item) => item.value)).toEqual(["1 run", "Mon, Dec 7 to Thu, Dec 10"]);
  });

  it("does not repeat the headline value as a detail", () => {
    expect(metricFacts("resting_hr", { bpm: 47 })).toEqual([]);
    expect(metricFacts("steps", { total: 85 })).toEqual([]);
    expect(metricFacts("vo2_max", { value: 53.6 })).toEqual([]);
  });

  it("drops every fact for an empty value", () => {
    expect(metricFacts("body_battery", { high: null, low: null, most_recent: null, charged: null, drained: null })).toEqual([]);
  });
});

describe("empty values", () => {
  it("says what is missing in the metric's own time frame", () => {
    expect(emptyValueText("sleep")).toBe("No sleep recorded last night.");
    expect(emptyValueText("hrv")).toBe("No HRV reading from last night.");
    expect(emptyValueText("vo2_max")).toBe("No estimate yet.");
    expect(emptyValueText("fitness_age")).toBe("No estimate yet.");
    expect(emptyValueText("steps")).toBe("No reading yet today.");
  });
});

describe("readableText", () => {
  it("hides machine codes in any letter case and keeps plain words", () => {
    expect(readableText("hrv_unbalanced_12")).toBeNull();
    expect(readableText("HRV_UNBALANCED_12")).toBeNull();
    expect(readableText("Listen To Your Body")).toBe("Listen To Your Body");
  });
});
