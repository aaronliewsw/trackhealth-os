import type { MetricKey, MetricValueMap } from "../types";
import { formatNumber, formatWallTime, formatWeekday, withUnit } from "./format";

export type CardStyle = "labelled" | "value" | "hidden";

export interface MetricFact {
  label: string;
  value: string;
  card: CardStyle;
  inDetail: boolean;
}

type FactsFor = { [K in MetricKey]: (value: MetricValueMap[K]) => MetricFact[] };

const EMPTY_VALUE_TEXT: Partial<Record<MetricKey, string>> = {
  sleep: "No sleep recorded last night.",
  hrv: "No HRV reading from last night.",
  vo2_max: "No estimate yet.",
  fitness_age: "No estimate yet.",
  running: "No runs this week.",
};

export function emptyValueText(key: MetricKey): string {
  return EMPTY_VALUE_TEXT[key] ?? "No reading yet today.";
}

const MACHINE_CODE = /^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+$/;

export function readableText(value: string | null): string | null {
  const text = value?.trim() ?? "";
  return text === "" || MACHINE_CODE.test(text) ? null : text;
}

function fact(label: string, value: string | null, card: CardStyle = "hidden", inDetail = true): MetricFact[] {
  return value === null ? [] : [{ label, value, card, inDetail }];
}

export function cardLine(item: MetricFact): string {
  return item.card === "labelled" ? `${item.label} ${item.value}` : item.value;
}

function amount(value: number | null, unit: string | null = null, format: "integer" | "decimal1" = "integer"): string | null {
  return value === null ? null : withUnit(formatNumber(value, format), unit);
}

const METRIC_FACTS: FactsFor = {
  sleep: (value) => [
    ...fact("Asleep", value.duration_str, "labelled"),
    ...fact(
      "Window",
      value.start_local && value.end_local ? `${formatWallTime(value.start_local)} to ${formatWallTime(value.end_local)}` : null,
      "value",
    ),
    ...fact("Overnight HRV", amount(value.hrv_overnight, "ms")),
    ...fact("In bed before midnight", value.in_bed_before_midnight === null ? null : value.in_bed_before_midnight ? "Yes" : "No"),
  ],
  hrv: (value) => [
    ...fact("Weekly avg", amount(value.weekly_avg, "ms"), "labelled"),
    ...fact(
      "Baseline",
      value.baseline_low !== null && value.baseline_high !== null
        ? `${formatNumber(value.baseline_low)}–${formatNumber(value.baseline_high)} ms`
        : null,
      "labelled",
    ),
    ...fact("Feedback", readableText(value.feedback)),
  ],
  resting_hr: () => [],
  steps: () => [],
  stress: () => [],
  body_battery: (value) => [
    ...fact("High", amount(value.high), "labelled"),
    ...fact("Low", amount(value.low), "labelled"),
    ...fact("Charged", amount(value.charged)),
    ...fact("Drained", amount(value.drained)),
  ],
  vo2_max: () => [],
  fitness_age: (value) => [
    ...fact("Actual age", amount(value.chronological_age, "yrs"), "labelled"),
    ...fact("Achievable", amount(value.achievable, "yrs", "decimal1"), "labelled"),
  ],
  training_readiness: (value) => [...fact("Feedback", readableText(value.feedback), "value")],
  running: (value) => [
    ...fact("Runs", value.runs === null ? null : value.runs === 1 ? "1 run" : `${formatNumber(value.runs)} runs`, "value"),
    ...fact(
      "Week",
      value.week_start && value.week_end ? `${formatWeekday(value.week_start)} to ${formatWeekday(value.week_end)}` : null,
    ),
    ...fact("Since", value.week_start ? formatWeekday(value.week_start) : null, "labelled", false),
  ],
};

export function metricFacts(key: MetricKey, value: MetricValueMap[MetricKey]): MetricFact[] {
  return (METRIC_FACTS[key] as (value: MetricValueMap[MetricKey]) => MetricFact[])(value);
}
