from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pytest

from trackhealth.crypto import generate_key
from trackhealth.garmin import auth
from trackhealth.store.interface import SyncBatch
from trackhealth.store.sqlite import SqliteStore
from trackhealth.sync import SyncEngine


class FakeAuthError(Exception):
    pass


class FakeConnectionError(Exception):
    pass


class FakeTooManyRequestsError(Exception):
    pass


class RefreshingTokenClient:
    def __init__(self) -> None:
        self.token = ""

    def loads(self, token: str) -> None:
        self.token = token

    def dumps(self) -> str:
        return self.token


class RefreshThenRateLimitedGarmin:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.client = RefreshingTokenClient()

    def connectapi(self, path: str) -> object:
        self.client.token = "refreshed-token"
        raise FakeConnectionError("API Error 429 - Too Many Requests")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SqliteStore:
    monkeypatch.setenv("TH_ENC_KEY", generate_key())
    monkeypatch.setattr(auth, "_last_429_at", None)
    garmin_module = ModuleType("garminconnect")
    garmin_module.Garmin = RefreshThenRateLimitedGarmin
    exceptions_module = ModuleType("garminconnect.exceptions")
    exceptions_module.GarminConnectAuthenticationError = FakeAuthError
    exceptions_module.GarminConnectConnectionError = FakeConnectionError
    exceptions_module.GarminConnectTooManyRequestsError = FakeTooManyRequestsError
    monkeypatch.setitem(sys.modules, "garminconnect", garmin_module)
    monkeypatch.setitem(sys.modules, "garminconnect.exceptions", exceptions_module)
    store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
    store.write(SyncBatch(snapshots=[], token="stored-token"))
    return store


def test_sync_keeps_a_token_refreshed_before_a_429_during_resume(store: SqliteStore) -> None:
    engine = SyncEngine(store)

    with pytest.raises(auth.GarminRateLimitCooldown):
        engine.trigger_sync()

    assert store.load_token() == "refreshed-token"


def test_backfill_keeps_a_token_refreshed_before_a_429_during_resume(
    store: SqliteStore,
) -> None:
    engine = SyncEngine(store)

    with pytest.raises(auth.GarminRateLimitCooldown):
        engine.backfill()

    assert store.load_token() == "refreshed-token"
