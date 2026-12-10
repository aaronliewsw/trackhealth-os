import { describe, expect, it } from "vitest";
import { isIsolated, lineSegments } from "./chartGeometry";

const points = [{ value: 45.7 }, { value: null }, { value: 44.9 }, { value: 44.2 }, { value: null }];

describe("chart line geometry", () => {
  it("breaks the line at a missing month instead of joining across it", () => {
    expect(lineSegments(points, (index) => index * 10, (value) => value)).toEqual(["M 20 44.9 L 30 44.2"]);
  });

  it("finds a reading with no neighbours, which needs a dot to be seen", () => {
    expect(points.map((_, index) => isIsolated(points, index))).toEqual([true, false, false, false, false]);
  });
});
