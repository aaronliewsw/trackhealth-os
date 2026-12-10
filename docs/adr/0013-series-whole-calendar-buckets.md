# 0013 - Series ranges are whole calendar buckets with a complete flag

Status: accepted (2026-12-10)

## Context

`4w` was 28 days in week buckets and `1y` was 365 days in month buckets.
The window did not start on a bucket edge, so the first bar held only part of a week or month.
With 1000 steps a day and the latest snapshot on Wednesday 2026-12-09, `4w` returned five bars: 4000, 7000, 7000, 7000, 3000.
`1y` returned thirteen bars, and the first (Dec 10-31 2025, 22000) and the last (Dec 1-9 2026, 9000) both carried the label "Dec 01" in the web chart.
Steps use `sum`, so a cut bar looks like a bad week or month.
The web app also sums all bars into a "Range total".

## Options

Bars for the same data, 1000 steps a day, end Wednesday 2026-12-09:

| Option | `4w` bars | `4w` Range total | Web change needed |
| --- | --- | --- | --- |
| A. Whole calendar buckets, totals, `complete` flag | 7000, 7000, 7000, 3000 (last flagged) | 24000 (Nov 16 to Dec 9) | Show the flagged bar as "so far" |
| B. Keep 28/365 days, per-day average for `sum` | 1000 x 5, first labeled Nov 09 but covers Nov 12-15 | 5000 (no meaning) | Unit "per day", new Range summary |
| C. Whole calendar buckets, per-day average | 1000 x 4 | 4000 (no meaning) | Unit "per day", new Range summary |

## Decision

Option A.
A range is a count of whole buckets that ends with the bucket holding the window end: `1d` 1 day, `7d` 7 days, `4w` 4 Monday weeks, `1y` 12 months.
Each series point carries `complete`, false when the bucket period is not over in `TH_TZ` or runs past the window end.
`/api/runs` uses the same window, so one range key means one period.

A keeps every value a real total, keeps the web "Range total" correct without a web change, and is additive for the web app, which ignores the new field.
Only the bar for the current period can be incomplete, and the API says so.

## Consequences

- `4w` covers 22 to 28 days and `1y` covers 335 to 366 days, depending on the weekday or day of month.
- The web app must label a point with `complete: false` (for example "so far") to meet the rule that every bar covers a whole period or says it does not.
- `complete` describes the calendar period only. A day value that a sync stored before the day ended stays partial until a later sync rewrites it, and today the sync rewrites only yesterday. `complete` does not detect that case.
- If the owner later prefers per-day averages for long ranges, option C builds on this window with no other change to the bucket edges.
