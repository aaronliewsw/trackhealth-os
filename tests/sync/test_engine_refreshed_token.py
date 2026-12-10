from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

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
    rejects_tokens = False

    def __init__(self) -> None:
        self.token = '{"di_token": null}'

    def loads(self, token: str) -> None:
        if self.rejects_tokens:
            raise FakeConnectionError("Token extraction loads() structurally failed")
        self.token = token

    def dumps(self) -> str:
        return self.token


PROFILE_ERRORS: dict[str, Any] = {
    "503": FakeConnectionError("API Error 503 - Service Unavailable"),
    "timeout": TimeoutError("read timed out"),
    "expired": FakeAuthError("401 Unauthorized"),
    "invalid profile": None,
}


@pytest.fixture
def install_garmin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TH_ENC_KEY", generate_key())
    monkeypatch.setattr(auth, "_last_429_at", None)
    monkeypatch.setattr(auth.time, "sleep", lambda _seconds: None)

    def install(error: BaseException | None, *, rejects_tokens: bool = False) -> SqliteStore:
        monkeypatch.setattr(RefreshingTokenClient, "rejects_tokens", rejects_tokens)

        class RefreshThenFailingGarmin:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                self.client = RefreshingTokenClient()

            def connectapi(self, path: str) -> object:
                self.client.token = "refreshed-token"
                if error is not None:
                    raise error
                return {}

        garmin_module = ModuleType("garminconnect")
        garmin_module.Garmin = RefreshThenFailingGarmin
        exceptions_module = ModuleType("garminconnect.exceptions")
        exceptions_module.GarminConnectAuthenticationError = FakeAuthError
        exceptions_module.GarminConnectConnectionError = FakeConnectionError
        exceptions_module.GarminConnectTooManyRequestsError = FakeTooManyRequestsError
        monkeypatch.setitem(sys.modules, "garminconnect", garmin_module)
        monkeypatch.setitem(sys.modules, "garminconnect.exceptions", exceptions_module)
        store = SqliteStore(str(tmp_path / "trackhealth.sqlite"))
        store.write(SyncBatch(snapshots=[], token="stored-token"))
        return store

    return install


@pytest.mark.parametrize("error", PROFILE_ERRORS.values(), ids=PROFILE_ERRORS.keys())
def test_sync_keeps_a_token_refreshed_before_resume_fails(install_garmin, error) -> None:
    store = install_garmin(error)

    outcome = SyncEngine(store).trigger_sync()

    assert outcome.state == "error"
    assert store.load_token() == "refreshed-token"


@pytest.mark.parametrize("error", PROFILE_ERRORS.values(), ids=PROFILE_ERRORS.keys())
def test_backfill_keeps_a_token_refreshed_before_resume_fails(install_garmin, error) -> None:
    store = install_garmin(error)

    outcome = SyncEngine(store).backfill()

    assert outcome.state == "error"
    assert store.load_token() == "refreshed-token"


def test_an_expired_session_after_a_refresh_still_reports_expired(install_garmin) -> None:
    store = install_garmin(PROFILE_ERRORS["expired"])
    engine = SyncEngine(store)

    engine.trigger_sync()

    assert engine.connection_state() == "expired"


@dataclass(frozen=True)
class RotatedGarth:
    def loads(self, token: str) -> None:
        _ = token

    def dumps(self) -> str:
        return "refreshed-token"


@dataclass(frozen=True)
class RotatedClient:
    garth: RotatedGarth


def failing_run(*_args: object, **_kwargs: object) -> object:
    raise RuntimeError("database is locked")


def test_sync_keeps_a_refreshed_token_when_the_pull_fails(install_garmin) -> None:
    store = install_garmin(None)
    engine = SyncEngine(
        store, resume=lambda _token: RotatedClient(garth=RotatedGarth()), run_pull=failing_run
    )

    outcome = engine.trigger_sync()

    assert outcome.state == "error"
    assert store.load_token() == "refreshed-token"


def test_backfill_keeps_a_refreshed_token_when_the_backfill_fails(install_garmin) -> None:
    store = install_garmin(None)
    engine = SyncEngine(
        store,
        resume=lambda _token: RotatedClient(garth=RotatedGarth()),
        run_backfill=failing_run,
    )

    outcome = engine.backfill()

    assert outcome.state == "error"
    assert store.load_token() == "refreshed-token"


def test_a_stored_token_that_fails_to_load_is_never_overwritten(install_garmin) -> None:
    store = install_garmin(None, rejects_tokens=True)

    outcome = SyncEngine(store).trigger_sync()

    assert outcome.state == "error"
    assert store.load_token() == "stored-token"
