# TrackHealth OS API Contract

This is the frozen data seam both tracks build against: the backend owns typed
values, points, readings, factors, freshness, and connection state; React owns
all presentation. Slice 1 defines shapes only. FastAPI routes are added later.

## GET /api/state

Query params: none.

Response:

```json
{
  "date": "2026-06-30",
  "metrics": {
    "<metric-key>": {
      "value": "<typed Metric value object>",
      "label": "Steps",
      "unit": "steps",
      "has_readings": true
    }
  },
  "freshness": {
    "last_success_at": "2026-06-30T06:45:00+08:00",
    "next_scheduled_at": "2026-06-30T18:45:00+08:00"
  },
  "connection": {
    "state": "connected"
  }
}
```

`connection.state` is one of `connected | disconnected | needs_mfa | expired`.

`date` is the latest Daily Snapshot date, or today in `TH_TZ` when the
Instance has no snapshot.

## GET /api/metrics/{metric}/series

Query params:

- `range`: one of the frontend-supported range keys, for example `1d`, `7d`,
  `4w`, or `1y`.

Response:

```json
{
  "metric": "steps",
  "range": "1y",
  "points": [
    {
      "at": "2026-06-01",
      "value": 249350.0,
      "complete": true
    }
  ]
}
```

The backend resolves `range` to Store `Bucket` and aggregation through the
Metric registry. Points are returned ascending by date.

Each range is a count of whole calendar buckets that ends with the bucket
holding the window end: `1d` is 1 day, `7d` is 7 days, `4w` is 4 weeks that
start on Monday, and `1y` is 12 months. The window end is the latest Daily
Snapshot date, or today in `TH_TZ` when the Instance has no snapshot. `at` is
the first day of the bucket. No bucket is cut at the start of the window.

`complete` is true when the whole period of the bucket is over and inside the
window. It is false for the bucket that holds today in `TH_TZ`, and for a
bucket whose period runs past the window end, so a `sum` value such as steps
for that bucket is a total so far. `complete` describes the calendar period
only. It does not say that every stored day in the bucket holds the final
value for that day. See ADR 0013.

`running` points are the km run in each bucket. They come from the stored runs
(`GET /api/runs`) for each week whose runs add up to the week-to-date km of its
latest `running` snapshot. For any other week they come from the rise of that
week-to-date km between syncs. A bucket appears when it holds a stored run or
a day whose runs a sync fetched, and such a bucket with no runs is `0`. The
`running` card value in `GET /api/state` stays the week-to-date km. See ADR
0014.

## GET /api/metrics/{metric}/readings

Query params:

- `on`: ISO date, `YYYY-MM-DD`.

Response:

```json
{
  "metric": "hrv",
  "on": "2026-06-30",
  "readings": [
    {
      "at": "2026-06-30T00:05:00+08:00",
      "value": 46.0,
      "detail": {
        "window": "overnight"
      }
    }
  ],
  "factors": {
    "baseline_low": 42,
    "baseline_high": 68,
    "status": "balanced"
  }
}
```

`factors` is structured data for Metric detail views and can be `null`.

## GET /api/runs

Query params:

- `range`: one of `1d`, `7d`, `4w`, or `1y`.

Response:

```json
{
  "range": "7d",
  "runs": [
    {
      "activity_id": "1002",
      "started_at": "2026-06-30T06:10:00",
      "distance_km": 18.6,
      "duration_s": 6696,
      "avg_pace_min_per_km": 6.0,
      "avg_hr": 152,
      "max_hr": 174,
      "activity_type": "trail_running",
      "elevation_gain_m": 210.0,
      "avg_cadence": 168
    }
  ]
}
```

The window ends on the latest Daily Snapshot date, or today in `TH_TZ` when the Instance has no snapshot. The range covers the same whole calendar buckets as the series route: 1 day, 7 days, 4 Monday weeks, or 12 months, with the last one holding the end date. Each stored run whose local start date falls in the window is returned, newest first. `started_at` is local wall time with no timezone. `avg_pace_min_per_km`, `avg_hr`, `max_hr`, `elevation_gain_m`, and `avg_cadence` are null when absent. An empty window returns an empty `runs` array.

## GET /api/workouts

Query params:

- `range`: one of `1d`, `7d`, `4w`, or `1y`.

Response:

```json
{
  "range": "7d",
  "workouts": [
    {
      "activity_id": "55",
      "activity_type": "strength_training",
      "name": "Push",
      "started_at": "2026-06-30T18:00:00",
      "ended_at": "2026-06-30T19:00:00",
      "duration_s": 3600,
      "distance_km": null,
      "calories": 420,
      "avg_hr": 110,
      "max_hr": 145
    }
  ]
}
```

The window is the same one as `GET /api/runs`. Every stored workout whose local start date falls in the window is returned, newest first, including runs. `started_at` and `ended_at` are Garmin local wall time with no timezone. `ended_at` is `started_at` plus `duration_s`. `duration_s` and `ended_at` are null when Garmin did not send a duration. A workout that crosses midnight stays on its start date. `name`, `distance_km`, `calories`, `avg_hr`, and `max_hr` are null when absent. An empty window returns an empty `workouts` array.

`GET /api/runs` and the Running Metric stay limited to running activities. A run is included here as well, so a time total should use this route on its own.

## GET /api/metrics

Query params: none.

Response:

```json
{
  "metrics": [
    {
      "key": "steps",
      "label": "Steps",
      "unit": "steps",
      "has_readings": true,
      "agg": "sum"
    }
  ]
}
```

`agg` is one of `last` or `sum`.

## GET /api/sync/status

Query params: none.

Response:

```json
{
  "state": "idle",
  "last_success_at": "2026-06-30T06:45:00+08:00",
  "error": null
}
```

`state` is `error` when the last run stored no data, and `last_success_at` then keeps the time of the last run that did.
A run that stored some data stays `idle` and lists the failed calls in `error`.
`POST /api/sync` and `POST /api/backfill` return the same `state` and `error` for their own run.

Only one Garmin run happens at a time.
A `POST /api/sync` during a sync joins it and gets the same response.
A `POST /api/backfill` during a backfill joins it the same way.
A sync and a backfill wait for each other, so the second request responds only when its own run ends.
If the first run started a Garmin cooldown, the second request gets `429`.

## GET /api/connection

Query params: none.

Response:

```json
{
  "state": "connected"
}
```

`connection.state` is one of `connected | disconnected | needs_mfa | expired`.
