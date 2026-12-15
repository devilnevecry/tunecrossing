"""Тесты Spotify-адаптера: только FakeTransport/FakePage, ноль сети/браузера.

Покрытие: harvest_hashes, parse_spotify_link, parse_spotify_embed,
защитный парсинг Pathfinder-треков, transport re-harvest при 412,
spclient rootlist-порядок, чтение/поиск/публичная ссылка, идемпотентное
добавление после 500-after-write, батчи 100/40, маппинг ошибок, auth-зонд.
"""

from __future__ import annotations

import json

import pytest

from tunecrossing.core.errors import (
    AuthExpiredError,
    RateLimitedError,
    TunecrossingError,
    UnsupportedAction,
    ValidationError,
)
from tunecrossing.core.models import PlaylistRef, Track
from tunecrossing.services.spotify import (
    InMemoryHashProvider,
    PlaywrightBrowserAuthStrategy,
    PlaywrightSpotifyTransport,
    SpotifyAnonPublicStrategy,
    SpotifyHttpError,
    SpotifyMusicService,
    SpotifyPersistedQueryError,
    SpotifyServiceBrokenError,
    SpotifyTransport,
    extract_track_nodes,
    harvest_hashes,
    looks_logged_in,
    parse_created_playlist_id,
    parse_playlist_refs,
    parse_rootlist_revision,
    parse_spotify_embed,
    parse_spotify_link,
    parse_track_node,
)

PLAYLIST_ID = "37i9dQZF1DXcBWIGoYBM5M"  # фиктивный, 22 символа base62
TRACK_ID_1 = "4uLU6hMCjMI75M1A2tKUQC"
TRACK_ID_2 = "1301WleyT98MSDiXnVM3yB"
HASH_OLD = "a" * 64
HASH_NEW = "b" * 64
HASH_OTHER = "c" * 64


def _track_node(track_id=TRACK_ID_1, name="Song One", artist="Artist One", album="Album One",
                duration=201000, isrc="USRC12600001"):
    return {
        "uri": f"spotify:track:{track_id}",
        "id": track_id,
        "name": name,
        "artists": [{"name": artist}],
        "album": {"name": album},
        "duration": {"totalMilliseconds": duration},
        "external_ids": {"isrc": isrc},
    }


