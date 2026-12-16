"""Регрессии живого теста 2026-12-16: авто-восстановление сессий,
демо скрыто из продового bootstrap, async-preview с прогрессом и single-flight.
"""

from __future__ import annotations

import time
from pathlib import Path

from tunecrossing.core.models import Track
from tunecrossing.services.base import Capabilities
from tunecrossing.services.demo import DemoService
from tunecrossing.storage.db import Journal
from tunecrossing.ui.bridge import Api


def wait_for(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met within timeout")


class SlowDemo(DemoService):
    """Поиск с задержкой —preview гарантированно в работе при втором старте."""

    def search_catalog(self, query: Track):
        time.sleep(0.4)
        return super().search_catalog(query)


class StubAuth:
    def __init__(self, signed: bool = False) -> None:
        self._signed = signed
        self.login_called = False

    def restore(self) -> bool:
        self._signed = True
        return True

    def login(self):  # pragma: no cover — не должна вызываться при restore
        self.login_called = True
        raise AssertionError("login() вызван при живой сохранённой сессии")

    def logout(self) -> None:
        self._signed = False

    @property
    def is_signed_in(self) -> bool:
        return self._signed

    @property
    def display_name(self) -> str | None:
        return "Сохранённый Пользователь" if self._signed else None


class StubService:
    name = "yandex"
    display_name_ru = "Яндекс Музыка"
    display_name_en = "Yandex Music"

    def __init__(self) -> None:
        self.auth = StubAuth()
        self.capabilities = Capabilities(read_library=True, search=True)

    def account_name(self) -> str | None:
        return self.auth.display_name


def make_api(tmp_path: Path, service):
    def _factory(name: str, ctx) -> object:
        return service

    return Api(
        data_dir=tmp_path,
        journal=Journal(str(tmp_path / "tunecrossing.db")),
        service_factory=_factory,
    )


def evening_spec() -> dict:
    return {
        "source_kind": "library",
        "source_service": "demo",
        "destination_service": "demo",
        "groups": [{"name": "Вечер у реки", "kind": "playlist", "ref_id": "demo-pl-evening"}],
        "playlist_name_template": "{name} (Tunecrossing)",
    }


def test_bootstrap_hides_demo_by_default_and_shows_with_env(tmp_path, monkeypatch):
    api = make_api(tmp_path, DemoService())
    monkeypatch.delenv("TUNECROSSING_DEMO", raising=False)
    result = api.get_bootstrap()
    assert [s["id"] for s in result["services"]] == ["yandex", "spotify", "apple"]
    assert result["demo_available"] is False
    monkeypatch.setenv("TUNECROSSING_DEMO", "1")
    result = api.get_bootstrap()
    assert "demo" in [s["id"] for s in result["services"]]
    assert result["demo_available"] is True


def test_bootstrap_auto_restores_saved_yandex_session(tmp_path):
    stub = StubService()
    api = make_api(tmp_path, stub)
    result = api.get_bootstrap()
    yandex = next(s for s in result["services"] if s["id"] == "yandex")
    assert yandex["signed_in"] is True
    assert yandex["account_name"] == "Сохранённый Пользователь"
    assert stub.auth.login_called is False


def test_auth_start_prefers_restore_over_browser_login(tmp_path):
    stub = StubService()
    api = make_api(tmp_path, stub)
    assert api.set_consent("yandex", True)["ok"] is True
    started = api.auth_start("yandex")
    assert started["ok"] is True
    wait_for(lambda: api.auth_status("yandex")["state"] == "signed_in")
    assert stub.auth.login_called is False


def test_preview_async_progress_single_flight_and_result(tmp_path):
    api = make_api(tmp_path, SlowDemo())
    first = api.preview_start(evening_spec())
    assert first["ok"] is True and first["started"] is True
    second = api.preview_start(evening_spec())
    assert second["already"] is True
    assert second["preview_id"] == first["preview_id"]

    def done():
        return api.preview_status(first["preview_id"])["state"] == "done"

    wait_for(done)
    status = api.preview_status(first["preview_id"])
    assert status["done"] == status["total"] > 0
    assert status["job_id"] is not None
    assert status["result"]["ok"] is True
    assert status["result"]["items"]
