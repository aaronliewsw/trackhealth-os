from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from trackhealth.garmin.pull import pull
from trackhealth.store.interface import SeriesPoint
from trackhealth.store.sqlite import SqliteStore

TZ = "Asia/Kuala_Lumpur"


class DailyStatsClient:
    def __init__(self, stats: dict[str, dict[str, int]]) -> None:
        self.stats = stats
        self.stats_calls: list[str] = []

    def get_stats(self, cdate: str) -> dict[str, int]:
        self.stats_calls.append(cdate)
        return self.stats.get(cdate, {})

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            raise ConnectionError("not part of this scenario")

        return endpoint


def at(day: int, month: int, hour: int) -> datetime:
    return datetime(2026, month, day, hour, 0, tzinfo=ZoneInfo(TZ))


def steps(total: int, stress: int) -> dict[str, int]:
    return {"totalSteps": total, "averageStressLevel": stress}


def test_sync_after_a_missed_day_finalizes_every_day_since_the_last_sync(
    tmp_path: Path,
) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    pull(DailyStatsClient({"2026-06-29": steps(5000, 30)}), store, now=at(29, 6, 18), tz=TZ)

    pull(
        DailyStatsClient(
            {
                "2026-06-29": steps(9250, 24),
                "2026-06-30": steps(8000, 21),
                "2026-07-01": steps(1200, 18),
            }
        ),
        store,
        now=at(1, 7, 9),
        tz=TZ,
    )

    assert store.series("steps", date(2026, 6, 29), date(2026, 7, 1)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9250.0),
        SeriesPoint(at=date(2026, 6, 30), value=8000.0),
        SeriesPoint(at=date(2026, 7, 1), value=1200.0),
    ]
    assert store.series("stress", date(2026, 6, 29), date(2026, 7, 1)) == [
        SeriesPoint(at=date(2026, 6, 29), value=24.0),
        SeriesPoint(at=date(2026, 6, 30), value=21.0),
        SeriesPoint(at=date(2026, 7, 1), value=18.0),
    ]


def test_daily_sync_asks_only_for_today_and_yesterday(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    pull(DailyStatsClient({"2026-06-29": steps(5000, 30)}), store, now=at(29, 6, 18), tz=TZ)
    today = {**steps(1200, 18), "bodyBatteryHighestValue": 80, "bodyBatteryChargedValue": 40}
    client = DailyStatsClient({"2026-06-30": today, "2026-06-29": steps(9250, 24)})

    pull(client, store, now=at(30, 6, 9), tz=TZ)

    assert sorted(set(client.stats_calls)) == ["2026-06-29", "2026-06-30"]


def test_sync_after_a_long_gap_finalizes_at_most_a_week(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    pull(DailyStatsClient({"2026-06-01": steps(5000, 30)}), store, now=at(1, 6, 18), tz=TZ)
    client = DailyStatsClient({"2026-07-01": steps(1200, 18)})

    pull(client, store, now=at(1, 7, 9), tz=TZ)

    assert min(client.stats_calls) == "2026-06-24"