def _embed_html(tracks, name="Evening Mix", playlist_id=PLAYLIST_ID):
    entity = {
        "name": name,
        "id": playlist_id,
        "uri": f"spotify:playlist:{playlist_id}",
        "subtitle": "Tester",
        "trackList": tracks,
    }
    data = {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
    return (
        '<html><head><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(data)
        + "</script></head><body></body></html>"
    )


class FakePage:
    """Фейк страницы Playwright: очередь ответов fetch + тексты бандлов."""

    def __init__(self, responses=None, js_texts=None, probe_text="Your Library Liked Songs"):
        self.responses = list(responses or [])
        self.js_texts = list(js_texts or [])
        self.probe_text = probe_text
        self.evaluate_calls = []
        self.goto_calls = []

    def evaluate(self, script, arg=None):
        self.evaluate_calls.append((script, arg))
        if isinstance(script, str) and "getEntriesByType" in script:
            return list(self.js_texts)
        if isinstance(arg, dict) and "payload" in arg:
            if not self.responses:
                raise AssertionError("FakePage: нет заготовленного ответа fetch")
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response
        if isinstance(script, str) and "user-widget" in script:
            return {"userWidget": True, "text": self.probe_text}
        return self.probe_text

    def goto(self, url, **kwargs):
        self.goto_calls.append(url)


def _fetch_response(payload, status=200, retry_after=None):
    return {"status": status, "retryAfter": retry_after, "text": json.dumps(payload)}


class FakeTransport(SpotifyTransport):
    """Фейк транспорта: graphql по хендлеру/очереди, запись вызовов по порядку."""

    def __init__(self, graphql_handler=None, embed_html="", user_id="user-1"):
        self.user_id = user_id
        self.calls: list[tuple] = []
        self.graphql_calls: list[tuple[str, dict]] = []
        self.spclient_calls: list[tuple[str, str, object]] = []
        self.fetch_calls: list[str] = []
        self.graphql_handler = graphql_handler
        self.embed_html = embed_html
        self.created_id = PLAYLIST_ID
        self.logged_in = True
        self.profile_name = "Tester"

    def graphql(self, operation_name, variables):
        self.calls.append(("graphql", operation_name, dict(variables)))
        self.graphql_calls.append((operation_name, dict(variables)))
        if self.graphql_handler is None:
            return {"data": {}}
        result = self.graphql_handler(operation_name, variables)
        if isinstance(result, Exception):
            raise result
        return result

    def spclient(self, method, path, payload=None):
        self.calls.append(("spclient", method, path, payload))
        self.spclient_calls.append((method, path, payload))
        return {"ok": True}

    def fetch_via_page(self, url):
        self.calls.append(("fetch_via_page", url))
        self.fetch_calls.append(url)
        return self.embed_html

    def create_playlist_spclient(self, name):
        self.calls.append(("create_playlist_spclient", name))
        return self.created_id

    def rootlist_add(self, playlist_uri):
        self.calls.append(("rootlist_add", playlist_uri))
        return {"ok": True}

    def rootlist_revision(self):
        self.calls.append(("rootlist_revision",))
        return 7

    def ensure_started(self):
        self.calls.append(("ensure_started",))
        self.logged_in = True

    def probe_logged_in(self):
        return self.logged_in

    def close(self):
        self.calls.append(("close",))
        self.logged_in = False


def _service(transport, **kwargs):
    provider = kwargs.pop("hash_provider", None) or InMemoryHashProvider({
        "fetchLibraryTracks": HASH_OLD,
        "libraryV3": HASH_OLD,
        "fetchPlaylist": HASH_OLD,
        "searchDesktop": HASH_OLD,
        "addToPlaylist": HASH_OLD,
        "addToLibrary": HASH_OLD,
    })
    return SpotifyMusicService(transport, hash_provider=provider, **kwargs)


# --- harvest_hashes ---------------------------------------------------------------------


def test_harvest_hashes_triple_and_object_forms():
    bundle = (
        f'const a=["fetchPlaylist","query","{HASH_OLD}"];'
        f'const b={{"addToPlaylist":{{"type":"mutation","sha256Hash":"{HASH_OTHER}"}}}};'
        f'const c={{"name":"fetchLibraryTracks","hash":"{HASH_NEW}"}};'
        f'const d=["ignored","query","{HASH_OLD}" ];'
        'const e="not-a-hash";'
    )
    harvested = harvest_hashes([bundle])
    assert harvested["fetchPlaylist"] == HASH_OLD
    assert harvested["addToPlaylist"] == HASH_OTHER
    assert harvested["fetchLibraryTracks"] == HASH_NEW
    assert harvested["ignored"] == HASH_OLD
    assert len(harvested) == 4


def test_harvest_hashes_escaped_quotes_and_bytes():
    bundle = f'x=\\"searchDesktop\\",\\"query\\",\\"{HASH_NEW}\\"'.encode()
    assert harvest_hashes([bundle])["searchDesktop"] == HASH_NEW


def test_harvest_hashes_ignores_non_64hex():
    text = '["fetchPlaylist","query","' + ("z" * 64) + '"] ["searchDesktop","query","abc"]'
    assert harvest_hashes([text]) == {}


# --- parse_spotify_link -------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        f"https://open.spotify.com/playlist/{PLAYLIST_ID}",
        f"https://open.spotify.com/playlist/{PLAYLIST_ID}?si=abc123",
        f"https://open.spotify.com/playlist/{PLAYLIST_ID}/",
        f"https://open.spotify.com/intl-en/playlist/{PLAYLIST_ID}",
        f"https://open.spotify.com/user/someone/playlist/{PLAYLIST_ID}",
        f"spotify:playlist:{PLAYLIST_ID}",
        f"https://embed.spotify.com/?uri=spotify:playlist:{PLAYLIST_ID}",
        f"https://embed.spotify.com/playlist/{PLAYLIST_ID}",
    ],
)
def test_parse_spotify_link_forms(url):
    assert parse_spotify_link(url) == PLAYLIST_ID


