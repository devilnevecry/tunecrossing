"""Тесты адаптера Яндекс Музыки: сеть только MockTransport, аккаунтов нет."""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest

from tunecrossing.core.errors import (
    AuthExpiredError,
    GeoBlockedError,
    RateLimitedError,
    ValidationError,
)
from tunecrossing.core.models import PlaylistRef, Track
from tunecrossing.services.yandex import (
    InMemoryTokenStore,
    LinkRef,
    YandexAuthStrategy,
    YandexMusicService,
    YandexRestClient,
    parse_implicit_redirect,
    parse_track_json,
    parse_yandex_link,
)

TRACK_111_FULL = {
    "id": 111,
    "title": "Найденный трек",
    "artists": [{"name": "Артист Один"}],
    "albums": [{"id": 222, "title": "Альбом Один"}],
    "durationMs": 180000,
}
SHORT_333 = {
    "id": 333,
    "albumId": 444,
    "timestamp": "2026-01-01T00:00:00+03:00",
    "track": {
        "id": 333,
        "title": "Второй трек",
        "artists": [{"name": "Артист Два"}],
        "albums": [{"id": 444, "title": "Альбом Два"}],
        "durationMs": 200000,
    },
}
TRACK_BY_ID = {"111": TRACK_111_FULL}


def make_handler(captured: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        path = request.url.path
        method = request.method
        if path == "/account/status":
            return httpx.Response(200, json={"result": {"account": {
                "uid": 777, "login": "test@example.com",
                "displayName": "Тестовый Слушатель",
            }}})
        if path.startswith("/playlist/"):
            return httpx.Response(200, json={"result": {
                "kind": 3003, "title": "Публичный", "trackCount": 1, "revision": 2,
                "tracks": [SHORT_333],
            }})
        if path == "/users/777/playlists/list":
            return httpx.Response(200, json={"result": [
                {"kind": 1001, "title": "Вечер", "trackCount": 2, "revision": 3},
                {"kind": 1002, "title": "Утро", "trackCount": 1, "revision": 1},
            ]})
        if path == "/users/777/playlists/create":
            form = parse_qs(request.content.decode("utf-8"))
            title = (form.get("title") or [""])[0]
            return httpx.Response(200, json={"result": {
                "kind": 2002, "title": title, "trackCount": 0, "revision": 1,
            }})
        if path.endswith("/change"):
            return httpx.Response(200, json={"result": {
                "kind": 2002, "title": "Новый", "trackCount": 3, "revision": 6,
                "tracks": [],
            }})
        if path == "/users/777/playlists/1001":
            return httpx.Response(200, json={"result": {
                "kind": 1001, "title": "Вечер", "trackCount": 2, "revision": 5,
                "owner": {"uid": 777, "login": "test@example.com"},
                "tracks": [SHORT_333],
            }})
        if path == "/users/777/playlists/2002":
            return httpx.Response(200, json={"result": {
                "kind": 2002, "title": "Новый", "trackCount": 2, "revision": 5,
                "tracks": [],
            }})
        if path == "/users/777/likes/tracks" and method == "GET":
            return httpx.Response(200, json={"result": {
                "uid": 777, "revision": 7,
                "tracks": [
                    {"id": 111, "albumId": 222,
                     "timestamp": "2026-01-02T00:00:00+03:00"},
                    SHORT_333,
                ],
            }})
        if path == "/users/777/likes/tracks/add-multiple":
            return httpx.Response(200, json={"result": {"revision": 8}})
        if path == "/tracks":
            form = parse_qs(request.content.decode("utf-8"))
            raw_ids = (form.get("track-ids") or [""])[0]
            tracks = [TRACK_BY_ID[i] for i in raw_ids.split(",") if i in TRACK_BY_ID]
            return httpx.Response(200, json={"result": tracks})
        if path == "/search":
            return httpx.Response(200, json={"result": {
                "tracks": {"results": [TRACK_111_FULL]},
            }})
        return httpx.Response(404, json={"error": "unexpected path"})

    return handler


def make_service(captured: list[httpx.Request]) -> YandexMusicService:
    client = YandexRestClient(
        token="test-token", transport=httpx.MockTransport(make_handler(captured))
    )
    auth = YandexAuthStrategy(
        store=InMemoryTokenStore(), verifier=lambda token: "Тестовый Слушатель"
    )
    return YandexMusicService(client=client, auth=auth)


def form_of(request: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(request.content.decode("utf-8"))


def yandex_track_111() -> Track:
    return Track(
        title="Найденный трек", artists=("Артист Один",), album="Альбом Один",
        duration_ms=180000, source_service="yandex", source_id="111:222",
        extra={"track_id": 111, "album_id": 222},
    )


# --- чистые парсеры -------------------------------------------------------------


def test_parse_track_json_full_short_and_defensive() -> None:
    track = parse_track_json(TRACK_111_FULL)
    assert track.title == "Найденный трек"
    assert track.artists == ("Артист Один",)
    assert track.album == "Альбом Один"
    assert track.duration_ms == 180000
    assert track.source_service == "yandex"
    assert track.source_id == "111:222"
    assert track.extra == {"track_id": 111, "album_id": 222}

    wrapped = parse_track_json(SHORT_333)
    assert wrapped.title == "Второй трек"
    assert wrapped.source_id == "333:444"

    empty = parse_track_json({})
    assert empty.title == ""
    assert empty.source_id is None
    assert empty.artists == ()

    id_only = parse_track_json({"id": 5})
    assert id_only.source_id == "5"
    assert id_only.extra == {"track_id": 5}

    outer_album = parse_track_json({
        "id": 9, "albumId": 10,
        "track": {"id": 9, "title": "T", "artists": [{"name": "A"}]},
    })
    assert outer_album.source_id == "9:10"
    assert outer_album.extra["album_id"] == 10


def test_parse_implicit_redirect() -> None:
    valid = "https://music.yandex.ru/#access_token=tok123&expires_in=31536000&token_type=OAuth"
    assert parse_implicit_redirect(valid) == ("tok123", 31536000)
    assert parse_implicit_redirect(
        "https://music.yandex.ru/#access_token=tok123"
    ) == ("tok123", None)
    assert parse_implicit_redirect(
        "https://music.yandex.ru/#access_token=tok&expires_in=oops"
    ) == ("tok", None)
    assert parse_implicit_redirect("https://music.yandex.ru/") is None
    assert parse_implicit_redirect("https://music.yandex.ru/#access_token=") is None
    assert parse_implicit_redirect("") is None
    assert parse_implicit_redirect("https://oauth.yandex.ru/authorize?x=1") is None


def test_parse_yandex_link_forms_and_garbage() -> None:
    by_user = parse_yandex_link("https://music.yandex.ru/users/777/playlists/1001")
    assert by_user == LinkRef(user="777", kind="1001")
    assert by_user is not None and by_user.user_is_numeric_uid

    by_username = parse_yandex_link(
        "https://music.yandex.ru/users/some.user/playlists/1001"
    )
    assert by_username == LinkRef(user="some.user", kind="1001")
    assert by_username is not None and not by_username.user_is_numeric_uid

    by_uuid = parse_yandex_link("https://music.yandex.ru/playlists/aaaa-bbbb-cccc")
    assert by_uuid == LinkRef(uuid="aaaa-bbbb-cccc")
    assert by_uuid is not None and by_uuid.form == "uuid"

    next_host = parse_yandex_link("https://next.music.yandex.ru/playlists/zzzz-1111")
    assert next_host == LinkRef(uuid="zzzz-1111")

    assert parse_yandex_link("https://example.com/playlists/aaaa") is None
    assert parse_yandex_link("https://music.yandex.ru/feed") is None
    assert parse_yandex_link("https://open.spotify.com/playlist/xyz") is None
    assert parse_yandex_link("") is None


# --- чтение ---------------------------------------------------------------------


def test_capabilities() -> None:
    service = make_service([])
    caps = service.capabilities
    assert caps.read_library is True
    assert caps.read_public_link is True
    assert caps.search is True
    assert caps.write_playlists is True
    assert caps.write_likes is True
    assert caps.write_needs_subscription is False


def test_liked_tracks_enriched_via_tracks_endpoint() -> None:
    captured: list[httpx.Request] = []
    service = make_service(captured)
    liked = service.read_liked_tracks()
    assert [t.title for t in liked] == ["Найденный трек", "Второй трек"]
    assert liked[0].artists == ("Артист Один",)
    assert liked[0].source_id == "111:222"
    assert liked[1].source_id == "333:444"
    tracks_calls = [r for r in captured if r.url.path == "/tracks"]
    assert len(tracks_calls) == 1
    assert form_of(tracks_calls[0])["track-ids"] == ["111"]


def test_list_playlists_and_read_playlist() -> None:
    captured: list[httpx.Request] = []
    service = make_service(captured)
    refs = service.list_playlists()
    assert [(r.id, r.name, r.track_count) for r in refs] == [
        ("1001", "Вечер", 2), ("1002", "Утро", 1),
    ]
    playlist = service.read_playlist(PlaylistRef(id="1001", name="Вечер"))
    assert playlist.name == "Вечер"
    assert playlist.owner == "test@example.com"
    assert [t.title for t in playlist.tracks] == ["Второй трек"]


def test_search_catalog_builds_artist_title_query() -> None:
    captured: list[httpx.Request] = []
    service = make_service(captured)
    found = service.search_catalog(
        Track(title="Найденный трек", artists=("Артист Один",))
    )
    assert len(found) == 1
    assert found[0].source_id == "111:222"
    assert found[0].extra == {"track_id": 111, "album_id": 222}
    search_requests = [r for r in captured if r.url.path == "/search"]
    assert len(search_requests) == 1
    params = search_requests[0].url.params
    assert params.get("text") == "Артист Один Найденный трек"
    assert params.get("type") == "track"


# --- запись ---------------------------------------------------------------------


def test_create_and_insert_payloads() -> None:
    import json

    captured: list[httpx.Request] = []
    service = make_service(captured)
    playlist_id = service.create_playlist("Новый")
    assert playlist_id == "2002"
    create_requests = [r for r in captured if r.url.path.endswith("/playlists/create")]
    assert len(create_requests) == 1
    create_form = form_of(create_requests[0])
    assert create_form["title"] == ["Новый"]
    assert create_form["visibility"] == ["public"]

    service.add_tracks("2002", [yandex_track_111()])
    change_requests = [r for r in captured if r.url.path.endswith("/change")]
    assert len(change_requests) == 1
    change_form = form_of(change_requests[0])
    assert change_form["kind"] == ["2002"]
    assert change_form["revision"] == ["5"]
    diff = json.loads(change_form["diff"][0])
    assert diff == [
        {"op": "insert", "at": 2, "tracks": [{"id": 111, "albumId": 222}]}
    ]


def test_add_tracks_partial_error_without_album() -> None:
    captured: list[httpx.Request] = []
    service = make_service(captured)
    no_album = Track(
        title="Без альбома", source_service="yandex", source_id="999",
        extra={"track_id": 999},
    )
    with pytest.raises(ValidationError, match="без альбома"):
        service.add_tracks("2002", [yandex_track_111(), no_album])
    change_requests = [r for r in captured if r.url.path.endswith("/change")]
    assert len(change_requests) == 1


def test_like_tracks_payload_from_extra_and_source_id() -> None:
    captured: list[httpx.Request] = []
    service = make_service(captured)
    from_extra = Track(
        title="A", source_service="yandex", source_id="111:222",
        extra={"track_id": 111, "album_id": 222},
    )
    from_source_id = Track(
        title="B", source_service="yandex", source_id="555:666", extra={},
    )
    service.like_tracks([from_extra, from_source_id])
    like_requests = [
        r for r in captured if r.url.path.endswith("/likes/tracks/add-multiple")
    ]
    assert len(like_requests) == 1
    assert form_of(like_requests[0])["track-ids"] == ["111,555"]


# --- ошибки ---------------------------------------------------------------------


def test_401_maps_to_auth_expired_ru() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    client = YandexRestClient(token="bad-token", transport=httpx.MockTransport(handler))
    with pytest.raises(AuthExpiredError) as excinfo:
        client.get_account_status()
    assert excinfo.value.code == "auth_expired"
    assert "Снова нужен вход" in excinfo.value.message_ru
    assert excinfo.value.message_en


def test_451_maps_to_geo_blocked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(451, json={"error": "geo"})

    client = YandexRestClient(token="test-token", transport=httpx.MockTransport(handler))
    with pytest.raises(GeoBlockedError) as excinfo:
        client.get_account_status()
    assert excinfo.value.code == "geo_blocked"
    assert "регионе" in excinfo.value.message_ru


def test_429_maps_to_rate_limited_with_retry_after() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "7"}, json={})

    client = YandexRestClient(token="test-token", transport=httpx.MockTransport(handler))
    with pytest.raises(RateLimitedError) as excinfo:
        client.get_account_status()
    assert excinfo.value.retry_after == 7.0


