import { useEffect, useMemo, useRef, useState } from "react";
import { fetchReadings, fetchRuns, fetchSeries } from "../data/api";
import {
  formatDuration,
  formatNumber,
  formatPace,
  formatWallTime,
  formatWeekday,
  slotLabel,
  toTitleCase,
  withUnit,
  type NumberFormat,
} from "../data/format";
import type { MetricDisplaySpec } from "../data/metricRegistry";
import { buildRangeView, shownRangeView, showsBaselineBand, type RangeData, type RangeView } from "../data/rangeView";
import { RANGE_KEYS, type RangeKey } from "../data/timeline";
import type { MetricKey, ReadingsResponse, Run, StateMetric } from "../types";
import { Chart, type ChartBand, type ChartPoint } from "./Chart";

interface MetricModalProps {
  metric: StateMetric;
  spec: MetricDisplaySpec;
  dashboardDate: string;
  onClose: () => void;
}

interface LoadedRange {
  range: RangeKey;
  data: RangeData;
}

const detailTitles: Record<MetricKey, string> = {
  sleep: "Sleep trend",
  hrv: "Nightly HRV",
  resting_hr: "Resting baseline",
  steps: "Step volume",
  stress: "Intraday stress",
  body_battery: "Intraday body battery",
  vo2_max: "Cardio estimate",
  fitness_age: "Fitness age",
  training_readiness: "Readiness factors",
  running: "Runs",
};

