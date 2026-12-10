import { useLayoutEffect, useRef, useState } from "react";
import { formatNumber, formatTicks, withUnit, type NumberFormat, type SlotLabel } from "../data/format";
import { niceTicks } from "../data/timeline";

export interface ChartPoint {
  key: string;
  label: SlotLabel;
  value: number | null;
}

export interface ChartBand {
  low: number;
  high: number;
  label: string;
}

interface ChartProps {
  ariaLabel: string;
  kind: "line" | "column";
  points: readonly ChartPoint[];
  format: NumberFormat;
  unit: string | null;
  tone?: "accent" | "positive";
  area?: boolean;
  band?: ChartBand;
}

const HEIGHT = 232;
const PAD = { top: 28, right: 16, bottom: 44, left: 48 };
const MIN_LABEL_GAP = 44;
const DOT_LIMIT = 31;

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  useLayoutEffect(() => {
    const element = ref.current;

    if (!element) {
      return;
    }

    setWidth(element.clientWidth);
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return { ref, width };
}

function labelStride(count: number, plotWidth: number): number {
  const fit = Math.max(1, Math.floor(plotWidth / MIN_LABEL_GAP));
  return Math.max(1, Math.ceil(count / fit));
}

function lineSegments(points: readonly ChartPoint[], x: (index: number) => number, y: (value: number) => number): string[] {
  const segments: string[] = [];
  let current: string[] = [];

  points.forEach((point, index) => {
    if (point.value === null) {
      if (current.length > 0) {
        segments.push(current.join(" "));
      }
      current = [];
      return;
    }

    current.push(`${current.length === 0 ? "M" : "L"} ${x(index)} ${y(point.value)}`);
  });

  if (current.length > 0) {
    segments.push(current.join(" "));
  }

  return segments.filter((segment) => segment.includes("L"));
}

export function Chart({ ariaLabel, kind, points, format, unit, tone = "accent", area = false, band }: ChartProps) {
  const { ref, width } = useWidth();
  const present = points.flatMap((point, index) => (point.value === null ? [] : [{ index, value: point.value }]));
  const domainValues = present.map((point) => point.value);

  if (band) {
    domainValues.push(band.low, band.high);
  }

  const ticks = niceTicks(domainValues, { includeZero: kind === "column", integer: format === "integer" });
  const tickLabels = formatTicks(ticks);
  const min = ticks[0];
  const max = ticks[ticks.length - 1];
  const plotWidth = Math.max(0, width - PAD.left - PAD.right);
  const plotBottom = HEIGHT - PAD.bottom;
  const plotHeight = plotBottom - PAD.top;
  const slotWidth = points.length > 0 ? plotWidth / points.length : plotWidth;
  const x = (index: number) => PAD.left + slotWidth * (index + 0.5);
  const y = (value: number) => plotBottom - ((value - min) / (max - min || 1)) * plotHeight;
  const stride = labelStride(points.length, plotWidth);
  const showDots = points.length <= DOT_LIMIT;
  const highlight =
    kind === "column"
      ? present.reduce<(typeof present)[number] | null>((best, point) => (!best || point.value > best.value ? point : best), null)
      : present[present.length - 1] ?? null;
  const barWidth = Math.min(28, Math.max(4, slotWidth * 0.56));
  const lineClass = tone === "positive" ? "metric-chart__line metric-chart__line--positive" : "metric-chart__line";

  return (
    <div className="metric-chart__frame" ref={ref}>
      {width > 0 ? (
        <svg
          aria-label={ariaLabel}
          className={`metric-chart metric-chart--${tone}`}
          height={HEIGHT}
          role="img"
          viewBox={`0 0 ${width} ${HEIGHT}`}
          width={width}
        >
          {ticks.map((tick, index) => (
            <g key={tick}>
              <line className="metric-chart__gridline" x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} />
              <text className="metric-chart__axis-label" textAnchor="end" x={PAD.left - 8} y={y(tick) + 4}>
                {tickLabels[index]}
              </text>
            </g>
          ))}

          {band ? (
            <g>
              <rect
                className="metric-chart__band"
                height={Math.abs(y(band.low) - y(band.high))}
                width={plotWidth}
                x={PAD.left}
                y={y(band.high)}
              />
              <text className="metric-chart__band-label" x={PAD.left + 6} y={y(band.high) + 14}>
                {band.label}
              </text>
            </g>
          ) : null}

          {kind === "column"
            ? points.map((point, index) =>
                point.value === null ? null : (
                  <rect
                    className="metric-chart__bar"
                    height={Math.max(1, plotBottom - y(point.value))}
                    key={point.key}
                    width={barWidth}
                    x={x(index) - barWidth / 2}
                    y={y(point.value)}
                  />
                ),
              )
            : lineSegments(points, x, y).map((segment) => (
                <g key={segment}>
                  {area ? (
                    <path
                      className="metric-chart__area"
                      d={`${segment} V ${plotBottom} H ${segment.split(" ")[1]} Z`}
                    />
                  ) : null}
                  <path className={lineClass} d={segment} />
                </g>
              ))}

          {kind === "line" && showDots
            ? present.map((point) => (
                <circle className="metric-chart__dot" cx={x(point.index)} cy={y(point.value)} key={points[point.index].key} r={2.5} />
              ))
            : null}

          {kind === "column" ? (
            <line className="metric-chart__axis-line" x1={PAD.left} x2={width - PAD.right} y1={plotBottom} y2={plotBottom} />
          ) : null}

          {highlight ? (
            <g>
              {kind === "line" ? <circle className="metric-chart__point" cx={x(highlight.index)} cy={y(highlight.value)} r={4} /> : null}
              <text
                className="metric-chart__value-label"
                textAnchor={x(highlight.index) > width - PAD.right - 48 ? "end" : x(highlight.index) < PAD.left + 48 ? "start" : "middle"}
                x={x(highlight.index)}
                y={y(highlight.value) - 10}
              >
                {withUnit(formatNumber(highlight.value, format), unit)}
              </text>
            </g>
          ) : null}

          {points.map((point, index) => {
            const isLast = index === points.length - 1;
            const visible = isLast || (index % stride === 0 && points.length - 1 - index >= stride);

            return visible ? (
              <text className="metric-chart__axis-label" key={point.key} textAnchor="middle" x={x(index)} y={plotBottom + 18}>
                <tspan>{point.label.primary}</tspan>
                {point.label.secondary ? (
                  <tspan className="metric-chart__axis-label--secondary" dy={14} x={x(index)}>
                    {point.label.secondary}
                  </tspan>
                ) : null}
              </text>
            ) : null;
          })}
        </svg>
      ) : null}
    </div>
  );
}
