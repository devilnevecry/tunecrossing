"""Мост UI (STEP 5): Api с демо-сервисами, без настоящих входов и сети."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from tunecrossing.core.models import PlaylistRef, Track
from tunecrossing.services.base import Capabilities, MusicService
from tunecrossing.services.demo import DemoAuthStrategy, DemoService
from tunecrossing.storage.db import Journal
from tunecrossing.ui.bridge import Api


@pytest.fixture()
def dest() -> DemoService:
    return DemoService()


@pytest.fixture()
def make_api(tmp_path: Path, dest: DemoService):
    def _factory(name: str, ctx) -> DemoService:  # noqa: ARG001 — демо для любого имени
        return dest

    def _make(**kwargs) -> Api:
        kwargs.setdefault("journal", Journal(str(tmp_path / "tunecrossing.db")))
        kwargs.setdefault("service_factory", _factory)
        return Api(data_dir=tmp_path, **kwargs)

    return _make


def wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met within timeout")


def evening_spec() -> dict:
    return {
        "source_kind": "library",
        "source_service": "demo",
        "destination_service": "demo",
        "groups": [{"name": "Вечер у реки", "kind": "playlist", "ref_id": "demo-pl-evening"}],
        "playlist_name_template": "{name} (Tunecrossing)",
    }


def test_bootstrap_shape(make_api) -> None:
    api = make_api()
    result = api.get_bootstrap()
    assert result["ok"] is True
    assert result["demo_available"] is True
    assert result["version"]
    assert result["settings"]["language"] == "ru"
    assert result["settings"]["check_updates"] is True
    ids = [s["id"] for s in result["services"]]
    assert ids == ["yandex", "spotify", "apple", "demo"]
    for svc in result["services"]:
        assert svc["name_ru"] and svc["name_en"]
        assert "read_library" in svc["capabilities"]
        assert "needs_consent" in svc and "needs_subscription_for_write" in svc
    apple = next(s for s in result["services"] if s["id"] == "apple")
    assert apple["needs_consent"] is True
    demo = next(s for s in result["services"] if s["id"] == "demo")
    assert demo["needs_consent"] is False


def test_bootstrap_real_apple_subscription(tmp_path: Path) -> None:
    # Без инжекции фабрики capabilities берутся у настоящих адаптеров.
    api = Api(data_dir=tmp_path, journal=Journal(":memory:"))
    result = api.get_bootstrap()
    apple = next(s for s in result["services"] if s["id"] == "apple")
    assert apple["needs_subscription_for_write"] is True
    assert apple["capabilities"]["write_needs_subscription"] is True


def test_consent_gate_blocks_then_allows(make_api) -> None:
    api = make_api()
    blocked = api.auth_start("spotify")
    assert blocked["ok"] is False
    assert blocked["consent_required"] is True
    assert blocked["error"]["code"] == "consent_required"
    allowed = api.set_consent("spotify", True)
    assert allowed["ok"] is True and allowed["consent"] is True
    started = api.auth_start("spotify")
    assert started["ok"] is True and started["started"] is True
    wait_for(lambda: api.auth_status("spotify")["state"] == "signed_in")
    status = api.auth_status("spotify")
    assert status["account_name"] == "Демо-пользователь"


def test_source_parse_text(make_api) -> None:
    api = make_api()
    result = api.source_parse_text("Лунный Хор — Туманы над водой\nЭхо Вершин - Каменный мост\n")
    assert result["ok"] is True
    assert result["count"] == 2
    assert result["tracks"][0]["title"] == "Туманы над водой"
    assert result["tracks"][0]["artists"] == ["Лунный Хор"]


def test_preview_totals_demo(make_api) -> None:
    api = make_api()
    result = api.preview_and_match(evening_spec())
    assert result["ok"] is True
    totals = result["totals"]
    assert totals["tracks"] == 4
    assert totals["auto"] > 0
    assert totals["review"] > 0
    assert totals["not_found"] > 0
    review_item = next(i for i in result["items"] if i["status"] == "review")
    assert review_item["candidates"]


def test_transfer_dry_run_writes_nothing(make_api, dest: DemoService) -> None:
    api = make_api()
    preview = api.preview_and_match(evening_spec())
    job_id = preview["job_id"]
    started = api.transfer_start(job_id, True, {})
    assert started["started"] is True
    wait_for(lambda: api.transfer_status(job_id)["state"] == "done")
    assert dest.created_playlists == {}
    assert dest.destination_liked == []


def test_transfer_real_run_with_manual_choice(make_api, dest: DemoService) -> None:
    api = make_api()
    preview = api.preview_and_match(evening_spec())
    job_id = preview["job_id"]
    review_item = next(i for i in preview["items"] if i["status"] == "review")
    candidate_track = review_item["candidates"][0]["track"]
    started = api.transfer_start(job_id, False, {str(review_item["idx"]): candidate_track})
    assert started["started"] is True
    wait_for(lambda: api.transfer_status(job_id)["state"] == "done")
    playlist = dest.destination_playlist_by_name("Вечер у реки (Tunecrossing)")
    assert playlist is not None
    assert any(t.source_id == "demo-cat-road-long" for t in playlist.tracks)


def test_pause_flag_observable(make_api) -> None:
    api = make_api()
    preview = api.preview_and_match(evening_spec())
    job_id = preview["job_id"]
    paused = api.transfer_pause(job_id)
    assert paused["paused"] is True
    started = api.transfer_start(job_id, True, {})
    assert started["state"] == "paused"
    status = api.transfer_status(job_id)
    assert status["state"] == "paused" and status["paused"] is True
    resumed = api.transfer_resume(job_id)
    assert resumed["paused"] is False
    wait_for(lambda: api.transfer_status(job_id)["state"] == "done")


def test_report_csv_contains_header(make_api) -> None:
    api = make_api()
    preview = api.preview_and_match(evening_spec())
    job_id = preview["job_id"]
    api.transfer_start(job_id, True, {})
    wait_for(lambda: api.transfer_status(job_id)["state"] == "done")
    csv_text = api.transfer_report_csv(job_id)
    assert isinstance(csv_text, str)
    assert csv_text.splitlines()[0].startswith("title,artists,album,status")


def test_settings_update_persist_reload(tmp_path: Path, dest: DemoService) -> None:
    def factory(name: str, ctx: object) -> DemoService:
        return dest

    first = Api(data_dir=tmp_path, journal=Journal(str(tmp_path / "a.db")),
                service_factory=factory)
    updated = first.update_settings({"language": "en", "theme": "dark"})
    assert updated["ok"] is True
    assert updated["settings"]["language"] == "en"
    assert updated["settings"]["theme"] == "dark"
    second = Api(data_dir=tmp_path, journal=Journal(str(tmp_path / "b.db")),
                 service_factory=factory)
    reloaded = second.get_settings()
    assert reloaded["settings"]["language"] == "en"
    assert reloaded["settings"]["theme"] == "dark"


def test_wipe_removes_settings_and_db(tmp_path: Path, dest: DemoService) -> None:
    def factory(name: str, ctx: object) -> DemoService:
        return dest

    api = Api(data_dir=tmp_path, journal=Journal(str(tmp_path / "tunecrossing.db")),
              service_factory=factory)
    api.update_settings({"language": "en"})
    assert (tmp_path / "settings.json").exists()
    assert (tmp_path / "tunecrossing.db").exists()
    result = api.wipe_all_data()
    assert result["ok"] is True
    assert not (tmp_path / "settings.json").exists()
    assert not (tmp_path / "tunecrossing.db").exists()


def test_check_updates_available_and_disabled(tmp_path: Path, dest: DemoService) -> None:
    def factory(name: str, ctx: object) -> DemoService:
        return dest

    def fetcher(repo: str) -> dict:
        assert repo == "devilnevecry/tunecrossing"
        return {"tag_name": "v9.9.9", "html_url": "https://example.test/releases/v9.9.9"}

    api = Api(data_dir=tmp_path, journal=Journal(":memory:"),
              service_factory=factory, update_fetcher=fetcher)
    result = api.check_updates()
    assert result["available"] is True
    assert result["latest_version"] == "9.9.9"
    assert result["url"] == "https://example.test/releases/v9.9.9"

    def forbidden(repo: str) -> dict:
        raise AssertionError("fetcher must not be called when disabled")

    disabled_api = Api(data_dir=tmp_path, journal=Journal(":memory:"),
                       service_factory=factory, update_fetcher=forbidden)
    disabled_api.update_settings({"check_updates": False})
    disabled = disabled_api.check_updates()
    assert disabled["disabled"] is True
    assert disabled["available"] is False


def test_check_updates_network_error_swallowed(tmp_path: Path, dest: DemoService) -> None:
    def factory(name: str, ctx: object) -> DemoService:
        return dest

    def broken(repo: str) -> dict:
        raise RuntimeError("connection failed access_token=supersecretvalue")

    api = Api(data_dir=tmp_path, journal=Journal(":memory:"),
              service_factory=factory, update_fetcher=broken)
    result = api.check_updates()
    assert result["ok"] is True
    assert result["available"] is False
    assert result["error_ru"]
    assert "supersecretvalue" not in repr(result)


class _LeakyService(MusicService):
    name = "demo"
    display_name_ru = "Демо-режим"
    display_name_en = "Demo"

    def __init__(self) -> None:
        super().__init__(auth=DemoAuthStrategy())
        self.capabilities = Capabilities(read_library=True)

    def list_playlists(self) -> list[PlaylistRef]:
        raise RuntimeError(
            "Authorization: Bearer SECRETTOKEN123 failed "
            r"at C:\Users\alice\secret\file.txt access_token=abc123secret"
        )


def test_error_sanitization(tmp_path: Path) -> None:
    leaky = _LeakyService()

    def factory(name: str, ctx: object) -> _LeakyService:
        return leaky

    api = Api(data_dir=tmp_path, journal=Journal(":memory:"), service_factory=factory)
    result = api.source_list("demo")
    assert result["ok"] is False
    assert "SECRETTOKEN123" not in repr(result)
    assert "alice" not in repr(result)
    diagnostics = api.copy_diagnostics(
        "Authorization: Bearer SECRETTOKEN123 access_token=abc123secret "
        r"C:\Users\alice\file.txt"
    )
    assert isinstance(diagnostics, str)
    assert "SECRETTOKEN123" not in diagnostics
    assert "abc123secret" not in diagnostics
    assert "alice" not in diagnostics
    assert "***" in diagnostics


def test_source_list_and_liked(tmp_path: Path, dest: DemoService) -> None:
    def factory(name: str, ctx: object) -> DemoService:
        return dest

    api = Api(data_dir=tmp_path, journal=Journal(":memory:"), service_factory=factory)
    listed = api.source_list("demo")
    assert listed["ok"] is True
    assert any(p["name"] == "Вечер у реки" for p in listed["playlists"])
    assert listed["liked_available"] is True
    liked = api.source_read_liked("demo")
    assert liked["ok"] is True and liked["count"] > 0
    assert all(isinstance(t, dict) for t in liked["tracks"])


def test_unknown_service_error_shape(make_api) -> None:
    api = make_api()
    result = api.auth_status("no-such-service")
    assert result["ok"] is False
    assert result["error"]["code"]
    assert result["error"]["message_ru"]
    assert result["error"]["message_en"]


def test_track_roundtrip_helpers() -> None:
    from tunecrossing.ui.bridge import track_from_dict, track_to_dict

    track = Track(title="Песня", artists=("Артист",), duration_ms=1000,
                  source_service="demo", source_id="x1")
    restored = track_from_dict(track_to_dict(track))
    assert restored.title == "Песня"
    assert restored.artists == ("Артист",)
