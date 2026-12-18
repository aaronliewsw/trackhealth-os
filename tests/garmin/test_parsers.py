import json
from datetime import datetime
from pathlib import Path

from trackhealth.garmin.parsers import (
    garmin_local_ms_to_iso,
    latest_vo2max,
    parse_body_battery,
    parse_fitness_age,
    parse_hrv,
    parse_resting_hr,
    parse_runs,
    parse_sleep,
    parse_steps,
    parse_stress,
    parse_training_readiness,
    parse_vo2max,
    parse_workouts,
)
from trackhealth.metrics.registry import (
    BodyBatteryValue,
    FitnessAgeValue,
    HrvValue,
    RestingHrValue,
    SleepValue,
    StepsValue,
    StressValue,
    TrainingReadinessValue,
    Vo2MaxValue,
)
from trackhealth.store.interface import Run, Workout

FIXTURES = Path(__file__).parents[1] / "fixtures" / "garmin"


def load_fixture(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_sleep_parser_preserves_local_utc_double_shift_and_score_label() -> None:
    assert garmin_local_ms_to_iso(1782774480000) == "2026-06-29T23:08:00"

    assert parse_sleep(load_fixture("sleep.json")) == SleepValue(
        score=84,
        score_label="Good",
        hours=7.4,
        duration_str="7h 24m",
        hrv_overnight=58,
        start_local="2026-06-29T23:08:00",
        end_local="2026-06-30T06:32:00",
        in_bed_before_midnight=True,
    )


def test_each_parser_maps_recorded_responses_to_typed_metric_values() -> None:
    stats_today = load_fixture("stats_2026-06-30.json")
    stats_yesterday = load_fixture("stats_2026-06-29.json")

    assert parse_hrv(load_fixture("hrv.json")) == HrvValue(
        last_night_avg=55,
        weekly_avg=53,
        status="Balanced",
        baseline_low=42,
        baseline_high=68,
        feedback="Within baseline",
    )
    assert parse_resting_hr(stats_today) == RestingHrValue(bpm=51)
    assert parse_steps(stats_yesterday) == StepsValue(total=9250)
    assert parse_stress(stats_yesterday) == StressValue(avg=24, label="Low")
    assert parse_body_battery(stats_today) == BodyBatteryValue(
        high=89,
        low=38,
        most_recent=72,
        charged=51,
        drained=17,
    )
    assert parse_vo2max(load_fixture("max_metrics_2026-06-28.json")[0]) == Vo2MaxValue(value=49.2)
    assert parse_fitness_age(load_fixture("fitness_age.json")) == FitnessAgeValue(
        fitness_age=34.5,
        chronological_age=38,
        achievable=32.0,
    )
    assert parse_training_readiness(load_fixture("training_readiness.json")[0]) == (
        TrainingReadinessValue(
            score=72,
            level="Moderate",
            feedback="Good Day For Steady Aerobic Work",
        )
    )


def test_parse_runs_keeps_complete_running_activities_and_derives_pace() -> None:
    raw = [
        {
            "activityId": 12345678901,
            "startTimeLocal": "2026-06-29 06:30:00",
            "distance": 10000,
            "duration": 3120,
            "averageHR": 148,
            "maxHR": 172,
            "activityType": {"typeKey": "running"},
            "elevationGain": 42.5,
            "averageRunningCadenceInStepsPerMinute": 174,
        },
        {
            "activityId": "trail-1",
            "startTimeLocal": "2026-06-30T07:00:00",
            "distance": 5000,
            "duration": 1800,
            "averageHR": 140,
            "maxHR": 160,
            "activityType": {"typeKey": "trail_running"},
        },
        {
            "activityId": "treadmill-1",
            "startTimeLocal": "2026-06-30 12:00:00",
            "distance": 3000,
            "duration": 900,
            "activityType": {"typeKey": "treadmill_running"},
        },
        {
            "activityId": "track-1",
            "startTimeLocal": "2026-06-30 18:00:00",
            "distance": 1600,
            "duration": 360,
            "activityType": {"typeKey": "track_running"},
        },
        {
            "activityId": "walk-1",
            "startTimeLocal": "2026-06-30 19:00:00",
            "distance": 2000,
            "duration": 1200,
            "averageHR": 100,
            "maxHR": 110,
            "activityType": {"typeKey": "walking"},
        },
        {
            "activityId": "no-duration",
            "startTimeLocal": "2026-06-30 20:00:00",
            "distance": 4000,
            "averageHR": 150,
            "maxHR": 170,
            "activityType": {"typeKey": "running"},
        },
        None,
    ]

    runs = {run.activity_id: run for run in parse_runs(raw)}

    assert set(runs) == {"12345678901", "trail-1", "treadmill-1", "track-1"}
    assert runs["12345678901"] == Run(
        activity_id="12345678901",
        started_at=datetime(2026, 6, 29, 6, 30),
        distance_km=10.0,
        duration_s=3120,
        avg_pace_min_per_km=5.2,
        avg_hr=148,
        max_hr=172,
        activity_type="running",
        elevation_gain_m=42.5,
        avg_cadence=174,
    )
    assert runs["trail-1"] == Run(
        activity_id="trail-1",
        started_at=datetime(2026, 6, 30, 7, 0),
        distance_km=5.0,
        duration_s=1800,
        avg_pace_min_per_km=6.0,
        avg_hr=140,
        max_hr=160,
        activity_type="trail_running",
    )
    assert runs["treadmill-1"] == Run(
        activity_id="treadmill-1",
        started_at=datetime(2026, 6, 30, 12, 0),
        distance_km=3.0,
        duration_s=900,
        avg_pace_min_per_km=5.0,
        avg_hr=None,
        max_hr=None,
        activity_type="treadmill_running",
    )
    assert runs["track-1"] == Run(
        activity_id="track-1",
        started_at=datetime(2026, 6, 30, 18, 0),
        distance_km=1.6,
        duration_s=360,
        avg_pace_min_per_km=3.75,
        avg_hr=None,
        max_hr=None,
        activity_type="track_running",
    )


def test_parse_workouts_keeps_non_runs_and_runs() -> None:
    raw = [
        {
            "activityId": 55,
            "activityName": " Push ",
            "startTimeLocal": "2026-12-15 18:00:00",
            "duration": 3600,
            "distance": 3000,
            "calories": 420,
            "averageHR": 110,
            "maxHR": 145,
            "activityType": {"typeKey": "strength_training"},
        },
        {
            "activityId": "run-1",
            "activityName": "Treadmill",
            "startTimeLocal": "2026-12-16T07:00:00",
            "distance": 5000,
            "duration": 1800,
            "activityType": {"typeKey": "treadmill_running"},
        },
        {
            "activityId": "yoga-1",
            "activityName": "  ",
            "startTimeLocal": "2026-12-15 07:00:00",
            "activityType": {"typeKey": "yoga"},
        },
        {
            "activityId": "walk-1",
            "startTimeLocal": "2026-12-16 12:00:00",
            "distance": 2000,
            "duration": 1200,
            "activityType": {"typeKey": "walking"},
        },
        {
            "activityId": "multi-1",
            "startTimeLocal": "2026-12-14 09:00:00",
            "duration": 5400,
            "activityType": {"typeKey": "multi_sport"},
        },
        {
            "activityId": "new-sport",
            "startTimeLocal": "2026-12-14 15:00:00",
            "elapsedDuration": 600,
            "activityType": {"typeKey": "pickleball"},
        },
        {
            "activityId": "no-type",
            "startTimeLocal": "2026-12-14 16:00:00",
            "duration": 60,
            "distance": 1000,
        },
        {
            "activityId": "blank-type",
            "startTimeLocal": "2026-12-14 16:30:00",
            "duration": 60,
            "activityType": {"typeKey": "  "},
        },
        {
            "activityId": "named-type",
            "startTimeLocal": "2026-12-14 17:00:00",
            "duration": 0,
            "activityType": "breathwork",
        },
        {
            "activityId": "negative",
            "startTimeLocal": "2026-12-14 17:30:00",
            "duration": -5,
            "activityType": {"typeKey": "cardio"},
        },
        {
            "activityId": "midnight",
            "startTimeLocal": "2026-12-14 23:30:00",
            "duration": 3600,
            "activityType": {"typeKey": "strength_training"},
        },
        {
            "activityId": "aware",
            "startTimeLocal": "2026-12-15T18:00:00+08:00",
            "duration": 600,
            "activityType": {"typeKey": "yoga"},
        },
        {
            "activityId": "",
            "startTimeLocal": "2026-12-15 18:00:00",
            "duration": 600,
            "activityType": {"typeKey": "yoga"},
        },
        {"startTimeLocal": "2026-12-15 18:00:00", "activityType": {"typeKey": "yoga"}},
        {"activityId": "bad-start", "startTimeLocal": "not-a-time", "duration": 60},
        None,
    ]

    workouts = {workout.activity_id: workout for workout in parse_workouts(raw)}

    assert set(workouts) == {
        "55",
        "run-1",
        "yoga-1",
        "walk-1",
        "multi-1",
        "new-sport",
        "no-type",
        "blank-type",
        "named-type",
        "negative",
        "midnight",
    }
    assert workouts["55"] == Workout(
        activity_id="55",
        activity_type="strength_training",
        name="Push",
        started_at=datetime(2026, 12, 15, 18, 0),
        ended_at=datetime(2026, 12, 15, 19, 0),
        duration_s=3600,
        distance_km=3.0,
        calories=420,
        avg_hr=110,
        max_hr=145,
    )
    assert workouts["run-1"] == Workout(
        activity_id="run-1",
        activity_type="treadmill_running",
        name="Treadmill",
        started_at=datetime(2026, 12, 16, 7, 0),
        ended_at=datetime(2026, 12, 16, 7, 30),
        duration_s=1800,
        distance_km=5.0,
    )
    assert workouts["yoga-1"].name is None
    assert workouts["yoga-1"].duration_s is None
    assert workouts["yoga-1"].ended_at is None
    assert workouts["walk-1"].activity_type == "walking"
    assert workouts["multi-1"].activity_type == "multi_sport"
    assert workouts["multi-1"].duration_s == 5400
    assert workouts["new-sport"].activity_type == "pickleball"
    assert workouts["new-sport"].duration_s == 600
    assert workouts["no-type"].activity_type == "unknown"
    runs = {run.activity_id: run for run in parse_runs(raw)}
    assert set(runs) == {"run-1", "no-type"}
    assert runs["no-type"].activity_type == "running"
    assert runs["run-1"].activity_type == "treadmill_running"
    assert workouts["blank-type"].activity_type == "unknown"
    assert workouts["named-type"] == Workout(
        activity_id="named-type",
        activity_type="breathwork",
        name=None,
        started_at=datetime(2026, 12, 14, 17, 0),
        ended_at=datetime(2026, 12, 14, 17, 0),
        duration_s=0,
    )
    assert workouts["negative"].duration_s is None
    assert workouts["negative"].ended_at is None
    assert workouts["midnight"].ended_at == datetime(2026, 12, 15, 0, 30)


def test_latest_vo2max_uses_recent_outdoor_run_max_metrics() -> None:
    class StubClient:
        def get_activities(self, start: int, limit: int) -> list[dict]:
            assert (start, limit) == (0, 30)
            return load_fixture("activities_recent.json")

        def get_max_metrics(self, cdate: str) -> object:
            assert cdate == "2026-06-28"
            return load_fixture("max_metrics_2026-06-28.json")

    assert latest_vo2max(StubClient()) == Vo2MaxValue(value=49.2)
