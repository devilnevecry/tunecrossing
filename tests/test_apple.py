"""Тесты Apple-адаптера: httpx.MockTransport, синтетические JWT/куки.

Никакой реальной сети, аккаунтов, браузера и keyring ОС: весь HTTP —
MockTransport или фейковые callable, Playwright — фейковый объект,
токены — синтетические (генерируются в helper-ах, не литералами).
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import warnings
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from tunecrossing.core.errors import (
    AuthExpiredError,
    RateLimitedError,
    TunecrossingError,
)
from tunecrossing.core.models import PlaylistRef, Track
from tunecrossing.services.apple import (
    AppleAmpClient,
    AppleAuthStrategy,
    AppleMusicService,
    FavoritesWarning,
    InMemoryTokenStore,
    ITunesSearchClient,
    RateLimited,
    SessionExpired,
    SubscriptionRequired,
    decode_jwt,
    decode_jwt_claims,
    extract_amp_bearer,
    fetch_bearer_from_web,
    find_media_user_token,
    parse_apple_link,
)
from tunecrossing.services.base import Capabilities

FUTURE = 4_102_444_800  # 2100-01-01
PAST = 65_768_000  # ~1972 — заведомо истёк


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def make_jwt(payload: dict, header: dict | None = None) -> str:
    head = header or {"alg": "ES256", "typ": "JWT"}
    return ".".join(
        [
            _b64url(json.dumps(head, separators=(",", ":")).encode()),
            _b64url(json.dumps(payload, separators=(",", ":")).encode()),
            _b64url(b"synthetic-signature"),
        ]
    )


class FakeSleep:
    def __init__(self, clock_box: dict | None = None) -> None:
        self.calls: list[float] = []
        self.clock_box = clock_box

    def __call__(self, seconds: float) -> None:
        self.calls.append(float(seconds))
        if self.clock_box is not None:
            self.clock_box["now"] += float(seconds)


def amp_client(handler, **kwargs) -> AppleAmpClient:
    transport = httpx.MockTransport(handler)
    kwargs.setdefault("transport", transport)
    return AppleAmpClient(**kwargs)


def json_response(payload: dict, status: int = 200, headers: dict | None = None):
    return httpx.Response(status, json=payload, headers=headers or {})


def song_resource(song_id, name="Song", artist="Artist", album="Album",
                  duration=180000, isrc=None):
    attrs = {
        "name": name,
        "artistName": artist,
        "albumName": album,
        "durationInMillis": duration,
    }
    if isrc:
        attrs["isrc"] = isrc
    return {"id": str(song_id), "type": "songs", "attributes": attrs}


# ---------------------------------------------------------------------------
# Bearer: JWT-helpers и селекция
# ---------------------------------------------------------------------------


def test_decode_jwt_claims_and_header_synthetic():
    token = make_jwt({"iss": "AMPWebPlay", "exp": FUTURE, "sub": "x"})
    claims = decode_jwt_claims(token)
    assert claims["iss"] == "AMPWebPlay"
    assert claims["exp"] == FUTURE
    header, payload = decode_jwt(token)
    assert header["typ"] == "JWT"
    assert payload["sub"] == "x"
    with pytest.raises(ValueError):
        decode_jwt_claims("not-a-jwt")


def test_extract_amp_bearer_picks_longest_lived_same_tier():
    short = make_jwt({"iss": "AMPWebPlay", "exp": FUTURE + 100})
    long_ = make_jwt({"iss": "AMPWebPlay", "exp": FUTURE + 9999})
    js = f"var a='{short}'; var b=\"{long_}\";"
    assert extract_amp_bearer([js]) == long_


def test_extract_amp_bearer_expired_only_returns_none():
    expired = make_jwt({"iss": "AMPWebPlay", "exp": PAST})
    assert extract_amp_bearer([f"const t='{expired}';"]) is None
    assert extract_amp_bearer(["no tokens here"]) is None
    assert extract_amp_bearer([]) is None


def test_extract_amp_bearer_tier_priority_over_longevity():
    # AMPWebPlay (tier 0) короче, но выигрывает у web-iss (tier 2) длиннее.
    ampweb = make_jwt({"iss": "AMPWebPlay", "exp": FUTURE + 10})
    web_long = make_jwt({"iss": "some-web-player", "exp": FUTURE + 99999})
    assert extract_amp_bearer([ampweb, web_long]) == ampweb


def test_extract_amp_bearer_amp_web_play_flag_fallback():
    flagged = make_jwt(
        {"iss": "other-issuer", "exp": FUTURE, "flags": ["amp-web-play"]}
    )
    assert extract_amp_bearer([f"x='{flagged}'"]) == flagged


def test_fetch_bearer_from_web_via_fake_get_callable():
    token = make_jwt({"iss": "AMPWebPlay", "exp": FUTURE})
    requested: list[str] = []

    def fake_get(url: str):
        requested.append(url)
        if url.rstrip("/").endswith("music.apple.com"):
            return (
                '<html><script src="/assets/vendor-1.js"></script>'
                '<script src="/assets/index-abc123.js"></script></html>'
            )
        if "index-abc123" in url:
            return f"window.TOKEN='{token}';"
        return "no token here"

    result = fetch_bearer_from_web(fake_get)
    assert result == token
    assert requested[0].rstrip("/").endswith("music.apple.com")
    assert any("index-abc123" in u for u in requested)


def test_fetch_bearer_from_web_via_httpx_client():
    token = make_jwt({"iss": "AMPWebPlayExtra", "exp": FUTURE})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(
                200, text='<script src="/assets/index-xyz.js"></script>'
            )
        return httpx.Response(200, text=f"token = '{token}'")

    client = httpx.Client(
        base_url="https://music.apple.com",
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    )
    assert fetch_bearer_from_web(client) == token
    assert fetch_bearer_from_web(httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(404)
    ))) is None


# ---------------------------------------------------------------------------
# Cookie media-user-token
# ---------------------------------------------------------------------------


def test_find_media_user_token_variants():
    cookies = [
        {"name": "session", "value": "abc", "domain": ".apple.com"},
        {"name": "media-user-token", "value": "MUT-123", "domain": ".apple.com"},
    ]
    assert find_media_user_token(cookies) == "MUT-123"
    assert find_media_user_token([]) is None
    assert find_media_user_token(None) is None
    assert find_media_user_token({"media-user-token": "MUT-dict"}) == "MUT-dict"
    objs = [SimpleNamespace(name="Media-User-Token", value="MUT-obj")]
    assert find_media_user_token(objs) == "MUT-obj"
    empty_first = [
        {"name": "media-user-token", "value": ""},
        {"name": "media-user-token", "value": "MUT-second"},
    ]
    assert find_media_user_token(empty_first) == "MUT-second"


# ---------------------------------------------------------------------------
# iTunes Search: парсинг, нет auth, пейсинг
# ---------------------------------------------------------------------------


def _itunes_payload():
    return {
        "resultCount": 3,
        "results": [
            {
                "trackId": 123456789,
                "trackName": "Song One",
                "artistName": "Artist One",
                "collectionName": "Album One",
                "trackTimeMillis": 201000,
                "previewUrl": "https://example.invalid/preview.m4a",
                "artworkUrl100": "https://example.invalid/art.jpg",
            },
            {
                "trackId": 987654321,
                "trackName": "Song Two",
                "artistName": "Artist Two",
                "collectionName": "Album Two",
                "trackTimeMillis": 180500,
            },
            {"trackName": "No Id Song", "artistName": "Nobody"},
        ],
    }


def test_itunes_parse_no_auth_and_params():
    captured: dict = {}
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        captured["headers"] = dict(request.headers)
        captured["params"] = dict(request.url.params)
        captured["path"] = request.url.path
        return json_response(_itunes_payload())

    sleep = FakeSleep()
    client = ITunesSearchClient(
        transport=httpx.MockTransport(handler),
        sleeper=sleep,
        min_interval=0,
        storefront="ru",
    )
    tracks = client.search("Artist One Song One", limit=25)
    assert len(tracks) == 2  # элемент без trackId отброшен санити-фильтром
    first = tracks[0]
    assert first.source_service == "apple"
    assert first.source_id == "123456789"  # trackId == catalog id
    assert first.title == "Song One"
    assert first.artists == ("Artist One",)
    assert first.album == "Album One"
    assert first.duration_ms == 201000
    assert first.isrc is None
    assert first.extra["apple_id"] == "123456789"
    # preview_url — только метаданные в extra; аудио никуда не качается
    assert first.extra["preview_url"].endswith("preview.m4a")
    assert all("preview.m4a" not in url for url in requested_urls)
    # без авторизации: ни Authorization, ни Music-User-Token
    headers = {k.lower(): v for k, v in captured["headers"].items()}
    assert "authorization" not in headers
    assert "music-user-token" not in headers
    assert captured["path"] == "/search"
    assert captured["params"]["media"] == "music"
    assert captured["params"]["entity"] == "song"
    assert captured["params"]["limit"] == "25"
    assert captured["params"]["country"] == "ru"
    assert captured["params"]["term"] == "Artist One Song One"


def test_itunes_pacing_min_interval_with_fake_clock():
    clock_box = {"now": 1000.0}

    def handler(request: httpx.Request) -> httpx.Response:
        return json_response(_itunes_payload())

    sleep = FakeSleep(clock_box)
    client = ITunesSearchClient(
        transport=httpx.MockTransport(handler),
        sleeper=sleep,
        clock=lambda: clock_box["now"],
        min_interval=3.0,
    )
    client.search("one")
    assert sleep.calls == []  # первый запрос без паузы
    client.search("two")
    assert sleep.calls == [3.0]  # второй — добор до интервала 3.0с (~20/мин)


def test_itunes_search_catalog_builds_artist_title_query():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["term"] = request.url.params.get("term")
        return json_response(_itunes_payload())

    client = ITunesSearchClient(
        transport=httpx.MockTransport(handler), min_interval=0
    )
    query = Track(
        title="Song One",
        artists=("Artist One", "Second Artist"),
        source_service="spotify",
        source_id="sp-1",
    )
    tracks = client.search_catalog(query)
    assert captured["term"] == "Artist One Second Artist Song One"
    assert tracks and tracks[0].source_id == "123456789"


# ---------------------------------------------------------------------------
# Amp: заголовки, probe 40015, плейлисты и треки
# ---------------------------------------------------------------------------


def test_amp_headers_and_library_playlists_pagination():
    seen_headers: list[dict] = []
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        paths.append(request.url.path)
        if "offset" in request.url.params:
            return json_response(
                {"data": [{"id": "p.second", "attributes": {"name": "Second"}}]}
            )
        return json_response(
            {
                "data": [{"id": "p.first", "attributes": {"name": "First"}}],
                "next": (
                    "https://amp-api.music.apple.com/v1/me/library/playlists"
                    "?offset=100&limit=100"
                ),
            }
        )

    client = amp_client(
        handler, bearer="test-bearer-1", music_user_token="MUT-xyz"
    )
    refs = client.list_library_playlists()
    assert [r.id for r in refs] == ["p.first", "p.second"]
    assert [r.name for r in refs] == ["First", "Second"]
    assert all(isinstance(r, PlaylistRef) for r in refs)
    headers = {k.lower(): v for k, v in seen_headers[0].items()}
    assert headers["authorization"] == "Bearer test-bearer-1"
    assert headers["music-user-token"] == "MUT-xyz"
    assert headers["origin"] == "https://music.apple.com"
    assert headers["referer"] == "https://music.apple.com/"
    assert paths == ["/v1/me/library/playlists"] * 2


def test_amp_no_bearer_sends_no_authorization():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = {k.lower(): v for k, v in request.headers.items()}
        return json_response({"data": []})

    client = amp_client(handler)  # bearer не задан — хардкода нет
    assert client.list_library_playlists() == []
    assert "authorization" not in captured["headers"]


def test_amp_client_without_base_url_resolves_v1_path():
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        return json_response({"data": []})

    external = httpx.Client(transport=httpx.MockTransport(handler))
    client = AppleAmpClient(bearer="b", client=external)
    client.list_library_playlists()
    assert paths == ["/v1/me/library/playlists"]


def test_probe_subscription_ok_and_40015_mapping():
    ok = amp_client(
        lambda req: json_response({"data": []}),
        bearer="b",
        music_user_token="m",
    )
    assert ok.probe_subscription() is True

    def handler_40015(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("limit") == "1"
        return json_response(
            {"errors": [{"code": 40015, "title": "No Cloud Library"}]},
            status=400,
        )

    client = amp_client(handler_40015, bearer="b", music_user_token="m")
    with pytest.raises(SubscriptionRequired) as excinfo:
        client.probe_subscription()
    err = excinfo.value
    assert isinstance(err, TunecrossingError)
    assert err.code == "subscription_required"
    assert "Для записи нужна подписка Apple Music" in err.message_ru
    assert "subscription" in err.message_en.lower()


def test_get_library_playlist_tracks_parse():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/library/playlists/p.abc/tracks"
        return json_response(
            {
                "data": [
                    song_resource(" LIB1 ".strip(), "Lib Song", "Lib Artist",
                                  "Lib Album", 123000, isrc="usrc1234567"),
                    {"id": "broken", "attributes": {}},
                ]
            }
        )

    client = amp_client(handler, bearer="b", music_user_token="m")
    tracks = client.get_library_playlist_tracks("p.abc")
    assert len(tracks) == 1
    track = tracks[0]
    assert track.source_id == "LIB1"
    assert track.extra["apple_id"] == "LIB1"
    assert track.title == "Lib Song"
    assert track.artists == ("Lib Artist",)
    assert track.duration_ms == 123000
    assert track.isrc == "USRC1234567"  # нормализован Track.__post_init__


def test_get_catalog_playlist_tracks_url_and_storefront():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        return json_response(
            {"data": [song_resource("CAT1", "Cat Song", "Cat Artist")]}
        )

    client = amp_client(handler, bearer="anon-bearer")
    tracks = client.get_catalog_playlist_tracks("pl.xyz", storefront="ru")
    assert captured["path"] == "/v1/catalog/ru/playlists/pl.xyz/tracks"
    assert [t.source_id for t in tracks] == ["CAT1"]


# ---------------------------------------------------------------------------
# Amp: create + add (пейсинг, 429 retry-after/экспонента), favorites
# ---------------------------------------------------------------------------


def test_create_and_add_sequence_pacing_one_by_one():
    events: list[tuple[str, str, str]] = []
    sleep = FakeSleep()

    def handler(request: httpx.Request) -> httpx.Response:
        added_id = ""
        if request.content:
            body = json.loads(request.content.decode())
            data = body.get("data") or []
            if data:
                assert data[0].get("type") == "songs"
                added_id = str(data[0].get("id", ""))
        events.append((request.method, request.url.path, added_id))
        if request.method == "POST" and request.url.path.endswith(
            "/me/library/playlists"
        ):
            body = json.loads(request.content.decode())
            assert body == {"attributes": {"name": "My Mix"}}
            return json_response(
                {"data": [{"id": "p.created", "attributes": {"name": "My Mix"}}]},
                status=201,
            )
        return httpx.Response(204)

    client = amp_client(
        handler, bearer="b", music_user_token="m", sleep=sleep, pacing=1.0
    )
    playlist_id = client.create_playlist("My Mix")
    assert playlist_id == "p.created"
    client.add_tracks(playlist_id, ["111", "222", "333"])
    assert events == [
        ("POST", "/v1/me/library/playlists", ""),
        ("POST", "/v1/me/library/playlists/p.created/tracks", "111"),
        ("POST", "/v1/me/library/playlists/p.created/tracks", "222"),
        ("POST", "/v1/me/library/playlists/p.created/tracks", "333"),
    ]
    # пейсинг между треками, не перед первым и не после последнего
    assert sleep.calls == [1.0, 1.0]


def test_add_tracks_429_honors_retry_after_with_fake_sleep():
    sleep = FakeSleep()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(
                429, json={"errors": [{"code": 429}]},
                headers={"Retry-After": "2"},
            )
        return httpx.Response(204)

    client = amp_client(
        handler, bearer="b", music_user_token="m", sleep=sleep, pacing=0
    )
    client.add_tracks("p.x", ["111"])
    assert calls["n"] == 2
    assert sleep.calls == [2.0]  # ровно Retry-After, без реального ожидания


def test_add_tracks_429_exponential_backoff_then_success():
    sleep = FakeSleep()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            return httpx.Response(429, json={"errors": []})
        return httpx.Response(204)

    client = amp_client(
        handler, bearer="b", music_user_token="m", sleep=sleep,
        pacing=0, backoff_base=1.0,
    )
    client.add_tracks("p.x", ["111"])
    assert sleep.calls == [1.0, 2.0]


def test_add_tracks_429_exhausts_retries_raises_rate_limited():
    sleep = FakeSleep()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            429, json={"errors": []}, headers={"Retry-After": "5"}
        )

    client = amp_client(
        handler, bearer="b", music_user_token="m", sleep=sleep,
        pacing=0, max_retries=3,
    )
    with pytest.raises(RateLimited) as excinfo:
        client.add_tracks("p.x", ["111"])
    assert isinstance(excinfo.value, RateLimitedError)
    assert excinfo.value.retry_after == 5.0
    assert calls["n"] == 4  # первый запрос + max_retries повторов
    assert sleep.calls == [5.0, 5.0, 5.0]


def test_add_favorite_payload_and_no_remove_surface():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content.decode())
        captured["mut"] = request.headers.get("Music-User-Token")
        return httpx.Response(204)

    client = amp_client(handler, bearer="b", music_user_token="MUT-1")
    client.add_favorite(["111", "222"])
    assert captured["method"] == "POST"
    assert captured["path"] == "/v1/me/favorites"
    assert captured["body"] == {
        "data": [
            {"id": "111", "type": "songs"},
            {"id": "222", "type": "songs"},
        ]
    }
    assert captured["mut"] == "MUT-1"
    # Удаления избранного не существует ни как метода, ни как эндпоинта.
    for attr in ("remove_favorite", "remove_favorites", "unlike", "unlike_tracks"):
        assert not hasattr(client, attr)
    service = _service_with_fake_amp()
    assert not hasattr(service, "unlike_tracks")


def test_add_favorite_404_is_warning_type():
    def handler(request: httpx.Request) -> httpx.Response:
        return json_response({"errors": [{"code": 404}]}, status=404)

    client = amp_client(handler, bearer="b", music_user_token="m")
    with pytest.raises(FavoritesWarning) as excinfo:
        client.add_favorite(["111"])
    assert isinstance(excinfo.value, TunecrossingError)
    assert excinfo.value.code == "favorites_warning"


def test_search_isrc_url_and_bearer_only_headers():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["isrc"] = request.url.params.get("filter[isrc]")
        captured["headers"] = {
            k.lower(): v for k, v in request.headers.items()
        }
        return json_response(
            {"data": [song_resource("S1", "Found", "Artist", isrc="USXX123")]}
        )

    client = amp_client(handler, bearer="anon-bearer")  # без MUT
    tracks = client.search_isrc("USXX123")
    assert captured["path"] == "/v1/catalog/us/songs"
    assert captured["isrc"] == "USXX123"
    assert captured["headers"]["authorization"] == "Bearer anon-bearer"
    assert "music-user-token" not in captured["headers"]
    assert [t.source_id for t in tracks] == ["S1"]
    assert tracks[0].isrc == "USXX123"


def test_amp_401_refreshes_bearer_once():
    calls = {"n": 0}
    auth_headers: list[str | None] = []
    refresh_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        auth_headers.append(request.headers.get("Authorization"))
        if calls["n"] == 1:
            return json_response({"errors": [{"code": 401}]}, status=401)
        return json_response({"data": []})

    def refresher():
        refresh_calls["n"] += 1
        return "fresh-bearer"

    client = amp_client(
        handler, bearer="stale-bearer", music_user_token="m",
        bearer_refresher=refresher,
    )
    assert client.list_library_playlists() == []
    assert refresh_calls["n"] == 1
    assert auth_headers == ["Bearer stale-bearer", "Bearer fresh-bearer"]


def test_amp_401_403_map_to_session_expired():
    for status in (401, 403):
        client = amp_client(
            lambda req, s=status: json_response({"errors": []}, status=s),
            bearer="b",
            music_user_token="m",
        )
        with pytest.raises(SessionExpired) as excinfo:
            client.list_library_playlists()
        assert isinstance(excinfo.value, AuthExpiredError)


# ---------------------------------------------------------------------------
# Ссылки
# ---------------------------------------------------------------------------


def test_parse_apple_link_variants():
    full = parse_apple_link(
        "https://music.apple.com/ru/playlist/vecernij-miks/pl.123abc?ls=1"
    )
    assert full is not None
    assert full.storefront == "ru"
    assert full.playlist_id == "pl.123abc"
    assert full.id == "pl.123abc"
    assert full.slug == "vecernij-miks"

    no_storefront = parse_apple_link(
        "https://music.apple.com/playlist/my-mix/pl.999/"
    )
    assert no_storefront is not None
    assert no_storefront.storefront == "us"
    assert no_storefront.playlist_id == "pl.999"

    no_slug = parse_apple_link("https://music.apple.com/us/playlist/pl.555")
    assert no_slug is not None
    assert no_slug.slug is None
    assert no_slug.playlist_id == "pl.555"

    assert parse_apple_link("https://example.com/playlist/pl.1") is None
    assert parse_apple_link("https://music.apple.com/us/album/x/123") is None
    assert parse_apple_link("") is None


# ---------------------------------------------------------------------------
# AuthStrategy: restore/logout, cookie→keyring логин на фейковом браузере
# ---------------------------------------------------------------------------


def test_auth_restore_and_logout_with_in_memory_store():
    store = InMemoryTokenStore(
        {("tunecrossing", "apple-music-user-token"): "MUT-stored"}
    )
    auth = AppleAuthStrategy(token_store=store)
    assert auth.restore() is True
    assert auth.is_signed_in is True
    assert auth.music_user_token == "MUT-stored"
    assert auth.display_name is None  # имя аккаунта UNVERIFIED → None

    auth.logout()
    assert store.get("tunecrossing", "apple-music-user-token") is None
    assert auth.music_user_token is None
    assert auth.is_signed_in is False
    assert auth.restore() is False


class _FakePage:
    def __init__(self, record: list) -> None:
        self._record = record

    def goto(self, url, **kwargs):
        self._record.append(("goto", url, kwargs))


class _FakeContext:
    def __init__(self, page, cookie_batches, record):
        self.pages = [page]
        self._batches = list(cookie_batches)
        self._record = record
        self.closed = False

    def cookies(self):
        self._record.append(("cookies", None, None))
        if self._batches:
            return self._batches.pop(0)
        return []

    def close(self):
        self.closed = True
        self._record.append(("close", None, None))


class _FakeChromium:
    def __init__(self, context, record, fail_channels=()):
        self._context = context
        self._record = record
        self._fail = set(fail_channels)

    def launch_persistent_context(self, **kwargs):
        self._record.append(("launch", kwargs.get("channel"), kwargs))
        if kwargs.get("channel") in self._fail:
            raise RuntimeError("no such channel (fake)")
        return self._context


def _fake_playwright_factory(context, record, fail_channels=()):
    fake_pw = SimpleNamespace(
        chromium=_FakeChromium(context, record, fail_channels)
    )

    class _CM:
        def __enter__(self_inner):
            return fake_pw

        def __exit__(self_inner, *exc):
            return False

    return lambda: _CM()


def test_auth_login_polls_cookies_stores_mut_and_scrapes_bearer(tmp_path):
    record: list = []
    page = _FakePage(record)
    context = _FakeContext(
        page,
        [
            [],
            [{"name": "other", "value": "x"}],
            [{"name": "media-user-token", "value": "MUT-from-browser"}],
        ],
        record,
    )
    sleep = FakeSleep()
    store = InMemoryTokenStore()
    auth = AppleAuthStrategy(
        token_store=store,
        profile_dir=tmp_path / "apple-profile",
        sleeper=sleep,
        poll_interval=0.5,
        login_timeout=30.0,
        bearer_fetcher=lambda: "bearer-from-login",
        sync_playwright_factory=_fake_playwright_factory(context, record),
    )
    assert auth.login() is None
    gotos = [r for r in record if r[0] == "goto"]
    assert gotos and gotos[0][1] == "https://music.apple.com/"
    launches = [r for r in record if r[0] == "launch"]
    assert launches[0][1] == "chrome"  # порядок chrome → msedge
    assert launches[0][2]["headless"] is False  # только видимый браузер
    assert launches[0][2]["user_data_dir"] == str(tmp_path / "apple-profile")
    assert sleep.calls == [0.5, 0.5]  # два пустых опроса, третий нашёл cookie
    assert store.get("tunecrossing", "apple-music-user-token") == "MUT-from-browser"
    assert auth.music_user_token == "MUT-from-browser"
    assert auth.bearer == "bearer-from-login"  # bearer собран при логине
    assert context.closed is True


def test_auth_login_channel_fallback_to_msedge(tmp_path):
    record: list = []
    page = _FakePage(record)
    context = _FakeContext(
        page,
        [[{"name": "media-user-token", "value": "MUT-edge"}]],
        record,
    )
    store = InMemoryTokenStore()
    auth = AppleAuthStrategy(
        token_store=store,
        profile_dir=tmp_path / "profile",
        sleeper=FakeSleep(),
        bearer_fetcher=lambda: "b",
        sync_playwright_factory=_fake_playwright_factory(
            context, record, fail_channels=("chrome",)
        ),
    )
    auth.login()
    channels = [r[1] for r in record if r[0] == "launch"]
    assert channels == ["chrome", "msedge"]
    assert store.get("tunecrossing", "apple-music-user-token") == "MUT-edge"


def test_apple_module_import_safe_without_playwright():
    # Импорт модуля не должен требовать playwright: он ленив внутри login().
    src = Path(__file__).resolve().parent.parent / "src"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src)
    code = (
        "import sys; import tunecrossing.services.apple; "
        "assert 'playwright' not in sys.modules, 'playwright imported eagerly'; "
        "print('ok')"
    )
    started = time.time()
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ok" in proc.stdout
    assert time.time() - started < 60


# ---------------------------------------------------------------------------
# Сервис: capabilities, публичная ссылка, поиск, запись, account_name
# ---------------------------------------------------------------------------


class _FakeAmp:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.isrc_results: list[Track] = []
        self.catalog_tracks: list[Track] = []
        self.created_id = "p.created-by-fake"
        self.fail_favorite_404 = False

    def search_isrc(self, isrc):
        self.calls.append(("search_isrc", isrc))
        return list(self.isrc_results)

    def get_catalog_playlist_tracks(self, pl_id, storefront=None):
        self.calls.append(("catalog_tracks", pl_id, storefront))
        return list(self.catalog_tracks)

    def get_library_playlist_tracks(self, pid):
        self.calls.append(("library_tracks", pid))
        return list(self.catalog_tracks)

    def list_library_playlists(self):
        self.calls.append(("list_playlists",))
        return [PlaylistRef(id="p.one", name="One", track_count=1)]

    def create_playlist(self, name):
        self.calls.append(("create_playlist", name))
        return self.created_id

    def add_tracks(self, pid, ids):
        self.calls.append(("add_tracks", pid, list(ids)))

    def add_favorite(self, ids):
        self.calls.append(("add_favorite", list(ids)))
        if self.fail_favorite_404:
            raise FavoritesWarning()

    def get_storefront(self):
        self.calls.append(("get_storefront",))
        return "ru"

    def probe_subscription(self):
        self.calls.append(("probe_subscription",))
        return True

    def get_favorite_tracks(self):
        self.calls.append(("get_favorite_tracks",))
        return list(self.catalog_tracks)

    def get_library_songs(self):
        self.calls.append(("get_library_songs",))
        return []


class _FakeITunes:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.results: list[Track] = []

    def search_catalog(self, query):
        self.calls.append(("search_catalog", query))
        return list(self.results)


def _service_with_fake_amp(**kw):
    fake_amp = _FakeAmp()
    fake_itunes = _FakeITunes()
    service = AppleMusicService(
        amp_client=fake_amp, itunes_client=fake_itunes, **kw
    )
    return service, fake_amp, fake_itunes


def test_service_capabilities():
    service, _amp, _itunes = _service_with_fake_amp()
    caps = service.capabilities
    assert isinstance(caps, Capabilities)
    assert caps.read_library is True
    assert caps.read_public_link is True
    assert caps.search is True
    assert caps.write_playlists is True
    assert caps.write_likes is True  # favorites ADD only
    assert caps.write_needs_subscription is True
    assert service.name == "apple"


def test_service_read_public_link_uses_catalog_and_link_storefront():
    service, fake_amp, _itunes = _service_with_fake_amp()
    fake_amp.catalog_tracks = [
        Track(title="Pub", artists=("Pub Artist",), source_service="apple",
              source_id="S1")
    ]
    playlist = service.read_public_link(
        "https://music.apple.com/ru/playlist/moj-miks/pl.pub123?ls=1"
    )
    assert fake_amp.calls == [("catalog_tracks", "pl.pub123", "ru")]
    assert playlist.id == "pl.pub123"
    assert playlist.source == "apple"
    assert [t.source_id for t in playlist.tracks] == ["S1"]
    assert "moj miks" in playlist.name.lower()


def test_service_search_isrc_first_when_configured():
    service, fake_amp, fake_itunes = _service_with_fake_amp()
    found = Track(title="Found", artists=("A",), source_service="apple",
                  source_id="S9")
    fake_amp.isrc_results = [found]
    fake_itunes.results = [
        Track(title="Wrong", source_service="apple", source_id="W1")
    ]
    query = Track(title="Found", artists=("A",), isrc="USXX1234567",
                  source_service="spotify", source_id="sp1")
    result = service.search_catalog(query)
    assert [t.source_id for t in result] == ["S9"]
    assert fake_amp.calls == [("search_isrc", "USXX1234567")]
    assert fake_itunes.calls == []  # iTunes не дёргался при ISRC


def test_service_search_falls_back_to_itunes_without_isrc():
    service, fake_amp, fake_itunes = _service_with_fake_amp()
    fake_itunes.results = [
        Track(title="Hit", artists=("A",), source_service="apple",
              source_id="IT1")
    ]
    query = Track(title="Hit", artists=("A",), source_service="spotify",
                  source_id="sp2")
    result = service.search_catalog(query)
    assert [t.source_id for t in result] == ["IT1"]
    assert fake_amp.calls == []
    assert fake_itunes.calls and fake_itunes.calls[0][0] == "search_catalog"


def test_service_create_add_and_like_use_apple_ids():
    service, fake_amp, _itunes = _service_with_fake_amp()
    new_id = service.create_playlist("Road Mix")
    assert new_id == "p.created-by-fake"
    service.add_tracks(
        new_id,
        [
            Track(title="A", source_service="spotify", source_id="sp-1",
                  extra={"apple_id": "APPLE-1"}),
            Track(title="B", source_service="apple", source_id="APPLE-2"),
        ],
    )
    service.like_tracks(
        [Track(title="C", source_service="apple", source_id="APPLE-3")]
    )
    assert ("create_playlist", "Road Mix") in fake_amp.calls
    assert ("add_tracks", "p.created-by-fake", ["APPLE-1", "APPLE-2"]) in fake_amp.calls
    assert ("add_favorite", ["APPLE-3"]) in fake_amp.calls


def test_service_like_tracks_favorites_404_warns_not_raises():
    service, fake_amp, _itunes = _service_with_fake_amp()
    fake_amp.fail_favorite_404 = True
    track = Track(title="C", source_service="apple", source_id="APPLE-3")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        service.like_tracks([track])  # не должно бросить
    assert service.last_warning is not None
    assert isinstance(service.last_warning, FavoritesWarning)
    assert any(issubclass(w.category, UserWarning) for w in caught)


def test_service_account_name_none_but_signed_in_flag_from_mut():
    store = InMemoryTokenStore(
        {("tunecrossing", "apple-music-user-token"): "MUT-svc"}
    )
    auth = AppleAuthStrategy(token_store=store)
    service = AppleMusicService(auth=auth, amp_client=_FakeAmp())
    assert auth.restore() is True
    assert service.is_signed_in is True
    # Имя аккаунта формой /me/storefront не верифицировано → None;
    # подпись UI — имя сервиса (fallback), documented in account_name().
    assert service.account_name() is None
    assert service.display_name_ru == "Apple Music"


def test_service_full_flow_create_add_via_mock_transport():
    events: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events.append(f"{request.method} {request.url.path}")
        if request.method == "POST" and request.url.path.endswith(
            "/me/library/playlists"
        ):
            return json_response(
                {"data": [{"id": "p.flow", "attributes": {"name": "Flow"}}]},
                status=201,
            )
        if request.url.path.endswith("/me/favorites"):
            return httpx.Response(204)
        return httpx.Response(204)

    sleep = FakeSleep()
    service = AppleMusicService(
        bearer="b",
        music_user_token="m",
        transport=httpx.MockTransport(handler),
        sleep=sleep,
    )
    new_id = service.create_playlist("Flow")
    service.add_tracks(
        new_id,
        [Track(title="T", source_service="apple", source_id="42")],
    )
    service.like_tracks(
        [Track(title="T", source_service="apple", source_id="42")]
    )
    assert new_id == "p.flow"
    assert events == [
        "POST /v1/me/library/playlists",
        "POST /v1/me/library/playlists/p.flow/tracks",
        "POST /v1/me/favorites",
    ]
    # один трек — пейсинг-пауз не было
    assert sleep.calls == []
