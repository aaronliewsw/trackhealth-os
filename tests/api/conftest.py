from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, tzinfo

import pytest

from trackhealth.api import routes


@pytest.fixture
def freeze_api_clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[datetime], None]:
    def freeze(instant: datetime) -> None:
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz: tzinfo | None = None) -> datetime:
                return instant.astimezone(tz) if tz is not None else instant.replace(tzinfo=None)

        monkeypatch.setattr(routes, "datetime", FrozenDatetime)

    return freeze
