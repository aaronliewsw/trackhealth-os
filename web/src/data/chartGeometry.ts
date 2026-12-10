export interface PlotValue {
  value: number | null;
  complete?: boolean;
}

export function lineSegments(
  points: readonly PlotValue[],
  x: (index: number) => number,
  y: (value: number) => number,
): string[] {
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

export function isIsolated(points: readonly PlotValue[], index: number): boolean {
  return (points[index - 1]?.value ?? null) === null && (points[index + 1]?.value ?? null) === null;
}

export function soFarLabelIndexes(points: readonly PlotValue[], highlightIndex: number | null): number[] {
  return points.flatMap((point, index) =>
    point.complete === false && point.value !== null && index !== highlightIndex ? [index] : [],
  );
}
