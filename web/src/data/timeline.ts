export const RANGE_KEYS = ["1d", "7d", "4w", "1y"] as const;

export type RangeKey = (typeof RANGE_KEYS)[number];
export type BucketUnit = "day" | "week" | "month";

export interface Slot {
  start: string;
  unit: BucketUnit;
  value: number | null;
  complete: boolean;
}

export interface DatedValue {
  at: string;
  value: number;
  complete?: boolean;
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

function slotsFromValues(
  range: RangeKey,
  endDay: string,
  values: Map<string, number>,
  incomplete: ReadonlySet<string> = new Set(),
): Slot[] {
  const unit = bucketUnit(range);
  const starts = new Set([...expectedStarts(range, endDay), ...values.keys()]);

  return [...starts].sort().map((start) => ({
    start,
    unit,
    value: values.get(start) ?? null,
    complete: !incomplete.has(start),
  }));
}

export function seriesSlots(range: RangeKey, endDay: string, points: readonly DatedValue[]): Slot[] {
  const values = new Map<string, number>();
  const incomplete = new Set<string>();

  for (const point of points) {
    if (Number.isFinite(point.value)) {
      values.set(point.at.slice(0, 10), point.value);
    }

    if (point.complete === false) {
      incomplete.add(point.at.slice(0, 10));
    }
  }

  return slotsFromValues(range, endDay, values, incomplete);
}

function bucketEnd(start: string, unit: BucketUnit): string {
  if (unit === "day") {
    return start;
  }

  if (unit === "week") {
    return addDays(start, 6);
  }

  return addDays(addMonths(start, 1), -1);
}

export function runSlots(range: RangeKey, endDay: string, runs: readonly RunLike[]): Slot[] {
  const unit = bucketUnit(range);
  const totals = new Map<string, number>();
  const current = bucketStart(endDay, unit);
  const incomplete = new Set(bucketEnd(current, unit) === endDay ? [] : [current]);

  for (const run of runs) {
    const start = bucketStart(run.started_at, unit);
    totals.set(start, (totals.get(start) ?? 0) + run.distance_km);
  }

  return slotsFromValues(range, endDay, totals, incomplete).map((slot) => ({ ...slot, value: slot.value ?? 0 }));
}

export function presentValues(slots: readonly Slot[]): number[] {
  return slots.flatMap((slot) => (slot.value === null ? [] : [slot.value]));
}

export function sumOf(values: readonly number[]): number {
  return values.reduce((total, value) => total + value, 0);
}

function niceStep(rawStep: number, integer: boolean): number {
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const fraction = rawStep / magnitude;
  const candidates = integer ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10];
  const nice = candidates.find((candidate) => fraction <= candidate) ?? 10;
  return Math.max(integer ? 1 : 0, nice * magnitude);
}

export interface TickOptions {
  includeZero: boolean;
  integer: boolean;
  ceiling?: number;
}

export function niceTicks(values: readonly number[], options: TickOptions): number[] {
  if (values.length === 0) {
    return [0, 1];
  }

  const lowest = Math.min(...values);
  const highest = Math.max(...values);
  let min = options.includeZero ? Math.min(0, lowest) : lowest;
  let max = options.includeZero ? Math.max(0, highest) : highest;

  if (min === max) {
    const pad = options.integer ? Math.max(1, Math.round(Math.abs(max) * 0.05)) : Math.max(Math.abs(max) * 0.02, 0.5);
    max += pad;
    min = options.includeZero ? min : min - pad;
  }

  const step = niceStep((max - min) / 3, options.integer);
  const first = Math.floor(min / step) * step;
  const last = Math.ceil(max / step) * step;
  const ticks: number[] = [];

  for (let tick = first; tick <= last + step / 2; tick += step) {
    ticks.push(Number(tick.toFixed(6)));
  }

  const ceiling = options.ceiling;
  const bounded = ticks.filter(
    (tick) => (lowest < 0 || tick >= 0) && (ceiling === undefined || highest > ceiling || tick <= ceiling),
  );

  return bounded.length >= 2 ? bounded : ticks;
}