@pytest.mark.parametrize(
    "url",
    [
        f"https://open.spotify.com/track/{TRACK_ID_1}",
        f"spotify:track:{TRACK_ID_1}",
        "https://example.com/playlist/abc",
        "",
        "not a link",
    ],
)
def test_parse_spotify_link_rejects(url):
    with pytest.raises(ValidationError):
        parse_spotify_link(url)


# --- parse_spotify_embed ---------------------------------------------------------------------


def test_parse_spotify_embed_basic():
    html = _embed_html([
        {"name": "Song One", "subtitle": "Artist One, Artist Two"},
        {"name": "Song Two", "subtitle": "Singer"},
    ])
    playlist = parse_spotify_embed(html, playlist_id=PLAYLIST_ID)
    assert playlist.name == "Evening Mix"
    assert playlist.id == PLAYLIST_ID
    assert playlist.source == "spotify"
    assert [t.title for t in playlist.tracks] == ["Song One", "Song Two"]
    assert playlist.tracks[0].artists == ("Artist One", "Artist Two")
    assert playlist.extra["truncated_possible"] is False  # type: ignore[attr-defined]
    assert playlist.tracks[0].extra["embed_limited"] is True


def test_parse_spotify_embed_truncated_flag_at_100():
    tracks = [{"name": f"Track {i}", "subtitle": "Artist"} for i in range(100)]
    playlist = parse_spotify_embed(_embed_html(tracks))
    assert len(playlist.tracks) == 100
    assert playlist.extra["truncated_possible"] is True  # type: ignore[attr-defined]


def test_parse_spotify_embed_missing_next_data():
    with pytest.raises(ValidationError):
        parse_spotify_embed("<html><body>nothing</body></html>")


# --- защитный парсинг треков/плейлистов -------------------------------------------------------


def test_parse_track_node_pathfinder_shape():
    track = parse_track_node(_track_node())
    assert track is not None
    assert track.title == "Song One"
    assert track.artists == ("Artist One",)
    assert track.album == "Album One"
    assert track.duration_ms == 201000
    assert track.isrc == "USRC12600001"
    assert track.source_id == TRACK_ID_1
    assert track.extra["uri"] == f"spotify:track:{TRACK_ID_1}"
    assert track.source_service == "spotify"


def test_parse_track_node_duration_ms_and_wrapper():
    node = {"track": {"title": "Alt", "duration_ms": 12345, "artists": ["Solo"],
                      "id": TRACK_ID_2}}
    track = parse_track_node(node)
    assert track is not None
    assert track.title == "Alt"
    assert track.artists == ("Solo",)
    assert track.duration_ms == 12345
    assert parse_track_node({"nope": 1}) is None
    assert parse_track_node({"name": "Album Only"}) is None


def test_extract_track_nodes_nested_wrappers():
    payload = {"data": {"me": {"library": {"items": [
        {"track": _track_node()},
        {"track": _track_node(track_id=TRACK_ID_2, name="Second")},
    ]}}}}
    tracks = extract_track_nodes(payload)
    assert [t.title for t in tracks] == ["Song One", "Second"]


def test_parse_playlist_refs_defensive():
    payload = {"items": [
        {"uri": f"spotify:playlist:{PLAYLIST_ID}", "name": "Mine",
         "totalCount": 12},
        {"uri": f"spotify:track:{TRACK_ID_1}", "name": "Not playlist"},
    ]}
    refs = parse_playlist_refs(payload)
    assert refs == [PlaylistRef(id=PLAYLIST_ID, name="Mine", track_count=12)]


