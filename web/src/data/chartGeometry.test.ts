import { describe, expect, it } from "vitest";
import { isIsolated, lineSegments, soFarLabelIndexes } from "./chartGeometry";

const points = [{ value: 45.7 }, { value: null }, { value: 44.9 }, { value: 44.2 }, { value: null }];

describe("chart line geometry", () => {
  it("breaks the line at a missing month instead of joining across it", () => {
    expect(lineSegments(points, (index) => index * 10, (value) => value)).toEqual(["M 20 44.9 L 30 44.2"]);
  });

  it("finds a reading with no neighbours, which needs a dot to be seen", () => {
    expect(points.map((_, index) => isIsolated(points, index))).toEqual([true, false, false, false, false]);
  });
});

describe("so far labels", () => {
  const weeks = [{ value: 61000 }, { value: 58000 }, { value: 64000 }, { value: 21000, complete: false }];

  it("labels the week still in progress", () => {
    expect(soFarLabelIndexes(weeks, 2)).toEqual([3]);
  });

  it("leaves the label to the highlight when the bar in progress is the highlight", () => {
    expect(soFarLabelIndexes(weeks, 3)).toEqual([]);
  });

  it("labels nothing when the bucket in progress has no value", () => {
    expect(soFarLabelIndexes([{ value: 7000 }, { value: null, complete: false }], 0)).toEqual([]);
  });
});
