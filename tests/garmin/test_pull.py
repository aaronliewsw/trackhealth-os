import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from garminconnect.exceptions import GarminConnectTooManyRequestsError

from trackhealth.garmin import auth
from trackhealth.garmin.auth import GarminRateLimitCooldown
from trackhealth.garmin.pull import pull
from trackhealth.metrics.registry import (
    BodyBatteryValue,
    FitnessAgeValue,
    HrvValue,
    RestingHrValue,
    RunningValue,
    SleepValue,
    StepsValue,
    StressValue,
    TrainingReadinessValue,
    Vo2MaxValue,
)
from trackhealth.store.interface import Bucket, DailySnapshot, Run, SeriesPoint, SyncBatch
from trackhealth.store.sqlite import SqliteStore

FIXTURES = Path(__file__).parents[1] / "fixtures" / "garmin"


def load_fixture(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class StubGarminClient:
    def __init__(self) -> None:
        self.activity_calls = 0

    def get_sleep_data(self, cdate: str) -> dict:
        assert cdate == "2026-06-30"
        return load_fixture("sleep.json")

    def get_hrv_data(self, cdate: str) -> dict:
        assert cdate == "2026-06-30"
        return load_fixture("hrv.json")

    def get_stats(self, cdate: str) -> dict:
        if not (FIXTURES / f"stats_{cdate}.json").exists():
            return {}
        return load_fixture(f"stats_{cdate}.json")

    def get_fitnessage_data(self, cdate: str) -> object:
        assert cdate == "2026-06-30"
        return load_fixture("fitness_age.json")

    def get_training_readiness(self, cdate: str) -> object:
        assert cdate == "2026-06-30"
        return load_fixture("training_readiness.json")

    def get_activities_by_date(
        self,
        startdate: str,
        enddate: str,
        activitytype: str | None = None,
    ) -> list[dict]:
        self.activity_calls += 1
        assert (startdate, enddate, activitytype) == ("2026-06-29", "2026-06-30", "running")
        return load_fixture("activities_week.json")

    def get_activities(self, start: int, limit: int) -> list[dict]:
        assert (start, limit) == (0, 30)
        return load_fixture("activities_recent.json")

    def get_max_metrics(self, cdate: str) -> object:
        assert cdate == "2026-06-28"
        return load_fixture("max_metrics_2026-06-28.json")


@pytest.mark.parametrize(
    ("now", "tz"),
    [
        (datetime(2026, 6, 30, 8, 0, tzinfo=ZoneInfo("Europe/London")), "Europe/London"),
        (datetime(2026, 6, 30, 7, 0, tzinfo=ZoneInfo("Asia/Kuala_Lumpur")), "Asia/Kuala_Lumpur"),
    ],
)
def test_pull_writes_recorded_day_to_store_and_reads_latest_snapshot_and_series(
    tmp_path: Path,
    now: datetime,
    tz: str,
) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    client = StubGarminClient()

    outcome = pull(client, store, now=now, tz=tz)

    assert outcome.errors == ()
    assert client.activity_calls == 1
    snapshot = store.latest_snapshot()
    assert snapshot is not None
    assert snapshot.on == date(2026, 6, 30)
    assert snapshot.values == {
        "sleep": SleepValue(
            score=84,
            score_label="Good",
            hours=7.4,
            duration_str="7h 24m",
            hrv_overnight=58,
            start_local="2026-06-29T23:08:00",
            end_local="2026-06-30T06:32:00",
            in_bed_before_midnight=True,
        ),
        "hrv": HrvValue(
            last_night_avg=55,
            weekly_avg=53,
            status="Balanced",
            baseline_low=42,
            baseline_high=68,
            feedback="Within baseline",
        ),
        "resting_hr": RestingHrValue(bpm=51),
        "steps": StepsValue(total=1200),
        "stress": StressValue(avg=18, label="Low"),
        "body_battery": BodyBatteryValue(
            high=89,
            low=38,
            most_recent=72,
            charged=51,
            drained=17,
        ),
        "vo2_max": Vo2MaxValue(value=49.2),
        "fitness_age": FitnessAgeValue(
            fitness_age=34.5,
            chronological_age=38,
            achievable=32.0,
        ),
        "training_readiness": TrainingReadinessValue(
            score=72,
            level="Moderate",
            feedback="Good Day For Steady Aerobic Work",
        ),
        "running": RunningValue(
            km=28.6,
            runs=2,
            week_start="2026-06-29",
            week_end="2026-06-30",
        ),
    }
    assert store.series("steps", date(2026, 6, 29), date(2026, 6, 30)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9250.0),
        SeriesPoint(at=date(2026, 6, 30), value=1200.0),
    ]
    assert store.series("stress", date(2026, 6, 29), date(2026, 6, 30)) == [
        SeriesPoint(at=date(2026, 6, 29), value=24.0),
        SeriesPoint(at=date(2026, 6, 30), value=18.0),
    ]
    assert store.series("running", date(2026, 6, 30), date(2026, 6, 30)) == [
        SeriesPoint(at=date(2026, 6, 30), value=18.6)
    ]
    assert store.series("running", date(2026, 6, 29), date(2026, 6, 30), bucket=Bucket.WEEK) == [
        SeriesPoint(at=date(2026, 6, 29), value=28.6)
    ]
    assert store.readings("hrv", date(2026, 6, 30)) == []
    assert store.runs(date(2026, 6, 29), date(2026, 6, 30)) == [
        Run(
            activity_id="1002",
            started_at=datetime(2026, 6, 30, 6, 10),
            distance_km=18.6,
            duration_s=6696,
            avg_pace_min_per_km=6.0,
            avg_hr=152,
            max_hr=174,
            activity_type="trail_running",
        ),
        Run(
            activity_id="1001",
            started_at=datetime(2026, 6, 29, 6, 30),
            distance_km=10.0,
            duration_s=3120,
            avg_pace_min_per_km=5.2,
            avg_hr=148,
            max_hr=171,
            activity_type="running",
        ),
    ]


