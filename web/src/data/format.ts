import type { BucketUnit } from "./timeline";

export type NumberFormat = "integer" | "decimal1" | "decimal2";

const integerFormatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const decimalFormatters: Record<"decimal1" | "decimal2", Intl.NumberFormat> = {
  decimal1: new Intl.NumberFormat("en-US", { maximumFractionDigits: 1, minimumFractionDigits: 1 }),
  decimal2: new Intl.NumberFormat("en-US", { maximumFractionDigits: 2, minimumFractionDigits: 2 }),
};
const compactFormatter = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 1,
  notation: "compact",
});

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function formatNumber(value: number, format: NumberFormat = "integer"): string {
  return format === "integer" ? integerFormatter.format(value) : decimalFormatters[format].format(value);
}

function decimalsOf(value: number): number {
  const text = String(Number(value.toFixed(2)));
  const dot = text.indexOf(".");
  return dot === -1 ? 0 : text.length - dot - 1;
}

export function formatTicks(ticks: readonly number[]): string[] {
  const decimals = Math.max(0, ...ticks.map(decimalsOf));
  const formatter = new Intl.NumberFormat("en-US", {
    maximumFractionDigits: decimals,
    minimumFractionDigits: decimals,
  });

  const compact = ticks.some((tick) => Math.abs(tick) >= 10_000);
  return ticks.map((tick) => (compact ? compactFormatter.format(tick) : formatter.format(tick)));
}

export function withUnit(text: string, unit: string | null | undefined): string {
  return unit ? `${text} ${unit}` : text;
}

export function toTitleCase(value: string): string {
  return value
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((part) => `${part.charAt(0).toUpperCase()}${part.slice(1).toLowerCase()}`)
    .join(" ");
}

function dayParts(day: string): { year: number; month: number; date: number; weekday: number } {
  const [year, month, date] = day.slice(0, 10).split("-").map(Number);
  return { year, month: month - 1, date, weekday: new Date(Date.UTC(year, month - 1, date)).getUTCDay() };
}

export function formatDay(day: string): string {
  const { month, date } = dayParts(day);
  return `${MONTHS[month]} ${date}`;
}

export function formatWeekday(day: string): string {
  const { month, date, weekday } = dayParts(day);
  return `${WEEKDAYS[weekday]}, ${MONTHS[month]} ${date}`;
}

export function formatLongDay(day: string): string {
  const { year, month, date, weekday } = dayParts(day);
  return `${WEEKDAYS[weekday]}, ${MONTHS[month]} ${date}, ${year}`;
}

export function formatWallTime(localDateTime: string): string {
  return localDateTime.slice(11, 16);
}

export interface SlotLabel {
  primary: string;
  secondary: string | null;
}

export function slotLabel(start: string, unit: BucketUnit): SlotLabel {
  const { year, month, date, weekday } = dayParts(start);

  if (unit === "day") {
    return { primary: WEEKDAYS[weekday], secondary: String(date) };
  }

  if (unit === "week") {
    return { primary: `${MONTHS[month]} ${date}`, secondary: null };
  }

  return { primary: MONTHS[month], secondary: String(year) };
}

export function axisLabels(labels: readonly SlotLabel[], stride: number): (SlotLabel | null)[] {
  let previousSecondary: string | null = null;

  return labels.map((label, index) => {
    const isLast = index === labels.length - 1;
    const visible = isLast || (index % stride === 0 && labels.length - 1 - index >= stride);

    if (!visible) {
      return null;
    }

    const secondary = label.secondary !== previousSecondary ? label.secondary : null;
    previousSecondary = label.secondary;
    return { primary: label.primary, secondary };
  });
}

export function formatMonth(day: string): string {
  const { year, month } = dayParts(day);
  return `${MONTHS[month]} ${year}`;
}

export function formatDuration(totalSeconds: number): string {
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = Math.round(totalSeconds % 60);
  const mm = String(minutes).padStart(hours > 0 ? 2 : 1, "0");
  const ss = String(seconds).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function formatPace(minutesPerKm: number): string {
  const totalSeconds = Math.round(minutesPerKm * 60);
  return `${Math.floor(totalSeconds / 60)}:${String(totalSeconds % 60).padStart(2, "0")} /km`;
}
