import base64
import json
import sys
import time
import types
from typing import Any

import pytest

from trackhealth.garmin import auth


class FakeConnectionError(Exception):
    pass


class FakeAuthError(Exception):
    pass


class FakeTooManyRequests(Exception):
    pass


def unexpired_token() -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    jwt = f"{part({'alg': 'none'})}.{part({'exp': int(time.time()) + 86400})}.sig"
    return json.dumps({"di_token": jwt, "di_refresh_token": "refresh", "di_client_id": "cid"})


def install_garmin(monkeypatch: pytest.MonkeyPatch, library_retries: int | None) -> list[str]:
    requests: list[str] = []

    class Client:
        def loads(self, token: str) -> None:
            self.token = token

        def dumps(self) -> str:
            return self.token

    class Garmin:
        def __init__(self) -> None:
            self.client = Client()
            if library_retries is not None:
                self.retry_attempts = library_retries

        def connectapi(self, path: str) -> Any:
            for _attempt in range((library_retries or 0) + 1):
                requests.append(path)
            raise FakeConnectionError("API Error 503 - Service Unavailable")

    garmin_module = types.ModuleType("garminconnect")
    garmin_module.Garmin = Garmin
    exceptions_module = types.ModuleType("garminconnect.exceptions")
    exceptions_module.GarminConnectAuthenticationError = FakeAuthError
    exceptions_module.GarminConnectConnectionError = FakeConnectionError
    exceptions_module.GarminConnectTooManyRequestsError = FakeTooManyRequests
    monkeypatch.setitem(sys.modules, "garminconnect", garmin_module)
    monkeypatch.setitem(sys.modules, "garminconnect.exceptions", exceptions_module)
    return requests


@pytest.fixture(autouse=True)
def no_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "_last_429_at", None)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


def test_a_profile_503_is_retried_only_by_a_library_that_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = install_garmin(monkeypatch, library_retries=3)

    with pytest.raises(FakeConnectionError):
        auth.resume(unexpired_token())

    assert len(requests) == 4


def test_a_profile_503_is_retried_by_us_when_the_library_does_not_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = install_garmin(monkeypatch, library_retries=None)

    with pytest.raises(FakeConnectionError):
        auth.resume(unexpired_token())

    assert len(requests) == 3


def test_the_installed_garminconnect_sends_one_retry_layer_on_a_profile_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import garminconnect
    import garminconnect.client
    from garminconnect.exceptions import GarminConnectConnectionError

    requests: list[str] = []

    def fail_with_503(self: Any, method: str, path: str, **kwargs: Any) -> Any:
        requests.append(path)
        raise GarminConnectConnectionError("API Error 503 - Service Unavailable")

    monkeypatch.setattr(garminconnect.client.Client, "_run_request", fail_with_503)
    library_retries = getattr(garminconnect.Garmin(), "retry_attempts", 0)

    with pytest.raises(GarminConnectConnectionError):
        auth.resume(unexpired_token())

    assert len(requests) == (library_retries + 1 if library_retries > 0 else 3)
