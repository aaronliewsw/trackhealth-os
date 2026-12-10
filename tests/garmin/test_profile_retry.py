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


LIBRARY_RETRIES = "API Error 503 - Service Unavailable"
LIBRARY_DOES_NOT_RETRY = "Connection broken: IncompleteRead"


def install_garmin(
    monkeypatch: pytest.MonkeyPatch,
    library_retries: int | None,
    error: str = LIBRARY_RETRIES,
    invalid_replies: int = 0,
) -> tuple[list[str], list[Any]]:
    requests: list[str] = []
    clients: list[Any] = []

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
            clients.append(self)

        def connectapi(self, path: str) -> Any:
            if len(requests) < invalid_replies:
                requests.append(path)
                return "<html>maintenance</html>"
            retries = getattr(self, "retry_attempts", 0) if error == LIBRARY_RETRIES else 0
            for _attempt in range(retries + 1):
                requests.append(path)
            raise FakeConnectionError(error)

    garmin_module = types.ModuleType("garminconnect")
    garmin_module.Garmin = Garmin
    exceptions_module = types.ModuleType("garminconnect.exceptions")
    exceptions_module.GarminConnectAuthenticationError = FakeAuthError
    exceptions_module.GarminConnectConnectionError = FakeConnectionError
    exceptions_module.GarminConnectTooManyRequestsError = FakeTooManyRequests
    monkeypatch.setitem(sys.modules, "garminconnect", garmin_module)
    monkeypatch.setitem(sys.modules, "garminconnect.exceptions", exceptions_module)
    return requests, clients


@pytest.fixture(autouse=True)
def no_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "_last_429_at", None)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


@pytest.mark.parametrize("library_retries", [None, 0, 3])
@pytest.mark.parametrize("error", [LIBRARY_RETRIES, LIBRARY_DOES_NOT_RETRY])
def test_a_failing_profile_request_is_retried_by_exactly_one_layer(
    monkeypatch: pytest.MonkeyPatch, library_retries: int | None, error: str
) -> None:
    requests, _clients = install_garmin(monkeypatch, library_retries, error)

    with pytest.raises(FakeConnectionError):
        auth.resume(unexpired_token())

    assert len(requests) == 3


@pytest.mark.parametrize("invalid_replies", [1, 2])
def test_an_invalid_profile_reply_then_a_503_stays_on_one_layer(
    monkeypatch: pytest.MonkeyPatch, invalid_replies: int
) -> None:
    requests, _clients = install_garmin(
        monkeypatch, library_retries=3, invalid_replies=invalid_replies
    )

    with pytest.raises(FakeConnectionError):
        auth.resume(unexpired_token())

    assert len(requests) == 3


def test_the_library_retry_is_restored_after_the_profile_loads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _requests, clients = install_garmin(monkeypatch, library_retries=3)

    with pytest.raises(FakeConnectionError):
        auth.resume(unexpired_token())

    assert clients[0].retry_attempts == 3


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

    with pytest.raises(GarminConnectConnectionError):
        auth.resume(unexpired_token())

    assert len(requests) == 3