# --- Playwright-транспорт: re-harvest на фейковой странице ---------------------------------------


def test_transport_reharvest_once_on_persisted_412(tmp_path):
    provider = InMemoryHashProvider(
        {"fetchPlaylist": HASH_OLD},
        reharvest_fn=lambda: {"fetchPlaylist": HASH_NEW},
    )
    page = FakePage(responses=[
        _fetch_response({"errors": [{"message": "PersistedQueryNotFound"}]}, status=412),
        _fetch_response({"data": {"ok": True}}),
    ])
    transport = PlaywrightSpotifyTransport(profile_dir=tmp_path / "profile",
                                           hash_provider=provider, page=page)
    result = transport.graphql("fetchPlaylist", {"playlistId": PLAYLIST_ID})
    assert result == {"data": {"ok": True}}
    fetch_payloads = [arg["payload"] for _script, arg in page.evaluate_calls
                      if isinstance(arg, dict) and "payload" in arg]
    assert fetch_payloads[0]["extensions"]["persistedQuery"]["sha256Hash"] == HASH_OLD
    assert fetch_payloads[1]["extensions"]["persistedQuery"]["sha256Hash"] == HASH_NEW
    assert provider.hash_for("fetchPlaylist") == HASH_NEW


def test_transport_persisted_twice_raises(tmp_path):
    provider = InMemoryHashProvider(
        {"fetchPlaylist": HASH_OLD},
        reharvest_fn=lambda: {"fetchPlaylist": HASH_NEW},
    )
    page = FakePage(responses=[
        _fetch_response({"errors": [{"message": "PersistedQueryNotFound"}]}, status=412),
        _fetch_response({"errors": [{"message": "PersistedQueryNotFound"}]}, status=412),
    ])
    transport = PlaywrightSpotifyTransport(profile_dir=tmp_path / "profile",
                                           hash_provider=provider, page=page)
    with pytest.raises(SpotifyPersistedQueryError):
        transport.graphql("fetchPlaylist", {"playlistId": PLAYLIST_ID})


def test_transport_uses_harvested_js_before_provider(tmp_path):
    bundle = f'const x=["fetchPlaylist","query","{HASH_OTHER}"];'
    provider = InMemoryHashProvider({}, reharvest_fn=lambda: {"fetchPlaylist": HASH_NEW})
    page = FakePage(
        responses=[_fetch_response({"data": {"ok": 1}})],
        js_texts=[bundle],
    )
    transport = PlaywrightSpotifyTransport(profile_dir=tmp_path / "profile",
                                           hash_provider=provider, page=page)
    transport.graphql("fetchPlaylist", {"playlistId": PLAYLIST_ID})
    # Хэш не найден провайдером -> поднят из бандла страницы, а не reharvest_fn.
    payloads = [arg["payload"] for _s, arg in page.evaluate_calls
                if isinstance(arg, dict) and "payload" in arg]
    assert payloads[0]["extensions"]["persistedQuery"]["sha256Hash"] == HASH_OTHER


# --- базовые spclient-хелперы поверх примитива ----------------------------------------------------