# --- публичное чтение без токена --------------------------------------------------


def test_tokenless_public_playlist_sends_no_authorization() -> None:
    captured: list[httpx.Request] = []
    service = make_service(captured)
    playlist = service.read_public_link(
        "https://music.yandex.ru/playlists/aaaa-bbbb-cccc"
    )
    assert playlist.name == "Публичный"
    public_requests = [r for r in captured if r.url.path.startswith("/playlist/")]
    assert len(public_requests) == 1
    assert "authorization" not in public_requests[0].headers

    by_kind = service.read_public_link(
        "https://music.yandex.ru/users/777/playlists/1001"
    )
    assert by_kind.name == "Вечер"
    kind_requests = [
        r for r in captured if r.url.path == "/users/777/playlists/1001"
    ]
    assert kind_requests
    assert "authorization" not in kind_requests[-1].headers


def test_read_public_username_link_is_human_error() -> None:
    service = make_service([])
    with pytest.raises(ValidationError, match="именем пользователя"):
        service.read_public_link(
            "https://music.yandex.ru/users/some.user/playlists/1001"
        )


# --- вход без Playwright (fake provider) ------------------------------------------


def test_auth_login_restore_logout_in_memory() -> None:
    store = InMemoryTokenStore()
    auth = YandexAuthStrategy(
        store=store,
        token_provider=lambda: ("tok-abc", 3600),
        verifier=lambda token: f"user:{token}",
    )
    assert auth.login() == "user:tok-abc"
    assert auth.is_signed_in is True
    assert auth.display_name == "user:tok-abc"
    stored = store.load()
    assert stored is not None
    assert stored.token == "tok-abc"
    assert stored.expires_at is not None and stored.expires_at > 0

    restored = YandexAuthStrategy(
        store=store, verifier=lambda token: "Восстановленный"
    )
    assert restored.restore() is True
    assert restored.display_name == "Восстановленный"
    assert restored.current_token() == "tok-abc"

    restored.logout()
    assert restored.is_signed_in is False
    assert restored.display_name is None
    assert store.load() is None


def test_auth_restore_without_token_and_expired() -> None:
    empty = YandexAuthStrategy(store=InMemoryTokenStore(), verifier=lambda t: "x")
    assert empty.restore() is False

    store = InMemoryTokenStore()
    store.save("old-token", expires_at=1.0)
    expired = YandexAuthStrategy(store=store, verifier=lambda t: "x")
    assert expired.restore() is False
    assert store.load() is None

    cancelled = YandexAuthStrategy(
        store=InMemoryTokenStore(),
        token_provider=lambda: None,
        verifier=lambda t: "x",
    )
    assert cancelled.login() is None
    assert cancelled.is_signed_in is False
