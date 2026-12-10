from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from trackhealth.garmin.pull import backfill, pull
from trackhealth.store.interface import SeriesPoint
from trackhealth.store.sqlite import SqliteStore

TZ = "Asia/Kuala_Lumpur"


class DailyStatsClient:
    def __init__(self, stats: dict[str, dict[str, int]], down: frozenset[str] = frozenset()):
        self.stats = stats
        self.down = down
        self.stats_calls: list[str] = []

    def get_stats(self, cdate: str) -> dict[str, int]:
        self.stats_calls.append(cdate)
        if cdate in self.down:
            raise ConnectionError("HTTP error: 503 Service Unavailable")
        return self.stats.get(cdate, {})

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            raise ConnectionError("not part of this scenario")

        return endpoint


def at(day: int, month: int, hour: int) -> datetime:
    return datetime(2026, month, day, hour, 0, tzinfo=ZoneInfo(TZ))


def steps(total: int, stress: int) -> dict[str, int]:
    return {
        "totalSteps": total,
        "averageStressLevel": stress,
        "bodyBatteryHighestValue": 80,
        "bodyBatteryChargedValue": 40,
    }


def test_a_day_whose_final_fetch_failed_is_finalized_by_the_next_sync(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    pull(DailyStatsClient({"2026-06-27": steps(3000, 10)}), store, now=at(27, 6, 18), tz=TZ)
    garmin = {
        "2026-06-27": steps(12000, 30),
        "2026-06-28": steps(8000, 20),
        "2026-06-29": steps(9000, 22),
        "2026-06-30": steps(1200, 18),
    }
    pull(
        DailyStatsClient(garmin, down=frozenset({"2026-06-27"})),
        store,
        now=at(30, 6, 9),
        tz=TZ,
    )

    pull(DailyStatsClient(garmin), store, now=at(30, 6, 12), tz=TZ)

    assert store.series("steps", date(2026, 6, 27), date(2026, 6, 27)) == [
        SeriesPoint(at=date(2026, 6, 27), value=12000.0)
    ]
    assert store.series("stress", date(2026, 6, 27), date(2026, 6, 27)) == [
        SeriesPoint(at=date(2026, 6, 27), value=30.0)
    ]


def test_daily_syncs_after_a_backfill_close_each_day_once(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    first = date(2026, 6, 1)
    history = {(first + timedelta(days=n)).isoformat(): steps(7000 + n, 20) for n in range(30)}
    backfill(DailyStatsClient(history), store, days=28, tz=TZ, today=date(2026, 6, 29))
    first_sync = DailyStatsClient(history)
    later_sync = DailyStatsClient(history)

    pull(first_sync, store, now=at(30, 6, 9), tz=TZ)
    pull(later_sync, store, now=at(30, 6, 12), tz=TZ)

    assert sorted(set(first_sync.stats_calls)) == ["2026-06-28", "2026-06-29", "2026-06-30"]
    assert sorted(set(later_sync.stats_calls)) == ["2026-06-29", "2026-06-30"]


def test_only_past_days_with_a_final_value_are_marked_final(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = {"2026-06-28": steps(8000, 20), "2026-06-30": steps(1200, 18)}

    pull(DailyStatsClient(garmin), store, now=at(30, 6, 18), tz=TZ)

    assert store.final_days(date(2026, 6, 20), date(2026, 6, 30)) == {date(2026, 6, 28)}


def test_backfill_marks_the_past_days_it_wrote_and_not_today(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    garmin = {
        "2026-06-27": steps(8000, 20),
        "2026-06-29": steps(9000, 22),
        "2026-06-30": steps(1200, 18),
    }

    backfill(
        DailyStatsClient(garmin, down=frozenset({"2026-06-28"})),
        store,
        days=4,
        tz=TZ,
        today=date(2026, 6, 30),
    )

    assert store.final_days(date(2026, 6, 20), date(2026, 6, 30)) == {date(2026, 6, 27)}


def test_yesterday_stays_open_after_an_early_morning_sync(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    pull(DailyStatsClient({"2026-06-29": steps(7000, 25)}), store, now=at(29, 6, 21), tz=TZ)
    pull(DailyStatsClient({"2026-06-29": steps(7400, 25)}), store, now=at(30, 6, 0), tz=TZ)

    pull(DailyStatsClient({"2026-06-29": steps(9100, 31)}), store, now=at(30, 6, 8), tz=TZ)

    assert store.series("steps", date(2026, 6, 29), date(2026, 6, 29)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9100.0)
    ]
    assert store.series("stress", date(2026, 6, 29), date(2026, 6, 29)) == [
        SeriesPoint(at=date(2026, 6, 29), value=31.0)
    ]


class BulkStepsClient(DailyStatsClient):
    def get_daily_steps(self, start: str, end: str) -> list[dict[str, object]]:
        return [{"calendarDate": "2026-06-27", "totalSteps": None}]


def test_backfill_bulk_history_never_erases_a_final_day(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))

    backfill(
        BulkStepsClient({"2026-06-27": steps(12000, 30)}),
        store,
        days=4,
        tz=TZ,
        today=date(2026, 6, 30),
    )

    assert store.series("steps", date(2026, 6, 27), date(2026, 6, 27)) == [
        SeriesPoint(at=date(2026, 6, 27), value=12000.0)
    ]


def test_a_day_without_stress_yet_stays_open_until_stress_arrives(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    pull(DailyStatsClient({"2026-06-29": {"totalSteps": 10000}}), store, now=at(1, 7, 9), tz=TZ)

    pull(DailyStatsClient({"2026-06-29": steps(10000, 22)}), store, now=at(1, 7, 12), tz=TZ)

    assert store.series("stress", date(2026, 6, 29), date(2026, 6, 29)) == [
        SeriesPoint(at=date(2026, 6, 29), value=22.0)
    ]
