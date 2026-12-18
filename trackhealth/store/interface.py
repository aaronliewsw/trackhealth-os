"""Public Store Protocol for one TrackHealth OS Instance."""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import NewType, Protocol

LocalWallTime = NewType("LocalWallTime", datetime)


@dataclass(frozen=True)
class DailySnapshot:
    on: date
    values: dict[str, object]


@dataclass(frozen=True)
class Reading:
    metric: str
    at: datetime
    value: float
    detail: dict[str, object] | None = None


@dataclass(frozen=True)
class SeriesPoint:
    at: date
    value: float


@dataclass(frozen=True)
class Run:
    activity_id: str
    started_at: LocalWallTime
    distance_km: float
    duration_s: int
    avg_pace_min_per_km: float | None
    avg_hr: int | None
    max_hr: int | None
    activity_type: str
    elevation_gain_m: float | None = None
    avg_cadence: int | None = None


@dataclass(frozen=True)
class Workout:
    """One Garmin activity of any type. `started_at` and `ended_at` are local wall time."""

    activity_id: str
    activity_type: str
    name: str | None
    started_at: LocalWallTime
    ended_at: LocalWallTime | None
    duration_s: int | None
    distance_km: float | None = None
    calories: int | None = None
    avg_hr: int | None = None
    max_hr: int | None = None


def local_wall_end(started_at: datetime, duration_s: int | None) -> LocalWallTime | None:
    """Local wall-clock end. Garmin does not send one; it is the start plus duration."""
    if duration_s is None:
        return None
    return LocalWallTime(started_at + timedelta(seconds=duration_s))


class Bucket(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"

    def start_of(self, on: date) -> date:
        if self is Bucket.WEEK:
            return on - timedelta(days=on.weekday())
        if self is Bucket.MONTH:
            return on.replace(day=1)
        return on

    def end_of(self, on: date) -> date:
        if self is Bucket.WEEK:
            return self.start_of(on) + timedelta(days=6)
        if self is Bucket.MONTH:
            return on.replace(day=monthrange(on.year, on.month)[1])
        return on


@dataclass(frozen=True)
class SyncBatch:
    snapshots: list[DailySnapshot]
    readings: list[Reading] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)
    token: str | None = field(default=None, repr=False)
    final_days: list[date] = field(default_factory=list)
    runs_between: tuple[date, date] | None = None
    workouts: list[Workout] = field(default_factory=list)
    workouts_between: tuple[date, date] | None = None


class Store(Protocol):
    def write(self, batch: SyncBatch) -> None:
        """Persist a Sync transaction for the Instance."""

    def latest_snapshot(self) -> DailySnapshot | None:
        """Return the newest Daily Snapshot, if the Instance has synced."""

    def series(
        self,
        metric: str,
        start: date,
        end: date,
        *,
        bucket: Bucket = Bucket.DAY,
        agg: str | None = None,
    ) -> list[SeriesPoint]:
        """Return a Metric trend for the requested date range."""

    def readings(self, metric: str, on: date) -> list[Reading]:
        """Return fine-grained Readings for a Metric on one date."""

    def runs(self, start: date, end: date) -> list[Run]:
        """Runs whose local start date is in [start, end], newest started_at first."""

    def workouts(self, start: date, end: date) -> list[Workout]:
        """Workouts whose local start date is in [start, end], newest started_at first."""

    def latest_day(self, metric: str) -> date | None: ...

    def final_days(self, start: date, end: date) -> set[date]:
        """Return the days in [start, end] whose stored values are Garmin's final values."""

    def load_token(self) -> str | None:
        """Return the decrypted Garmin Token, or None if never connected.

        Raises MissingEncryptionKey when a Token exists but TH_ENC_KEY is absent;
        there is no plaintext fallback.
        """

    def clear_token(self) -> None:
        """Remove any stored Garmin Token (disconnect the Garmin Account)."""
