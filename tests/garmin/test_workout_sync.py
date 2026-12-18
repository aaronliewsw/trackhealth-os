from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from trackhealth.garmin import auth
from trackhealth.garmin.pull import backfill, pull
from trackhealth.store.interface import Bucket
from trackhealth.store.sqlite import SqliteStore

TZ = "Asia/Kuala_Lumpur"
WHEN = "2026-12-16 21:00:00"


def activity(
    activity_id: int,
    started: str,
    type_key: str,
    *,
    duration: float | None = 1800,
    km: float | None = None,
    name: str | None = None,
    calories: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "activityId": activity_id,
        "startTimeLocal": started,
        "activityType": {"typeKey": type_key},
    }
    if duration is not None:
        payload["duration"] = duration
    if km is not None:
        payload["distance"] = km * 1000
    if name is not None:
        payload["activityName"] = name
    if calories is not None:
        payload["calories"] = calories
    return payload


class Activities:
    def __init__(self, activities: list[dict[str, Any]], *, fail: bool = False) -> None:
        self.activities = activities
        self.fail = fail
        self.calls: list[tuple[str, str, str | None]] = []

    def get_activities_by_date(
        self, startdate: str, enddate: str, activitytype: str | None = None
    ) -> list[dict[str, Any]]:
        self.calls.append((startdate, enddate, activitytype))
        if self.fail:
            raise ConnectionError("activities down")
        return [
            item
            for item in self.activities
            if startdate <= str(item.get("startTimeLocal", ""))[:10] <= enddate
        ]

    def get_stats(self, cdate: str) -> dict[str, Any]:
        return {}

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            raise ConnectionError("not part of this scenario")

        return endpoint


def at(when: str) -> datetime:
    return datetime.fromisoformat(when).replace(tzinfo=ZoneInfo(TZ))


@pytest.fixture(autouse=True)
def no_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "_last_429_at", None)