class MutableRunClient(StubGarminClient):
    def __init__(self, average_hr: int) -> None:
        super().__init__()
        self.average_hr = average_hr

    def get_activities_by_date(
        self,
        startdate: str,
        enddate: str,
        activitytype: str | None = None,
    ) -> list[dict]:
        self.activity_calls += 1
        assert (startdate, enddate, activitytype) == ("2026-06-29", "2026-06-30", "running")
        return [
            {
                "activityId": 42,
                "activityType": {"typeKey": "running"},
                "startTimeLocal": "2026-06-30 06:10:00",
                "distance": 10000.0,
                "duration": 3120,
                "averageHR": self.average_hr,
                "maxHR": 170,
            }
        ]


def test_pull_upserts_a_repeated_activity_id(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    client = MutableRunClient(140)
    now = datetime(2026, 6, 30, 8, 0, tzinfo=ZoneInfo("Europe/London"))

    pull(client, store, now=now, tz="Europe/London")
    pull(client, store, now=now, tz="Europe/London")

    assert store.runs(date(2026, 6, 29), date(2026, 6, 30)) == [
        Run(
            activity_id="42",
            started_at=datetime(2026, 6, 30, 6, 10),
            distance_km=10.0,
            duration_s=3120,
            avg_pace_min_per_km=5.2,
            avg_hr=140,
            max_hr=170,
            activity_type="running",
        )
    ]

    client.average_hr = 155
    pull(client, store, now=now, tz="Europe/London")

    assert store.runs(date(2026, 6, 29), date(2026, 6, 30)) == [
        Run(
            activity_id="42",
            started_at=datetime(2026, 6, 30, 6, 10),
            distance_km=10.0,
            duration_s=3120,
            avg_pace_min_per_km=5.2,
            avg_hr=155,
            max_hr=170,
            activity_type="running",
        )
    ]


class RateLimitedClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, name: str):
        def endpoint(*_args: object, **_kwargs: object) -> object:
            self.calls.append(name)
            raise GarminConnectTooManyRequestsError("Rate limit exceeded: 429 Too Many Requests")

        return endpoint


def test_pull_stops_at_first_garmin_429_and_starts_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "_last_429_at", None)
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    client = RateLimitedClient()

    with pytest.raises(GarminRateLimitCooldown):
        pull(client, store, now=datetime(2026, 6, 30, 8, 0, tzinfo=ZoneInfo("UTC")), tz="UTC")

    assert client.calls == ["get_sleep_data"]
    assert auth.cooldown_remaining() is not None
    assert store.latest_snapshot() is None


class TodayStatsDownClient(StubGarminClient):
    def __init__(self) -> None:
        super().__init__()
        self.stats_calls: list[str] = []

    def get_stats(self, cdate: str) -> dict:
        self.stats_calls.append(cdate)
        if cdate == "2026-06-30":
            raise ConnectionError("HTTP error: 503 Service Unavailable")
        return super().get_stats(cdate)


def test_pull_asks_garmin_for_each_days_stats_at_most_once(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    client = TodayStatsDownClient()

    pull(client, store, now=datetime(2026, 6, 30, 8, 0, tzinfo=ZoneInfo("UTC")), tz="UTC")

    assert sorted(client.stats_calls) == sorted(set(client.stats_calls))


class NoStatsForYesterdayClient(StubGarminClient):
    def get_stats(self, cdate: str) -> dict:
        if cdate == "2026-06-29":
            return {"calendarDate": "2026-06-29"}
        return super().get_stats(cdate)


def test_pull_keeps_a_stored_day_when_garmin_has_no_value_for_it(tmp_path: Path) -> None:
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(
        SyncBatch(
            snapshots=[
                DailySnapshot(
                    on=date(2026, 6, 29),
                    values={
                        "steps": StepsValue(total=9250),
                        "stress": StressValue(avg=24, label="Low"),
                    },
                )
            ]
        )
    )

    pull(
        NoStatsForYesterdayClient(),
        store,
        now=datetime(2026, 6, 30, 8, 0, tzinfo=ZoneInfo("UTC")),
        tz="UTC",
    )

    assert store.series("steps", date(2026, 6, 29), date(2026, 6, 30)) == [
        SeriesPoint(at=date(2026, 6, 29), value=9250.0),
        SeriesPoint(at=date(2026, 6, 30), value=1200.0),
    ]
    assert store.series("stress", date(2026, 6, 29), date(2026, 6, 30)) == [
        SeriesPoint(at=date(2026, 6, 29), value=24.0),
        SeriesPoint(at=date(2026, 6, 30), value=18.0),
    ]
