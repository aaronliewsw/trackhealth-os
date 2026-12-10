import type { MetricKey, MetricValueMap, TrendAgg } from "../types";
import type { NumberFormat } from "./format";

type ValueField<K extends MetricKey> = Extract<keyof MetricValueMap[K], string>;

export type MetricTone = "positive" | "average" | "alert";

export type MetricDisplaySpec = {
  [K in MetricKey]: {
    key: K;
    label: string;
    unit: string | null;
    hasReadings: boolean;
    agg: TrendAgg;
    trendField: ValueField<K>;
    section: string;
    valueFormat?: NumberFormat;
    scaleMax?: number;
    qualitativeField?: ValueField<K>;
    tones?: Partial<Record<string, MetricTone>>;
  };
}[MetricKey];

export const OPTIMAL_LABELS = new Set(["excellent", "good", "balanced"]);
export const AVERAGE_LABELS = new Set(["moderate", "fair"]);

export const metricDisplaySpecs = [
  {
    key: "sleep",
    label: "Sleep Score",
    unit: null,
    hasReadings: false,
    agg: "last",
    scaleMax: 100,
    trendField: "score",
    section: "Last night",
    valueFormat: "integer",
    qualitativeField: "score_label",
    tones: { excellent: "positive", good: "positive", fair: "average", poor: "alert" },
  },
  {
    key: "hrv",
    label: "HRV",
    unit: "ms",
    hasReadings: true,
    agg: "last",
    trendField: "last_night_avg",
    section: "Last night",
    valueFormat: "integer",
    qualitativeField: "status",
    tones: { balanced: "positive", unbalanced: "alert", low: "alert", poor: "alert" },
  },
  {
    key: "resting_hr",
    label: "Resting HR",
    unit: "bpm",
    hasReadings: false,
    agg: "last",
    trendField: "bpm",
    section: "Wake summary",
    valueFormat: "integer",
  },
  {
    key: "steps",
    label: "Steps",
    unit: "steps",
    hasReadings: true,
    agg: "sum",
    trendField: "total",
    section: "Today",
    valueFormat: "integer",
  },
  {
    key: "stress",
    label: "Stress",
    unit: null,
    hasReadings: true,
    agg: "last",
    scaleMax: 100,
    trendField: "avg",
    section: "Today",
    valueFormat: "integer",
    qualitativeField: "label",
    tones: { low: "positive", moderate: "average", high: "alert", "very high": "alert" },
  },
  {
    key: "body_battery",
    label: "Body Battery",
    unit: null,
    hasReadings: true,
    agg: "last",
    scaleMax: 100,
    trendField: "most_recent",
    section: "Current",
    valueFormat: "integer",
  },
  {
    key: "vo2_max",
    label: "VO2 Max",
    unit: "ml/kg/min",
    hasReadings: false,
    agg: "last",
    trendField: "value",
    section: "Cardio fitness",
    valueFormat: "decimal1",
  },
  {
    key: "fitness_age",
    label: "Fitness Age",
    unit: "yrs",
    hasReadings: false,
    agg: "last",
    trendField: "fitness_age",
    section: "Cardio fitness",
    valueFormat: "decimal1",
  },
  {
    key: "training_readiness",
    label: "Training Readiness",
    unit: null,
    hasReadings: false,
    agg: "last",
    scaleMax: 100,
    trendField: "score",
    section: "Today",
    valueFormat: "integer",
    qualitativeField: "level",
    tones: { low: "alert", moderate: "average", high: "positive", maximum: "positive", prime: "positive", ready: "positive" },
  },
  {
    key: "running",
    label: "Running",
    unit: "km",
    hasReadings: false,
    agg: "last",
    trendField: "km",
    section: "Week to date",
    valueFormat: "decimal1",
  },
] as const satisfies readonly MetricDisplaySpec[];
