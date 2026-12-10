from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from garminconnect.exceptions import GarminConnectTooManyRequestsError

from trackhealth.garmin import auth
from trackhealth.garmin.pull import backfill, pull
from trackhealth.store.interface import Bucket
from trackhealth.store.sqlite import SqliteStore

TZ = "Asia/Kuala_Lumpur"


def activity(
    activity_id: int, started: str, km: float, type_key: str = "running"
) -> dict[str, Any]:
    return {
        "activityId": activity_id,
        "startTimeLocal": started,
        "distance": km * 1000,
        "duration": 1800.0,
        "activityType": {"typeKey": type_key},
    }


class GarminRuns:
    def __init__(self, activities: list[dict[str, Any]], *, rate_limited: bool = False):
        self.activities = activities
        self.rate_limited = rate_limited
        self.activity_calls: list[tuple[str, str]] = []

    def get_activities_by_date(
        self, startdate: str, enddate: str, activitytype: str | None = None
    ) -> list[dict[str, Any]]:
        self.activity_calls.append((startdate, enddate))
        return [
            item
            for item in self.activities
            if startdate <= item["startTimeLocal"][:10] <= enddate
            and (activitytype is None or activitytype in item["activityType"]["typeKey"])
        ]

    def get_stats(self, cdate: str) -> dict[str, Any]:
        if self.rate_limited:
            raise GarminConnectTooManyRequestsError("API Error 429 - Too Many Requests")
        return {}

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            raise ConnectionError("not part of this scenario")

        return endpoint


def at(when: str) -> datetime:
    return datetime.fromisoformat(when).replace(tzinfo=ZoneInfo(TZ))


def sync(activities: list[dict[str, Any]], store: SqliteStore, when: str) -> GarminRuns:
    garmin = GarminRuns(activities)
    pull(garmin, store, now=at(when), tz=TZ)
    return garmin


def run_ids(store: SqliteStore, start: date, end: date) -> set[str]:
    return {run.activity_id for run in store.runs(start, end)}


def day_bars(store: SqliteStore, start: date, end: date) -> dict[date, float]:
    return {
        point.at: point.value
        for point in store.series("running", start, end, bucket=Bucket.DAY)
        if point.value
    }


@pytest.fixture(autouse=True)
def no_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "_last_429_at", None)


def test_a_run_deleted_or_retyped_in_garmin_leaves_the_store(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    kept = activity(1, "2026-12-07 07:00:00", 5.0)
    duplicate = activity(2, "2026-12-07 07:00:05", 5.0)
    ride = activity(3, "2026-12-08 17:00:00", 20.0)
    sync([kept, duplicate, ride], store, "2026-12-08 22:00:00")

    sync([kept, activity(3, "2026-12-08 17:00:00", 20.0, "cycling")], store, "2026-12-09 22:00:00")

    assert run_ids(store, date(2026, 12, 7), date(2026, 12, 9)) == {"1"}
    assert day_bars(store, date(2026, 12, 7), date(2026, 12, 9)) == {date(2026, 12, 7): 5.0}


def test_runs_during_a_sync_gap_land_on_their_own_days(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = [
        activity(1, "2026-11-30 07:00:00", 5.0),
        activity(2, "2026-12-03 07:00:00", 5.0),
        activity(3, "2026-12-06 08:00:00", 15.0),
        activity(4, "2026-12-07 07:00:00", 5.0),
    ]
    sync(garmin[:1], store, "2026-12-02 22:00:00")

    sync(garmin, store, "2026-12-08 22:00:00")

    assert run_ids(store, date(2026, 11, 30), date(2026, 12, 8)) == {"1", "2", "3", "4"}
    assert day_bars(store, date(2026, 11, 30), date(2026, 12, 8)) == {
        date(2026, 11, 30): 5.0,
        date(2026, 12, 3): 5.0,
        date(2026, 12, 6): 15.0,
        date(2026, 12, 7): 5.0,
    }


def test_a_late_sunday_run_is_kept_after_the_week_turns(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = [
        activity(1, "2026-12-03 07:00:00", 5.0),
        activity(2, "2026-12-06 23:20:00", 6.0),
    ]
    sync(garmin[:1], store, "2026-12-06 23:00:00")

    sync(garmin, store, "2026-12-07 02:00:00")

    assert day_bars(store, date(2026, 11, 30), date(2026, 12, 7)) == {
        date(2026, 12, 3): 5.0,
        date(2026, 12, 6): 6.0,
    }


def test_a_daily_sync_makes_one_run_request(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = [activity(1, "2026-12-07 07:00:00", 5.0)]
    sync(garmin, store, "2026-12-08 09:00:00")

    later = sync(garmin, store, "2026-12-08 12:00:00")

    assert later.activity_calls == [("2026-12-07", "2026-12-08")]


def test_backfill_stores_a_year_of_runs_in_one_range_request(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = GarminRuns([activity(1, "2026-03-05 07:00:00", 10.0)])

    backfill(garmin, store, days=28, tz=TZ, today=date(2026, 12, 10))

    assert len(garmin.activity_calls) == 1
    assert garmin.activity_calls[0][0] <= "2025-12-11"
    assert run_ids(store, date(2026, 3, 1), date(2026, 3, 31)) == {"1"}
    march = store.series("running", date(2026, 3, 1), date(2026, 3, 31), bucket=Bucket.MONTH)
    assert [(point.at, point.value) for point in march if point.value] == [(date(2026, 3, 1), 10.0)]


def test_backfill_stores_runs_even_when_garmin_asks_for_a_cooldown(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = GarminRuns([activity(1, "2026-12-01 07:00:00", 5.0)], rate_limited=True)

    outcome = backfill(garmin, store, days=28, tz=TZ, today=date(2026, 12, 10))

    assert outcome.errors[-1].startswith("rate_limited")
    assert run_ids(store, date(2026, 12, 1), date(2026, 12, 1)) == {"1"}


def test_a_run_garmin_sent_without_a_duration_keeps_past_bars_on_run_days(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    no_duration = activity(3, "2026-12-02 07:00:00", 8.0)
    del no_duration["duration"]
    garmin = GarminRuns(
        [
            activity(1, "2026-11-30 07:00:00", 5.0),
            no_duration,
            activity(2, "2026-12-03 07:00:00", 5.0),
        ]
    )

    backfill(garmin, store, days=28, tz=TZ, today=date(2026, 12, 10))

    assert day_bars(store, date(2026, 11, 30), date(2026, 12, 6)) == {
        date(2026, 11, 30): 5.0,
        date(2026, 12, 3): 5.0,
    }