class MinimalSpclientTransport(SpotifyTransport):
    def __init__(self):
        self.user_id = "user-42"
        self.calls = []

    def graphql(self, operation_name, variables):  # pragma: no cover - не нужен тут
        raise AssertionError("graphql не должен вызываться")

    def fetch_via_page(self, url):  # pragma: no cover - не нужен тут
        raise AssertionError("fetch не должен вызываться")

    def spclient(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if path.endswith("/rootlist") and method == "GET":
            return {"rootlist": {"baseRevision": 99}}
        if path == "/playlist/v2/playlist":
            return {"uri": f"spotify:playlist:{PLAYLIST_ID}"}
        if path.endswith("/rootlist/changes"):
            return {"ok": True}
        raise AssertionError(f"unexpected spclient {method} {path}")


def test_base_transport_rootlist_order_and_revision():
    transport = MinimalSpclientTransport()
    assert transport.rootlist_revision() == 99
    created = transport.create_playlist_spclient("New Mix")
    assert created == PLAYLIST_ID
    transport.rootlist_add(f"spotify:playlist:{PLAYLIST_ID}")
    sequence = [(m, p) for m, p, _payload in transport.calls]
    assert sequence == [
        ("GET", "/user/user-42/rootlist"),
        ("POST", "/playlist/v2/playlist"),
        ("GET", "/user/user-42/rootlist"),
        ("POST", "/user/user-42/rootlist/changes"),
    ]
    add_payload = transport.calls[-1][2]
    assert add_payload["baseRevision"] == 99
    assert add_payload["changes"][0]["uris"] == [f"spotify:playlist:{PLAYLIST_ID}"]


def test_parse_spclient_payload_helpers():
    assert parse_rootlist_revision({"revision": "r-7"}) == "r-7"
    assert parse_created_playlist_id({"playlist": {"id": PLAYLIST_ID}}) == PLAYLIST_ID
    with pytest.raises(TunecrossingError):
        parse_rootlist_revision({"nothing": True})


# --- сервис: чтение ---


def test_capabilities_flags():
    service = _service(FakeTransport())
    caps = service.capabilities
    assert caps.read_library is True
    assert caps.read_public_link is True
    assert caps.search is True
    assert caps.write_playlists is True
    assert caps.write_likes is True
    assert caps.write_needs_subscription is False


def test_read_liked_paginates_50():
    def handler(op, variables):
        assert op == "fetchLibraryTracks"
        assert variables["filter"] == "LIKED_TRACKS"
        offset = variables["offset"]
        count = 50 if offset == 0 else 2
        items = [{"track": _track_node(track_id=f"{i:022d}", name=f"T{i}")}
                 for i in range(offset, offset + count)]
        return {"data": {"items": items}}

    transport = FakeTransport(graphql_handler=handler)
    liked = _service(transport).read_liked_tracks()
    assert len(liked) == 52
    offsets = [v["offset"] for _op, v in transport.graphql_calls]
    assert offsets == [0, 50]


def test_list_playlists_parses_refs():
    def handler(op, variables):
        assert op == "libraryV3"
        return {"items": [{"uri": f"spotify:playlist:{PLAYLIST_ID}", "name": "Mine",
                           "trackCount": 3}]}

    transport = FakeTransport(graphql_handler=handler)
    refs = _service(transport).list_playlists()
    assert refs[0].id == PLAYLIST_ID
    assert refs[0].name == "Mine"
    assert refs[0].track_count == 3


def test_read_playlist_by_url_uses_extracted_id():
    seen = {}

    def handler(op, variables):
        seen["op"] = op
        seen["vars"] = variables
        return {"data": {"name": "Road", "items": [{"track": _track_node()}]}}

    transport = FakeTransport(graphql_handler=handler)
    playlist = _service(transport).read_playlist(
        f"https://open.spotify.com/playlist/{PLAYLIST_ID}?si=x"
    )
    assert seen["op"] == "fetchPlaylist"
    assert seen["vars"]["playlistId"] == PLAYLIST_ID
    assert playlist.name == "Road"
    assert playlist.tracks[0].title == "Song One"


def test_search_catalog_returns_spotify_tracks():
    def handler(op, variables):
        assert op in ("searchDesktop", "searchTracks")
        assert "Song One" in variables["searchTerm"]
        return {"data": {"tracks": {"items": [{"track": _track_node()}]}}}

    transport = FakeTransport(graphql_handler=handler)
    found = _service(transport).search_catalog(
        Track(title="Song One", artists=("Artist One",), source_service="file")
    )
    assert found[0].source_id == TRACK_ID_1
    assert found[0].extra["uri"] == f"spotify:track:{TRACK_ID_1}"


def test_read_public_link_uses_embed_and_flags_limit():
    html = _embed_html([{"name": f"T{i}", "subtitle": "Artist"} for i in range(100)])
    transport = FakeTransport(embed_html=html)
    playlist = _service(transport).read_public_link(
        f"https://open.spotify.com/playlist/{PLAYLIST_ID}"
    )
    assert transport.fetch_calls == [f"https://open.spotify.com/embed/playlist/{PLAYLIST_ID}"]
    assert len(playlist.tracks) == 100
    assert playlist.id == PLAYLIST_ID
    assert playlist.extra["truncated_possible"] is True  # type: ignore[attr-defined]


def test_anon_stub_raises_and_service_still_embeds():
    stub = SpotifyAnonPublicStrategy()
    assert stub.enabled is False
    with pytest.raises(UnsupportedAction):
        stub.read_public_link(f"https://open.spotify.com/playlist/{PLAYLIST_ID}")
    html = _embed_html([{"name": "One", "subtitle": "Artist"}])
    transport = FakeTransport(embed_html=html)
    playlist = _service(transport, anon_strategy=stub).read_public_link(
        f"spotify:playlist:{PLAYLIST_ID}"
    )
    assert playlist.tracks[0].title == "One"


# --- сервис: запись ---


def test_create_playlist_order_create_then_rootlist():
    transport = FakeTransport()
    service = _service(transport)
    playlist_id = service.create_playlist("My Mix")
    assert playlist_id == PLAYLIST_ID
    high_level = [c[0] for c in transport.calls
                  if c[0] in ("create_playlist_spclient", "rootlist_add")]
    assert high_level == ["create_playlist_spclient", "rootlist_add"]
    assert ("rootlist_add", f"spotify:playlist:{PLAYLIST_ID}") in transport.calls


def test_add_tracks_batches_of_100():
    add_sizes = []

    def handler(op, variables):
        if op == "fetchPlaylist":
            return {"data": {"items": []}}
        if op == "addToPlaylist":
            add_sizes.append(len(variables["playlistItemUris"]))
            return {"data": {"ok": True}}
        raise AssertionError(op)

    transport = FakeTransport(graphql_handler=handler)
    tracks = [Track(title=f"T{i}", source_service="spotify", source_id=f"{i:022d}")
              for i in range(150)]
    _service(transport).add_tracks(PLAYLIST_ID, tracks)
    assert add_sizes == [100, 50]


def test_add_tracks_idempotent_after_500_after_write():
    stored: list[str] = []
    add_calls: list[list[str]] = []
    state = {"failed_once": False}

    def handler(op, variables):
        if op == "fetchPlaylist":
            items = [{"track": {"uri": uri, "name": "Stored",
                                "artists": [{"name": "A"}]}} for uri in stored]
            return {"data": {"items": items}}
        if op == "addToPlaylist":
            uris = list(variables["playlistItemUris"])
            add_calls.append(uris)
            if not state["failed_once"]:
                state["failed_once"] = True
                stored.extend(uris)  # запись успела, ответ упал
                raise SpotifyHttpError(500)
            stored.extend(uris)
            return {"data": {"ok": True}}
        raise AssertionError(op)

    transport = FakeTransport(graphql_handler=handler)
    track = Track(title="Song One", source_service="spotify", source_id=TRACK_ID_1)
    _service(transport).add_tracks(PLAYLIST_ID, [track])
    assert add_calls == [[f"spotify:track:{TRACK_ID_1}"]]  # ровно один раз
    fetch_count = sum(1 for op, _v in transport.graphql_calls if op == "fetchPlaylist")
    assert fetch_count >= 2  # начальное чтение + перечитывание после ошибки


def test_add_tracks_retries_only_missing_after_partial_write():
    stored: list[str] = []
    add_calls: list[list[str]] = []
    state = {"failed_once": False}
    uri_a = f"spotify:track:{TRACK_ID_1}"
    uri_b = f"spotify:track:{TRACK_ID_2}"

    def handler(op, variables):
        if op == "fetchPlaylist":
            items = [{"track": {"uri": uri, "name": "Stored"}} for uri in stored]
            return {"data": {"items": items}}
        if op == "addToPlaylist":
            uris = list(variables["playlistItemUris"])
            add_calls.append(uris)
            if not state["failed_once"]:
                state["failed_once"] = True
                stored.append(uris[0])  # записалась только первая
                raise SpotifyHttpError(500)
            stored.extend(uris)
            return {"data": {"ok": True}}
        raise AssertionError(op)

    transport = FakeTransport(graphql_handler=handler)
    tracks = [
        Track(title="A", source_service="spotify", source_id=TRACK_ID_1),
        Track(title="B", source_service="spotify", source_id=TRACK_ID_2),
    ]
    _service(transport).add_tracks(PLAYLIST_ID, tracks)
    assert add_calls[0] == [uri_a, uri_b]
    assert add_calls[1] == [uri_b]
    assert stored == [uri_a, uri_b]


def test_like_tracks_batches_of_40():
    sizes = []

    def handler(op, variables):
        if op == "addToLibrary":
            sizes.append(len(variables["trackUris"]))
            return {"data": {"ok": True}}
        raise AssertionError(op)

    transport = FakeTransport(graphql_handler=handler)
    tracks = [Track(title=f"T{i}", source_service="spotify", source_id=f"{i:022d}")
              for i in range(90)]
    _service(transport).like_tracks(tracks)
    assert sizes == [40, 40, 10]


# --- маппинг ошибок ---


def test_error_mapping_429_retry_after():
    def handler(op, variables):
        return SpotifyHttpError(429, retry_after=3.0)

    service = _service(FakeTransport(graphql_handler=handler))
    with pytest.raises(RateLimitedError) as captured:
        service.read_liked_tracks()
    assert captured.value.retry_after == 3.0


def test_error_mapping_401_session_expired():
    def handler(op, variables):
        return SpotifyHttpError(401)

    service = _service(FakeTransport(graphql_handler=handler))
    with pytest.raises(AuthExpiredError):
        service.read_liked_tracks()


def test_error_mapping_persisted_broken_human():
    def handler(op, variables):
        return SpotifyPersistedQueryError()

    service = _service(FakeTransport(graphql_handler=handler))
    with pytest.raises(SpotifyServiceBrokenError) as captured:
        service.read_liked_tracks()
    assert "Обновите" in captured.value.hint_ru
    assert "Update" in captured.value.hint_en


# --- auth ---


def test_looks_logged_in_heuristic():
    assert looks_logged_in("Home Search Your Library Liked Songs") is True
    assert looks_logged_in("Log in Sign up") is False
    assert looks_logged_in("") is False


def test_browser_auth_login_restore_logout_with_fake_transport():
    transport = FakeTransport()

    def handler(op, variables):
        if op == "profileAttributes":
            return {"me": {"displayName": "Tester"}}
        return {"data": {}}

    transport.graphql_handler = handler
    auth = PlaywrightBrowserAuthStrategy(transport=transport)
    assert auth.login(timeout_s=1.0) == "Tester"
    assert auth.is_signed_in is True
    assert auth.display_name == "Tester"
    assert auth.restore() is True
    auth.logout()
    assert ("close",) in transport.calls
    assert auth.is_signed_in is False


def test_browser_auth_account_name_fallback_spotify():
    transport = FakeTransport()

    def handler(op, variables):
        raise SpotifyHttpError(401)

    transport.graphql_handler = handler
    auth = PlaywrightBrowserAuthStrategy(transport=transport)
    assert auth.login(timeout_s=1.0) == "Spotify"
