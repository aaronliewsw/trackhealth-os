# 0014 - Running series come from stored runs

Status: accepted (2026-12-10)

## Context

The `running` snapshot holds the week-to-date km on each synced day, because the card shows this week's distance.
The series took the `last` snapshot value in each bucket.
A day bar was then a running total of the week, and a month bar was the km of its last week only.
With a 5 km run every Monday and Thursday, the `1y` bar for October 2026 showed 10 km for 45 km run, and `7d` showed 55 km for 10 km run.

## Decision

A Metric declares `trend_source` in the registry: `snapshots` (the default) or `runs`.
`running` uses `runs` with `agg` `sum`.
For a `runs` source, the store adds the `distance_km` of every stored run whose local start date falls in a bucket.
A bucket appears when it holds a stored run or a day whose runs a sync fetched.
A daily sync fetches the runs from Monday of the current week to the sync day, and its `running` snapshot records that span (`week_start` to the snapshot date).
A bucket with fetched days and no runs is 0.
Any other snapshot, such as steps history, says nothing about runs, so it adds no bucket.
The card keeps the week-to-date snapshot value.

## Consequences

- The bars of a range add up to the runs that `GET /api/runs` returns for the same range.
- The series is only as complete as the stored runs, and the runs table is only as current as the last fetch: a run deleted or re-typed in Garmin stays stored, and an activity without a duration or local start time is not stored. A backfill stores runs for its whole window and each sync stores the runs of the current week, so a run outside both is missing from the bars and from `GET /api/runs` alike.
- `GET /api/metrics` now reports `agg: "sum"` for `running`.
