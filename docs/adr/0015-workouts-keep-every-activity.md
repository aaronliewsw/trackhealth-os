# 0015 - Every Garmin activity is stored as a workout

Status: accepted (2026-12-18)

## Context

Sync asked Garmin for `activityType=running` and `parse_runs` dropped anything whose type did not contain "running". Gym, strength, and every other workout never reached the store. A time tracker needs those sessions. The Running Metric and `GET /api/runs` are defined as runs only (ADR 0014).

## Decision

One activity request, with no type filter, is split in the parser:

- `parse_workouts` keeps every activity that has an id and a naive `startTimeLocal`. The type is Garmin's `typeKey`, or `"unknown"` when that is missing. Duration prefers `duration`, then `elapsedDuration`, then `movingDuration`. A missing or negative duration is stored as null. `ended_at` is the local start plus that duration.
- `parse_runs` is unchanged: a run still needs a running type (a missing type still counts, as it does today), a distance, and a duration. Weekly running kilometres are still the sum of those runs.

Workouts live in their own table, created on startup for an existing database. The same fetched window that replaces runs also replaces workouts, so a deleted or retyped activity does not linger and an id is updated in place. `GET /api/workouts` uses the same range window as `GET /api/runs`.

The dashboard is unchanged. It still shows runs and the week-to-date running distance.

## Consequences

- A scheduled or manual sync only refetches from the Monday of the last running snapshot (or this Monday, when there is none) through today. It stores non-runs inside that window. It does not recover older workouts that were dropped before this change.
- `POST /api/backfill` asks for every activity in about the last 365 days, from the Monday on or before today minus 364 days. That is what brings back gym sessions Garmin still returns. Anything older than that window, or no longer returned by Garmin, is not recoverable.
- `started_at` stays the local wall time Garmin sent. It is not converted from `startTimeGMT`, and it has no timezone offset, matching runs.
- The range filter uses the start date. A session that crosses midnight is one workout on the day it started.
- Multi-sport is one workout, the summary Garmin returns for that activity id. Child legs are not fetched.
- An activity with no `typeKey` is a workout of type `unknown` and, when it also has distance and duration, still a run. That run rule is unchanged.
