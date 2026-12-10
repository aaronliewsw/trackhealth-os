import type { Run, SeriesPoint, TrendAgg } from "../types";
import { formatDay, formatMonth, formatNumber, formatWeekday, withUnit, type NumberFormat } from "./format";
import { presentValues, runSlots, seriesSlots, sumOf, type RangeKey, type Slot } from "./timeline";

export type RangeData = { kind: "series"; points: SeriesPoint[] } | { kind: "runs"; runs: Run[] };

export interface RangeView {
  range: RangeKey;
  slots: Slot[];
  summaryLabel: string;
  summaryValue: string | null;
  caption: string;
  emptyMessage: string | null;
}

interface RangeViewInput {
  range: RangeKey;
  endDay: string;
  data: RangeData;
  agg: TrendAgg;
  format: NumberFormat;
  unit: string | null;
}

function spanCaption(slots: readonly Slot[]): string {
  const first = slots[0];
  const last = slots[slots.length - 1];

  if (!first || !last) {
    return "";
  }

  if (first.unit === "month") {
    return `${formatMonth(first.start)} to ${formatMonth(last.start)}`;
  }

  if (first.unit === "week") {
    return `Weeks of ${formatDay(first.start)} to ${formatDay(last.start)}`;
  }

  return first.start === last.start ? formatWeekday(first.start) : `${formatDay(first.start)} to ${formatDay(last.start)}`;
}

function runCount(count: number): string {
  return count === 1 ? "1 run" : `${count} runs`;
}

function lowHigh(values: readonly number[], format: NumberFormat, unit: string | null): string {
  const low = formatNumber(Math.min(...values), format);
  const high = formatNumber(Math.max(...values), format);
  return withUnit(low === high ? low : `${low}–${high}`, unit);
}

export function buildRangeView({ range, endDay, data, agg, format, unit }: RangeViewInput): RangeView {
  const slots = data.kind === "runs" ? runSlots(range, endDay, data.runs) : seriesSlots(range, endDay, data.points);
  const values = presentValues(slots);
  const caption = spanCaption(slots);
  const soFar = slots.some((slot) => !slot.complete && slot.value !== null) ? " so far" : "";

  if (data.kind === "runs") {
    const runs = data.runs.length;
    const noRuns = range === "1d" ? `No runs on ${formatWeekday(endDay)}.` : "No runs in this range.";

    return {
      range,
      slots,
      summaryLabel: `${range === "1d" ? formatWeekday(endDay) : "Total"}${soFar}`,
      summaryValue: withUnit(formatNumber(sumOf(values), format), unit),
      caption: runs > 0 ? `${runCount(runs)}${range === "1d" ? "" : `, ${caption}`}` : range === "1d" ? "" : caption,
      emptyMessage: runs > 0 ? null : noRuns,
    };
  }

  if (range === "1d") {
    const value = slots[0]?.value ?? null;

    return {
      range,
      slots,
      summaryLabel: `${formatWeekday(endDay)}${agg === "sum" ? soFar : ""}`,
      summaryValue: value === null ? null : withUnit(formatNumber(value, format), unit),
      caption: "",
      emptyMessage: value === null ? `Nothing recorded for ${formatWeekday(endDay)} yet.` : null,
    };
  }

  if (values.length === 0) {
    return { range, slots, summaryLabel: agg === "sum" ? "Total" : "Low to high", summaryValue: null, caption, emptyMessage: "No data in this range." };
  }

  return {
    range,
    slots,
    summaryLabel: agg === "sum" ? `Total${soFar}` : "Low to high",
    summaryValue: agg === "sum" ? withUnit(formatNumber(sumOf(values), format), unit) : lowHigh(values, format, unit),
    caption,
    emptyMessage: null,
  };
}

export function shownRangeView(
  view: RangeView | null,
  selected: RangeKey,
  failed: boolean,
): RangeView | null {
  return view && !(failed && view.range !== selected) ? view : null;
}

export function showsBaselineBand(range: RangeKey): boolean {
  return range === "7d";
}