function readField(value: object, field: string): unknown {
  return (value as Record<string, unknown>)[field];
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function formatPrimitive(value: unknown, format?: NumberFormat): string | null {
  if (value === null || value === undefined || value === "") {
    return null;
  }

  if (typeof value === "number") {
    return formatNumber(value, format);
  }

  if (typeof value === "boolean") {
    return value ? "yes" : "no";
  }

  return String(value);
}

function metricUnit(metric: StateMetric, spec: MetricDisplaySpec): string | null {
  return metric.unit ?? spec.unit;
}

function isRunning(spec: MetricDisplaySpec): boolean {
  return spec.key === "running";
}

function rangeFormat(spec: MetricDisplaySpec): NumberFormat {
  return isRunning(spec) ? "decimal2" : (spec.valueFormat ?? "integer");
}

function hrvBand(metric: StateMetric, factors: ReadingsResponse["factors"] | undefined): ChartBand | undefined {
  const low = asNumber(factors?.baseline_low) ?? asNumber(readField(metric.value, "baseline_low"));
  const high = asNumber(factors?.baseline_high) ?? asNumber(readField(metric.value, "baseline_high"));
  return low !== null && high !== null ? { low, high, label: "baseline" } : undefined;
}

function chartPoints(view: RangeView): ChartPoint[] {
  return view.slots.map((slot) => ({
    key: slot.start,
    label: slotLabel(slot.start, slot.unit),
    value: slot.value,
    complete: slot.complete,
  }));
}

function loadRange(spec: MetricDisplaySpec, range: RangeKey): Promise<RangeData> {
  if (isRunning(spec)) {
    return fetchRuns(range).then((response) => ({ kind: "runs", runs: response.runs }));
  }

  return fetchSeries(spec.key, range).then((response) => ({ kind: "series", points: response.points }));
}

function RangePanel({
  band,
  isBusy,
  metric,
  spec,
  statusMessage,
  view,
}: {
  band?: ChartBand;
  isBusy: boolean;
  metric: StateMetric;
  spec: MetricDisplaySpec;
  statusMessage: string | null;
  view: RangeView;
}) {
  const unit = metricUnit(metric, spec);
  const useColumns = spec.agg === "sum" || isRunning(spec);
  const showChart = view.range !== "1d" && view.emptyMessage === null;

  return (
    <section aria-busy={isBusy || undefined} aria-label={`${spec.label} ${view.range} range`} className="metric-modal__chart-block">
      <div className="metric-modal__chart-head">
        <div>
          <p className="metric-modal__mini-label">{view.summaryLabel}</p>
          <strong>{view.summaryValue ?? "No data"}</strong>
        </div>
        <span className="metric-modal__range-caption">{view.caption}</span>
      </div>
      <div className={`metric-modal__chart-frame${isBusy ? " metric-modal__chart-frame--busy" : ""}`}>
        {showChart ? (
          <Chart
            ariaLabel={`${spec.label}, ${view.caption}`}
            band={band}
            ceiling={spec.scaleMax}
            format={rangeFormat(spec)}
            kind={useColumns ? "column" : "line"}
            points={chartPoints(view)}
            unit={unit}
          />
        ) : view.emptyMessage ? (
          <div className="metric-modal__empty metric-modal__empty--chart">{view.emptyMessage}</div>
        ) : null}
        {statusMessage ? (
          <p className="metric-modal__chart-status" role="status">
            {statusMessage}
          </p>
        ) : null}
      </div>
    </section>
  );
}

function RangePlaceholder({ isBusy, message, spec, range }: { isBusy: boolean; message: string; spec: MetricDisplaySpec; range: RangeKey }) {
  return (
    <section aria-busy={isBusy || undefined} aria-label={`${spec.label} ${range} range`} className="metric-modal__chart-block">
      <div className="metric-modal__empty metric-modal__empty--chart" role={isBusy ? "status" : "alert"}>
        {message}
      </div>
    </section>
  );
}

function readingPoints(readings: ReadingsResponse): ChartPoint[] {
  return [...readings.readings]
    .filter((reading) => Number.isFinite(reading.value))
    .sort((left, right) => new Date(left.at).getTime() - new Date(right.at).getTime())
    .map((reading) => ({
      key: reading.at,
      label: { primary: formatWallTime(reading.at), secondary: null },
      value: reading.value,
    }));
}

function ReadingDetailChart({ metric, spec, readings }: { metric: StateMetric; spec: MetricDisplaySpec; readings: ReadingsResponse }) {
  const points = readingPoints(readings);

  if (points.length === 0) {
    return <div className="metric-modal__empty">No chart points returned.</div>;
  }

  return (
    <Chart
      area={spec.key === "stress" || spec.key === "body_battery"}
      ariaLabel={`${spec.label} readings on ${formatWeekday(readings.on)}`}
      band={spec.key === "hrv" ? hrvBand(metric, readings.factors) : undefined}
      ceiling={spec.scaleMax}
      format={spec.valueFormat ?? "integer"}
      kind={spec.key === "steps" ? "column" : "line"}
      points={points}
      tone="positive"
      unit={metricUnit(metric, spec)}
    />
  );
}

function RunList({ runs }: { runs: readonly Run[] }) {
  if (runs.length === 0) {
    return null;
  }

  return (
    <ol className="run-list">
      {runs.map((run) => (
        <li className="run-list__item" key={run.activity_id}>
          <div className="run-list__when">
            <strong>{formatWeekday(run.started_at)}</strong>
            <span>
              {formatWallTime(run.started_at)} / {toTitleCase(run.activity_type)}
            </span>
          </div>
          <dl className="run-list__stats">
            <div>
              <dt>Distance</dt>
              <dd>{withUnit(formatNumber(run.distance_km, "decimal2"), "km")}</dd>
            </div>
            <div>
              <dt>Time</dt>
              <dd>{formatDuration(run.duration_s)}</dd>
            </div>
            <div>
              <dt>Pace</dt>
              <dd>{run.avg_pace_min_per_km === null ? "No data" : formatPace(run.avg_pace_min_per_km)}</dd>
            </div>
            <div>
              <dt>Avg HR</dt>
              <dd>{run.avg_hr === null ? "No data" : withUnit(formatNumber(run.avg_hr), "bpm")}</dd>
            </div>
            {run.avg_cadence !== null ? (
              <div>
                <dt>Cadence</dt>
                <dd>{withUnit(formatNumber(run.avg_cadence), "spm")}</dd>
              </div>
            ) : null}
            {run.elevation_gain_m !== null ? (
              <div>
                <dt>Elevation</dt>
                <dd>{withUnit(formatNumber(run.elevation_gain_m), "m")}</dd>
              </div>
            ) : null}
          </dl>
        </li>
      ))}
    </ol>
  );
}

function ContractValueSummary({ metric, spec }: { metric: StateMetric; spec: MetricDisplaySpec }) {
  const items = spec.secondary
    .map((item) => {
      const raw = readField(metric.value, item.field);
      const formatted = formatPrimitive(raw, item.format);

      if (!formatted) {
        return null;
      }

      return {
        label: item.prefix ? item.prefix.trim() : toTitleCase(String(item.field)),
        value: `${formatted}${item.unit ? ` ${item.unit}` : ""}${item.suffix ? ` ${item.suffix}` : ""}`,
      };
    })
    .filter((item): item is { label: string; value: string } => item !== null);

  if (items.length === 0) {
    return null;
  }

  return (
    <dl className="metric-modal__summary-grid">
      {items.map((item) => (
        <div key={`${item.label}-${item.value}`}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function FactorList({ factors }: { factors: ReadingsResponse["factors"] }) {
  if (!factors) {
    return null;
  }

  const entries = Object.entries(factors);

  if (entries.length === 0) {
    return null;
  }

  return (
    <dl className="metric-modal__factor-list">
      {entries.map(([key, value]) => (
        <div key={key}>
          <dt>{toTitleCase(key)}</dt>
          <dd>{formatPrimitive(value) ?? "--"}</dd>
        </div>
      ))}
    </dl>
  );
}

function MetricDetailPanel({
  metric,
  spec,
  readings,
  readingsError,
  readingsLoading,
  runs,
}: {
  metric: StateMetric;
  spec: MetricDisplaySpec;
  readings: ReadingsResponse | null;
  readingsError: string | null;
  readingsLoading: boolean;
  runs: readonly Run[] | null;
}) {
  const hasFineGrainedReadings = metric.has_readings || spec.hasReadings;

  return (
    <section className="metric-modal__detail-panel" aria-label={`${spec.label} detail`}>
      <div className="metric-modal__detail-head">
        <p className="metric-modal__mini-label">Detail</p>
        <strong>{detailTitles[spec.key]}</strong>
      </div>

      {runs ? <RunList runs={runs} /> : null}

      {hasFineGrainedReadings ? (
        <div className="metric-modal__reading-block">
          {readingsLoading ? <div className="metric-modal__empty">Loading readings.</div> : null}
          {readingsError ? <div className="metric-modal__empty">{readingsError}</div> : null}
          {!readingsLoading && !readingsError && readings ? (
            <ReadingDetailChart metric={metric} readings={readings} spec={spec} />
          ) : null}
        </div>
      ) : null}

      {spec.key === "training_readiness" ? (
        <div className="metric-modal__reading-block">
          {readingsLoading ? <div className="metric-modal__empty">Loading factors.</div> : null}
          {readingsError ? <div className="metric-modal__empty">{readingsError}</div> : null}
        </div>
      ) : null}

      <ContractValueSummary metric={metric} spec={spec} />
      <FactorList factors={readings?.factors ?? null} />
    </section>
  );
}

export function MetricModal({ metric, spec, dashboardDate, onClose }: MetricModalProps) {
  const [range, setRange] = useState<RangeKey>("7d");
  const [loaded, setLoaded] = useState<LoadedRange | null>(null);
  const [rangeLoading, setRangeLoading] = useState(true);
  const [rangeError, setRangeError] = useState<string | null>(null);
  const [readings, setReadings] = useState<ReadingsResponse | null>(null);
  const [readingsLoading, setReadingsLoading] = useState(false);
  const [readingsError, setReadingsError] = useState<string | null>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const label = metric.label || spec.label;
  const primaryValue = formatPrimitive(readField(metric.value, spec.trendField), spec.valueFormat) ?? "--";
  const shouldFetchReadings = metric.has_readings || spec.hasReadings || spec.key === "training_readiness";

  useEffect(() => {
    closeButtonRef.current?.focus();
  }, []);

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, []);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  useEffect(() => {
    let stale = false;

    setRangeLoading(true);
    setRangeError(null);

    loadRange(spec, range)
      .then((data) => {
        if (!stale) {
          setLoaded({ range, data });
        }
      })
      .catch((error: unknown) => {
        if (!stale) {
          setRangeError(error instanceof Error ? error.message : "Unable to load this range.");
        }
      })
      .finally(() => {
        if (!stale) {
          setRangeLoading(false);
        }
      });

    return () => {
      stale = true;
    };
  }, [range, spec]);

  useEffect(() => {
    let stale = false;

    if (!shouldFetchReadings) {
      setReadings(null);
      setReadingsError(null);
      setReadingsLoading(false);
      return () => {
        stale = true;
      };
    }

    setReadingsLoading(true);
    setReadingsError(null);

    fetchReadings(spec.key, dashboardDate)
      .then((nextReadings) => {
        if (!stale) {
          setReadings(nextReadings);
        }
      })
      .catch((error: unknown) => {
        if (!stale) {
          setReadings(null);
          setReadingsError(error instanceof Error ? error.message : "Unable to load readings.");
        }
      })
      .finally(() => {
        if (!stale) {
          setReadingsLoading(false);
        }
      });

    return () => {
      stale = true;
    };
  }, [dashboardDate, shouldFetchReadings, spec.key]);

  const view = useMemo(
    () =>
      loaded
        ? buildRangeView({
            range: loaded.range,
            endDay: dashboardDate,
            data: loaded.data,
            agg: spec.agg,
            format: rangeFormat(spec),
            unit: metricUnit(metric, spec),
          })
        : null,
    [dashboardDate, loaded, metric, spec],
  );
  const runs = loaded?.data.kind === "runs" ? loaded.data.runs : null;
  const headlineMeta = withUnit(primaryValue, metricUnit(metric, spec));
  const rangeView = shownRangeView(view, range, rangeError !== null);
  const statusMessage = loaded && rangeLoading ? `Loading ${range}.` : loaded && rangeError ? rangeError : null;

  return (
    <div
      className="metric-modal__scrim"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <section
        aria-label={label}
        aria-modal="true"
        className="metric-modal"
        onMouseDown={(event) => event.stopPropagation()}
        role="dialog"
      >
        <header className="metric-modal__header">
          <div>
            <p className="metric-modal__section">{spec.section}</p>
            <h2>{label}</h2>
            <p className="metric-modal__headline-meta">{headlineMeta}</p>
          </div>
          <button aria-label="Close" className="metric-modal__close" onClick={onClose} ref={closeButtonRef} type="button">
            <span aria-hidden="true">×</span>
          </button>
        </header>

        <div className="metric-modal__range-tabs" role="tablist" aria-label={`${label} range`}>
          {RANGE_KEYS.map((option) => (
            <button
              aria-selected={range === option}
              className="metric-modal__range-tab"
              key={option}
              onClick={(event) => {
                event.stopPropagation();
                setRange(option);
              }}
              onMouseDown={(event) => event.stopPropagation()}
              role="tab"
              type="button"
            >
              {option}
            </button>
          ))}
        </div>

        {rangeView ? (
          <RangePanel
            band={spec.key === "hrv" && showsBaselineBand(rangeView.range) ? hrvBand(metric, readings?.factors) : undefined}
            isBusy={rangeLoading}
            metric={metric}
            spec={spec}
            statusMessage={statusMessage}
            view={rangeView}
          />
        ) : (
          <RangePlaceholder isBusy={rangeLoading} message={rangeError ?? "Loading range."} range={range} spec={spec} />
        )}

        <MetricDetailPanel
          metric={metric}
          readings={readings}
          readingsError={readingsError}
          readingsLoading={readingsLoading}
          runs={runs}
          spec={spec}
        />
      </section>
    </div>
  );
}