def test_sync_keeps_a_strength_workout_and_a_run(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    gym = activity(
        55,
        "2026-12-15 18:00:00",
        "strength_training",
        duration=3600,
        km=3.0,
        name="Push",
        calories=420,
    )
    gym["averageHR"] = 110
    gym["maxHR"] = 145
    run = activity(56, "2026-12-16 07:00:00", "treadmill_running", duration=1800, km=5.0)
    walk = activity(57, "2026-12-16 12:00:00", "walking", duration=1200, km=2.0)
    client = Activities([gym, run, walk])

    pull(client, store, now=at(WHEN), tz=TZ)
    pull(client, store, now=at(WHEN), tz=TZ)

    start, end = date(2026, 12, 14), date(2026, 12, 16)
    workouts = {item.activity_id: item for item in store.workouts(start, end)}
    assert client.calls[-1] == ("2026-12-14", "2026-12-16", None)
    assert set(workouts) == {"55", "56", "57"}
    assert workouts["55"].activity_type == "strength_training"
    assert workouts["55"].name == "Push"
    assert workouts["55"].started_at == datetime(2026, 12, 15, 18, 0)
    assert workouts["55"].ended_at == datetime(2026, 12, 15, 19, 0)
    assert workouts["55"].duration_s == 3600
    assert workouts["55"].distance_km == 3.0
    assert workouts["55"].calories == 420
    assert workouts["55"].avg_hr == 110
    assert workouts["55"].max_hr == 145
    assert workouts["56"].activity_type == "treadmill_running"
    assert workouts["57"].activity_type == "walking"
    assert {item.activity_id for item in store.runs(start, end)} == {"56"}
    bars = {
        point.at: point.value
        for point in store.series("running", start, end, bucket=Bucket.DAY)
        if point.value
    }
    assert bars == {date(2026, 12, 16): 5.0}


def test_sync_keeps_a_workout_with_no_duration_and_an_unknown_type(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    yoga = activity(1, "2026-12-15 07:00:00", "yoga", duration=None, name="Morning yoga")
    multi = activity(2, "2026-12-14 09:00:00", "multi_sport", duration=5400)
    strange = activity(3, "2026-12-14 15:00:00", "pickleball", duration=600)
    client = Activities([yoga, multi, strange])

    pull(client, store, now=at(WHEN), tz=TZ)

    workouts = {
        item.activity_id: item for item in store.workouts(date(2026, 12, 14), date(2026, 12, 16))
    }
    assert workouts["1"].duration_s is None
    assert workouts["1"].ended_at is None
    assert workouts["1"].name == "Morning yoga"
    assert workouts["2"].activity_type == "multi_sport"
    assert workouts["2"].ended_at == datetime(2026, 12, 14, 10, 30)
    assert workouts["3"].activity_type == "pickleball"
    assert store.runs(date(2026, 12, 14), date(2026, 12, 16)) == []


def test_the_next_sync_does_not_backfill_an_older_workout(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    old_gym = activity(1, "2026-11-20 18:00:00", "strength_training", duration=3000, name="Legs")
    this_week = activity(2, "2026-12-15 18:00:00", "strength_training", duration=3600, name="Push")
    run = activity(3, "2026-12-16 07:00:00", "treadmill_running", duration=1800, km=5.0)
    client = Activities([old_gym, this_week, run])

    pull(client, store, now=at(WHEN), tz=TZ)

    stored = {item.activity_id for item in store.workouts(date(2026, 11, 1), date(2026, 12, 16))}
    assert client.calls == [("2026-12-14", "2026-12-16", None)]
    assert stored == {"2", "3"}
    assert {item.activity_id for item in store.runs(date(2026, 12, 1), date(2026, 12, 16))} == {"3"}

    outcome = backfill(client, store, days=28, tz=TZ, today=date(2026, 12, 16))

    stored_after = {
        item.activity_id: item for item in store.workouts(date(2026, 11, 1), date(2026, 12, 16))
    }
    assert outcome.workouts_written >= 3
    assert client.calls[-1][0] <= "2025-12-17"
    assert client.calls[-1][2] is None
    assert stored_after["1"].name == "Legs"
    assert stored_after["1"].duration_s == 3000
    assert stored_after["1"].ended_at == datetime(2026, 11, 20, 18, 50)
    assert {item.activity_id for item in store.runs(date(2026, 11, 1), date(2026, 12, 16))} == {"3"}


def test_a_workout_garmin_drops_leaves_the_fetched_window(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    gym = activity(1, "2026-12-15 18:00:00", "strength_training", duration=3600)
    run = activity(2, "2026-12-16 07:00:00", "running", duration=1800, km=5.0)
    kept = activity(3, "2026-11-20 18:00:00", "yoga", duration=1800)
    backfill(Activities([gym, run, kept]), store, days=28, tz=TZ, today=date(2026, 12, 16))

    pull(Activities([run, kept]), store, now=at(WHEN), tz=TZ)

    remaining = {item.activity_id for item in store.workouts(date(2026, 11, 1), date(2026, 12, 16))}
    assert remaining == {"2", "3"}
    assert {item.activity_id for item in store.runs(date(2026, 12, 1), date(2026, 12, 16))} == {"2"}


def test_a_failed_activity_fetch_keeps_workouts_already_stored(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    gym = activity(1, "2026-12-15 18:00:00", "strength_training", duration=3600, name="Push")
    pull(Activities([gym]), store, now=at(WHEN), tz=TZ)

    pull(Activities([gym], fail=True), store, now=at(WHEN), tz=TZ)

    workouts = store.workouts(date(2026, 12, 15), date(2026, 12, 15))
    assert [item.activity_id for item in workouts] == ["1"]
    assert workouts[0].name == "Push"


def test_a_repeated_workout_id_is_updated(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    first = activity(9, "2026-12-15 18:00:00", "strength_training", duration=3600, name="Push")
    duplicate = activity(9, "2026-12-15 18:05:00", "cardio", duration=1200, name="Cardio")
    pull(Activities([first, duplicate]), store, now=at(WHEN), tz=TZ)

    workouts = store.workouts(date(2026, 12, 15), date(2026, 12, 15))
    assert len(workouts) == 1
    assert workouts[0].activity_type == "cardio"
    assert workouts[0].name == "Cardio"
    assert workouts[0].started_at == datetime(2026, 12, 15, 18, 5)
    assert workouts[0].duration_s == 1200
