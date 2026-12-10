# 0014 - Running series come from stored runs, checked against the synced week total

Status: accepted (2026-12-10)

## Context

The `running` snapshot holds the week-to-date km on each synced day, because the card shows this week's distance.
The series took the `last` snapshot value in each bucket.
A day bar was then a running total of the week, and a month bar was the km of its last week only.
With a 5 km run every Monday and Thursday, the `1y` bar for October 2026 showed 10 km for 45 km run, and `7d` showed 55 km for 10 km run.

Neither store table is complete alone.
Stored runs have exact days, but an Instance holds them only from its first backfill or sync that stored runs (the owner's Instance: from 2026-12-02, with running snapshots from June 2026).
A deleted or re-typed run stays stored, and an activity without a duration or local start time is never stored.
The running snapshots hold Garmin's own week total at each sync, but not the day of each run.

## Decision

A Metric declares `trend_source` in the registry: `snapshots` (the default) or `runs`.
`running` uses `runs` with `agg` `sum`, and `trackhealth/metrics/running.py` turns both tables into km per day:

- For each Monday week with a running snapshot, compare the stored runs from Monday to the last snapshot day with that snapshot's km (within 0.1 km, the snapshot's rounding).
- When they agree, use the stored runs, and count each day from Monday to the last snapshot day as fetched, so a day without runs is 0.
- When they disagree, use the rise of the week-to-date km from one snapshot to the next as the km of the later snapshot day. A fall, from a deleted run, is taken back from the latest earlier day of that week.
- Stored runs outside such weeks count on their own day. Other snapshots, such as steps history, add no running bucket.

The card keeps the week-to-date snapshot value.

## Consequences

- When stored runs and the synced week total agree, the bars of a range add up to `GET /api/runs` for the same range.
- When they disagree, the bars follow Garmin's week total, and a run lands on the first snapshot day that counted it. With daily syncs that is the day of the run, or the next day for a run after the last sync of a day.
- A run that no sync ever fetched is in neither table, so no bar holds it. Fixing that is sync work: fetch runs from the last synced day, and remove stored runs that Garmin no longer returns.
- `GET /api/metrics` now reports `agg: "sum"` for `running`.
