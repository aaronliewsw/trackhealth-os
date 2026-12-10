import type { CSSProperties } from "react";
import { toTitleCase } from "../data/format";
import { AVERAGE_LABELS, OPTIMAL_LABELS, type MetricDisplaySpec, type MetricTone } from "../data/metricRegistry";
import type { StateMetric } from "../types";

type BadgeStyle = CSSProperties & {
  "--metric-badge-tone": string;
};

const TONE_VAR: Record<MetricTone, string> = {
  positive: "var(--positive)",
  average: "var(--risk-medium)",
  alert: "var(--accent)",
};

function toneFor(label: string, tones?: Partial<Record<string, MetricTone>>): string {
  const normalized = label.trim().toLowerCase();
  const perMetric = tones?.[normalized];

  if (perMetric) {
    return TONE_VAR[perMetric];
  }

  if (OPTIMAL_LABELS.has(normalized)) {
    return TONE_VAR.positive;
  }

  return AVERAGE_LABELS.has(normalized) ? TONE_VAR.average : TONE_VAR.alert;
}

export function QualitativeBadge({ metric, spec }: { metric: StateMetric; spec: MetricDisplaySpec }) {
  const raw = spec.qualitativeField ? (metric.value as unknown as Record<string, unknown>)[spec.qualitativeField] : null;

  if (typeof raw !== "string" || raw.trim() === "") {
    return null;
  }

  const style: BadgeStyle = { "--metric-badge-tone": toneFor(raw, spec.tones) };

  return (
    <span className="metric-card__badge" style={style}>
      <span aria-hidden="true" className="metric-card__dot" />
      {toTitleCase(raw)}
    </span>
  );
}
