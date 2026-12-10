export const RANGE_KEYS = ["1d", "7d", "4w", "1y"] as const;

export type RangeKey = (typeof RANGE_KEYS)[number];
export type BucketUnit = "day" | "week" | "month";

export interface Slot {
  start: string;
  unit: BucketUnit;
  value: number | null;
}

export interface DatedValue {
  at: string;
  value: number;
}

export interface RunLike {
  started_at: string;
  distance_km: number;
}

const RANGE_BUCKETS: Record<RangeKey, { unit: BucketUnit; count: number }> = {
  "1d": { unit: "day", count: 1 },
  "7d": { unit: "day", count: 7 },
  "4w": { unit: "week", count: 4 },
  "1y": { unit: "month", count: 12 },
};

const MS_PER_DAY = 86_400_000;

function parseDay(day: string): Date {
  const [year, month, date] = day.slice(0, 10).split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, date));
}

function formatDay(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function addDays(day: string, days: number): string {
  return formatDay(new Date(parseDay(day).getTime() + days * MS_PER_DAY));
}

function addMonths(day: string, months: number): string {
  const date = parseDay(day);
  return formatDay(new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + months, 1)));
}

export function bucketUnit(range: RangeKey): BucketUnit {
  return RANGE_BUCKETS[range].unit;
}

export function bucketStart(day: string, unit: BucketUnit): string {
  if (unit === "day") {
    return day.slice(0, 10);
  }

  if (unit === "week") {
    const weekday = parseDay(day).getUTCDay();
    return addDays(day, -((weekday + 6) % 7));
  }

  return `${day.slice(0, 7)}-01`;
}

function stepBack(start: string, unit: BucketUnit, steps: number): string {
  if (unit === "day") {
    return addDays(start, -steps);
  }

  if (unit === "week") {
    return addDays(start, -7 * steps);
  }

  return addMonths(start, -steps);
}

function expectedStarts(range: RangeKey, endDay: string): string[] {
  const { unit, count } = RANGE_BUCKETS[range];
  const last = bucketStart(endDay, unit);
  return Array.from({ length: count }, (_, index) => stepBack(last, unit, count - 1 - index));
}

function slotsFromValues(range: RangeKey, endDay: string, values: Map<string, number>): Slot[] {
  const unit = bucketUnit(range);
  const starts = new Set([...expectedStarts(range, endDay), ...values.keys()]);

  return [...starts].sort().map((start) => ({
    start,
    unit,
    value: values.get(start) ?? null,
  }));
}

export function seriesSlots(range: RangeKey, endDay: string, points: readonly DatedValue[]): Slot[] {
  const values = new Map<string, number>();

  for (const point of points) {
    if (Number.isFinite(point.value)) {
      values.set(point.at.slice(0, 10), point.value);
    }
  }

  return slotsFromValues(range, endDay, values);
}

export function runSlots(range: RangeKey, endDay: string, runs: readonly RunLike[]): Slot[] {
  const unit = bucketUnit(range);
  const totals = new Map<string, number>();

  for (const run of runs) {
    const start = bucketStart(run.started_at, unit);
    totals.set(start, (totals.get(start) ?? 0) + run.distance_km);
  }

  return slotsFromValues(range, endDay, totals).map((slot) => ({ ...slot, value: slot.value ?? 0 }));
}

export function presentValues(slots: readonly Slot[]): number[] {
  return slots.flatMap((slot) => (slot.value === null ? [] : [slot.value]));
}

export function sumOf(values: readonly number[]): number {
  return values.reduce((total, value) => total + value, 0);
}

function niceStep(rawStep: number): number {
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const fraction = rawStep / magnitude;
  const nice = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 2.5 ? 2.5 : fraction <= 5 ? 5 : 10;
  return nice * magnitude;
}

export function niceTicks(
  values: readonly number[],
  options: { includeZero: boolean; integer: boolean },
): number[] {
  if (values.length === 0) {
    return [0, 1];
  }

  let min = Math.min(...values);
  let max = Math.max(...values);

  if (options.includeZero) {
    min = Math.min(0, min);
    max = Math.max(0, max);
  }

  if (min === max) {
    const pad = options.integer ? Math.max(1, Math.round(Math.abs(max) * 0.05)) : Math.max(Math.abs(max) * 0.02, 0.5);
    max += pad;
    min = options.includeZero ? min : min - pad;
  }

  let step = niceStep((max - min) / 3);

  if (options.integer) {
    step = Math.max(1, Math.ceil(step));
  }

  const first = Math.floor(min / step) * step;
  const last = Math.ceil(max / step) * step;
  const ticks: number[] = [];

  for (let tick = first; tick <= last + step / 2; tick += step) {
    ticks.push(Number(tick.toFixed(6)));
  }

  return ticks;
}
