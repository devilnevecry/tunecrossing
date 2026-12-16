"""Spotify-адаптер: веб-сессия пользователя (RESEARCH §3, ARCHITECTURE §8.2, ADR-006).

Официальный API для произвольного пользователя невозможен (Personal:
владелец + 5 allowlisted, Premium у владельца; Business: KYB + встроенный
секрет, запрещённый ограничениями проекта). Поэтому основная стратегия —
собственная веб-сессия пользователя на open.spotify.com в видимом
установленном Edge/Chrome (Playwright, persistent profile под каталогом
данных приложения); вызовы идут внутри страницы (``page.evaluate(fetch)``),
куки и origin нативные, сессия живёт только в профиле браузера.

Запрещено здесь по построению: хардкод persisted-хэшей как единственный
источник (хэши только harvested из живого бандла в рантайме + инжектируемый
``HashProvider``), извлечение/копирование сессионных кук наружу, клиентские
секреты, долговечное сохранение bearer (перехваченные заголовки — только
память текущего контекста, диагностический fallback; первичный транспорт —
fetch внутри страницы).

UNVERIFIED-live (живой тест на аккаунте, MT-01..MT-05): формы переменных
операций Pathfinder, форма rootlist/baseRevision для spclient, право
free-аккаунта на запись, поведение embed-лимита ≤100 треков. Всё ниже
транспортной линии покрыто юнит-тестами с FakeTransport/FakePage: ни одного
запуска Playwright и ни одного сетевого вызова в тестах. Код Playwright-
транспорта помечен UNVERIFIED-live и держится компактным.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterable, Mapping
from typing import Any, Protocol, runtime_checkable
from urllib.parse import parse_qs, urlparse

from tunecrossing.core.errors import (
    AuthExpiredError,
    RateLimitedError,
    ServiceNotFoundError,
    TransientNetworkError,
    TunecrossingError,
    UnsupportedAction,
    ValidationError,
)
from tunecrossing.core.models import Playlist, PlaylistRef, Track
from tunecrossing.services.base import AuthStrategy, Capabilities, MusicService

__all__ = [
    "ADD_BATCH_SIZE",
    "LIKE_BATCH_SIZE",
    "LIBRARY_PAGE_SIZE",
    "OP_ADD_TO_LIBRARY",
    "OP_ADD_TO_PLAYLIST",
    "OP_FETCH_LIBRARY_TRACKS",
    "OP_FETCH_PLAYLIST",
    "OP_LIBRARY_V3",
    "OP_PROFILE_ATTRIBUTES",
    "OP_SEARCH_DESKTOP",
    "OP_SEARCH_TRACKS",
    "HashProvider",
    "InMemoryHashProvider",
    "PlaywrightBrowserAuthStrategy",
    "PlaywrightSpotifyTransport",
    "SpotifyAnonPublicStrategy",
    "SpotifyAuthStrategy",
    "SpotifyHttpError",
    "SpotifyMusicService",
    "SpotifyPersistedQueryError",
    "SpotifyServiceBrokenError",
    "SpotifyTransport",
    "extract_playlist_id",
    "extract_track_nodes",
    "harvest_hashes",
    "looks_logged_in",
    "map_spotify_http_error",
    "parse_created_playlist_id",
    "parse_playlist_refs",
    "parse_rootlist_revision",
    "parse_spotify_embed",
    "parse_spotify_link",
    "parse_track_node",
]

# --- константы пачек и операций (имена операций уходят в HashProvider) ----------
LIBRARY_PAGE_SIZE = 50
ADD_BATCH_SIZE = 100  # RESEARCH §6.2.7: addToPlaylist — пачки по 100
LIKE_BATCH_SIZE = 40  # RESEARCH §6.2.7: addToLibrary — пачки по 40 (консервативно)
SEARCH_LIMIT = 20  # UNVERIFIED-live; официальный поиск обрезан до max 10 (RESEARCH §3.1)

OP_FETCH_LIBRARY_TRACKS = "fetchLibraryTracks"
OP_LIBRARY_V3 = "libraryV3"
OP_FETCH_PLAYLIST = "fetchPlaylist"
OP_SEARCH_DESKTOP = "searchDesktop"
OP_SEARCH_TRACKS = "searchTracks"
OP_ADD_TO_PLAYLIST = "addToPlaylist"
OP_ADD_TO_LIBRARY = "addToLibrary"
OP_PROFILE_ATTRIBUTES = "profileAttributes"

#: Ключ списка URI в переменных addToPlaylist (v2-форма по RESEARCH §3).
#: Запасной ключ — конфигурируемая константа на случай живого дрейфа схемы.
ADD_TO_PLAYLIST_URI_KEY = "playlistItemUris"
ADD_TO_PLAYLIST_FALLBACK_URI_KEY = "uris"
LIKE_URI_KEY = "trackUris"
LIKE_FALLBACK_URI_KEY = "uris"

_OPEN_BASE = "https://open.spotify.com"
_PATHFINDER_URL = "https://api-partner.spotify.com/pathfinder/v2/query"
_SPCLIENT_BASE = "https://spclient.wg.spotify.com"

_MAX_PAGES = 500


# --- внутренние ошибки транспорта (сервис маппит их в типизированные) ------------


class SpotifyHttpError(Exception):
    """HTTP-ошибка вызова Spotify (статус + Retry-After), сырая для маппинга."""

    def __init__(
        self,
        status: int,
        retry_after: float | None = None,
        detail: str | None = None,
    ) -> None:
        self.status = int(status)
        self.retry_after = retry_after
        self.detail = detail
        super().__init__(f"spotify http {self.status}")


class SpotifyPersistedQueryError(SpotifyHttpError):
    """PersistedQueryNotFound/412 остался после одного ре-харвеста."""

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(412, detail=detail or "PersistedQueryNotFound")


class SpotifyServiceBrokenError(TunecrossingError):
    """Сервис изменил запросы (persisted-хэши): человеку — обновить приложение."""

    code = "unknown"

    @property
    def message_en(self) -> str:
        return "Spotify is temporarily broken: the service changed its queries"

    @property
    def hint_en(self) -> str:  # type: ignore[override]
        return "Update Tunecrossing to continue — we will pick up the new queries."


def _broken_error() -> SpotifyServiceBrokenError:
    return SpotifyServiceBrokenError(
        "Spotify временно сломан: сервис изменил свои запросы",
        hint="Обновите приложение — мы подхватим новые запросы. Уже сделанное не потеряется.",
        detail="PersistedQueryNotFound after re-harvest",
    )


def _parse_retry_after(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    text = str(value).strip()
    return float(text) if text.isdigit() else None


def map_spotify_http_error(
    status: int,
    retry_after: float | None = None,
    detail: str | None = None,
) -> TunecrossingError:
    """HTTP-статус Spotify → типизированная человеческая ошибка (§7.3)."""
    status = int(status)
    if status == 429:
        return RateLimitedError(retry_after=retry_after, detail=detail)
    if status in (401, 403):
        return AuthExpiredError(detail=detail or f"http {status}")
    if status == 412:
        return _broken_error()
    if status == 404:
        return ServiceNotFoundError(detail=detail or "http 404")
    if status >= 500:
        return TransientNetworkError(detail=detail or f"http {status}")
    return TunecrossingError(detail=detail or f"http {status}")


def _map_transport_error(exc: Exception) -> TunecrossingError:
    """Любую ошибку транспорта — в типизированную (§7.3), токены не светим."""
    if isinstance(exc, TunecrossingError):
        return exc
    if isinstance(exc, SpotifyPersistedQueryError):
        return _broken_error()
    if isinstance(exc, SpotifyHttpError):
        return map_spotify_http_error(exc.status, exc.retry_after, exc.detail)
    # Транспорт может бросать свои исключения со status/retry_after атрибутами.
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    if isinstance(status, int):
        return map_spotify_http_error(
            status, _parse_retry_after(getattr(exc, "retry_after", None))
        )
    if isinstance(exc, TimeoutError | ConnectionError):
        return TransientNetworkError(detail=type(exc).__name__)
    return TransientNetworkError(detail=type(exc).__name__)


# --- HashProvider: persisted-хэши только из живого бандла ------------------------


@runtime_checkable
class HashProvider(Protocol):
    """Поставщик persisted-хэшей Pathfinder: имя операции → sha256 (64 hex).

    Реализация в проде собирает хэши из живого JS-бандла страницы в рантайме
    (см. ``harvest_hashes``); тесты подставляют фейк. Хардкод как единственный
    источник запрещён ARCHITECTURE §8.2.
    """

    def hash_for(self, operation_name: str) -> str | None:
        """Текущий хэш операции или None, если ещё не собран."""
        ...

    def reharvest(self) -> dict[str, str]:
        """Пересобрать хэши (один раз при PersistedQueryNotFound); вернуть карту."""
        ...


class InMemoryHashProvider:
    """Простой поставщик: карта в памяти + опциональный reharvest-колбэк.

    ``reharvest_fn`` в проде — сбор из живого бандла текущей страницы;
    в тестах — фейк, возвращающий новую карту.
    """

    def __init__(
        self,
        hashes: Mapping[str, str] | None = None,
        *,
        reharvest_fn: Any = None,
    ) -> None:
        self._hashes: dict[str, str] = dict(hashes or {})
        self._reharvest_fn = reharvest_fn

    def hash_for(self, operation_name: str) -> str | None:
        return self._hashes.get(operation_name)

    def get(self, operation_name: str) -> str | None:
        return self.hash_for(operation_name)

    def update(self, hashes: Mapping[str, str]) -> None:
        for name, value in hashes.items():
            if name and value:
                self._hashes[str(name)] = str(value)

    def reharvest(self) -> dict[str, str]:
        if self._reharvest_fn is not None:
            harvested = self._reharvest_fn() or {}
            if isinstance(harvested, Mapping):
                self.update(harvested)  # type: ignore[arg-type]
        return dict(self._hashes)

    def as_dict(self) -> dict[str, str]:
        return dict(self._hashes)


# --- чистый харвест persisted-хэшей из текста JS-бандла ---------------------------

_HEX64 = r"[0-9a-fA-F]{64}"
_NAME = r"[A-Za-z_][A-Za-z0-9_.]*"
_Q = r"\\?[\"']"  # кавычка, возможно экранированная внутри JS-строки бандла
_HARVEST_TRIPLE_RE = re.compile(
    _Q + r"(?P<name>" + _NAME + r")" + _Q + r"\s*,\s*" + _Q
    + r"(?:query|mutation|subscription)" + _Q + r"\s*,\s*" + _Q
    + r"(?P<hash>" + _HEX64 + r")" + _Q
)
_HARVEST_NAMED_RE = re.compile(
    _Q + r"(?:name|operationName)" + _Q + r"\s*[:=]\s*" + _Q
    + r"(?P<name>" + _NAME + r")" + _Q
)
_HARVEST_HASH_NEAR_RE = re.compile(
    _Q + r"(?:sha256Hash|persistedQueryHash|hash)" + _Q + r"\s*[:=]\s*" + _Q
    + r"(?P<hash>" + _HEX64 + r")" + _Q
)
_HARVEST_OBJECT_RE = re.compile(
    _Q + r"(?P<name>" + _NAME + r")" + _Q + r"\s*:\s*\{[^}]{0,400}?"
    + _Q + r"(?:sha256Hash|persistedQueryHash|hash)" + _Q + r"\s*[:=]\s*" + _Q
    + r"(?P<hash>" + _HEX64 + r")" + _Q
)
_GENERIC_NAMES = {
    "query", "mutation", "subscription", "hash", "sha256Hash",
    "persistedQueryHash", "name", "operationName", "type", "data", "errors",
}


def harvest_hashes(js_texts: Iterable[str | bytes]) -> dict[str, str]:
    """Чистая функция: имя операции → persisted sha256 из текстов JS-бандлов.

    Распознаёт формы бандлов (все — UNVERIFIED эвристики, живой бандл решает):
    ``"name","query","<64hex>"``; ``{name: {sha256Hash: "<64hex>"}}``;
    пара ``name/operationName`` + ``sha256Hash`` рядом в окне ~300 символов.
    Кавычки могут быть экранированы (``\\"name\\"`` внутри строк бандла).
    Ничего не хардкодит: только то, что нашлось в переданном тексте.
    """
    result: dict[str, str] = {}

    def _accept(name: str, digest: str) -> None:
        name = name.strip()
        if name and name not in _GENERIC_NAMES and name not in result:
            result[name] = digest.lower()

    for raw in js_texts:
        text = raw.decode("utf-8", "ignore") if isinstance(raw, bytes | bytearray) else str(raw)
        for match in _HARVEST_TRIPLE_RE.finditer(text):
            _accept(match.group("name"), match.group("hash"))
        for match in _HARVEST_OBJECT_RE.finditer(text):
            _accept(match.group("name"), match.group("hash"))
        for match in _HARVEST_NAMED_RE.finditer(text):
            window = text[match.end(): match.end() + 300]
            near = _HARVEST_HASH_NEAR_RE.search(window)
            if near:
                _accept(match.group("name"), near.group("hash"))
    return result


# --- ссылки на плейлисты ----------------------------------------------------------

_PLAYLIST_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")


def parse_spotify_link(url: str) -> str:
    """Извлечь id плейлиста из ссылки/URI Spotify; ValidationError, если не она.

    Формы: open.spotify.com/playlist/{id}, intl-xx/playlist/{id},
    user/.../playlist/{id}, embed.spotify.com/?uri=spotify:playlist:{id},
    embed.../playlist/{id}, spotify:playlist:{id}. Чужие типы
    (track/album/artist) и мусор — ValidationError с человеческой подсказкой.
    """
    if not isinstance(url, str) or not url.strip():
        raise ValidationError("Вставьте ссылку на плейлист Spotify.")
    text = url.strip()
    if text.startswith("spotify:"):
        parts = text.split(":")
        if len(parts) >= 3 and parts[0] == "spotify" and parts[1] == "playlist":
            candidate = parts[2].strip()
            if _PLAYLIST_ID_RE.fullmatch(candidate):
                return candidate
        raise ValidationError(
            "Это не ссылка на плейлист Spotify. Нужна ссылка вида "
            "https://open.spotify.com/playlist/...",
        )
    parsed = urlparse(text if "://" in text else f"https://{text}")
    params = parse_qs(parsed.query)
    uri_values = params.get("uri") or []
    for value in uri_values:
        try:
            return parse_spotify_link(value)
        except ValidationError:
            continue
    segments = [seg for seg in parsed.path.split("/") if seg]
    for index, segment in enumerate(segments[:-1]):
        if segment == "playlist":
            candidate = segments[index + 1]
            if _PLAYLIST_ID_RE.fullmatch(candidate):
                return candidate
            raise ValidationError(
                "Не получилось прочитать ссылку на плейлист Spotify. "
                "Проверьте, что ссылка полная.",
            )
    raise ValidationError(
        "Это не ссылка на плейлист Spotify. Нужна ссылка вида "
        "https://open.spotify.com/playlist/...",
    )


def extract_playlist_id(url: str) -> str:
    """Алиас parse_spotify_link."""
    return parse_spotify_link(url)


def _id_from_uri_or_id(value: Any) -> str | None:
    """'spotify:playlist:ID' / 'ID' / URL → голый id; иначе None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.startswith("spotify:"):
        parts = text.split(":")
        return parts[2] if len(parts) >= 3 and parts[2] else None
    if _PLAYLIST_ID_RE.fullmatch(text):
        return text
    try:
        return parse_spotify_link(text)
    except TunecrossingError:
        return None


def _track_id_from_uri(uri: Any) -> str | None:
    if not isinstance(uri, str) or not uri.strip():
        return None
    parts = uri.strip().split(":")
    if len(parts) >= 3 and parts[0] == "spotify" and parts[1] == "track":
        return parts[2] or None
    return None


# --- защитный парсинг треков из Pathfinder-JSON -----------------------------------


def _walk(obj: Any) -> Iterable[Any]:
    """Обход JSON-структуры (dict/list) в глубину."""
    yield obj
    if isinstance(obj, Mapping):
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list | tuple):
        for value in obj:
            yield from _walk(value)


def _as_dict(value: Any) -> dict[str, Any] | None:
    return dict(value) if isinstance(value, Mapping) else None


def _coerce_duration_ms(node: Mapping[str, Any]) -> int | None:
    for key in ("duration_ms", "durationMs"):
        value = node.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return int(value)
    duration = node.get("duration")
    if isinstance(duration, int | float) and not isinstance(duration, bool):
        return int(duration)
    if isinstance(duration, Mapping):
        for key in ("totalMilliseconds", "total_milliseconds", "milliseconds", "ms"):
            value = duration.get(key)
            if isinstance(value, int | float) and not isinstance(value, bool):
                return int(value)
    return None


def _artist_names(node: Mapping[str, Any]) -> tuple[str, ...]:
    names: list[str] = []

    def _add(value: Any) -> None:
        item = _as_dict(value)
        if item is not None:
            name = item.get("name")
            if isinstance(name, str) and name.strip():
                names.append(name.strip())
        elif isinstance(value, str) and value.strip():
            names.append(value.strip())

    artists = node.get("artists")
    if isinstance(artists, list | tuple):
        for entry in artists:
            _add(entry)
    elif artists is not None:
        _add(artists)
    if not names:
        _add(node.get("artist"))
    if not names:
        _add(node.get("primaryArtist"))
    if not names:
        subtitle = node.get("subtitle")
        if isinstance(subtitle, str) and subtitle.strip():
            # Embed subtitle: "Artist1, Artist2" или "Artist • Album".
            head = subtitle.split(" • ")[0].split("•")[0]
            names = [part.strip() for part in re.split(r"\s*,\s*|\s+&\s+", head) if part.strip()]
    return tuple(names)


def _album_name(node: Mapping[str, Any]) -> str | None:
    album = node.get("album")
    item = _as_dict(album)
    if item is not None:
        name = item.get("name") or item.get("title")
        return str(name) if isinstance(name, str) and name.strip() else None
    if isinstance(album, str) and album.strip():
        return album.strip()
    return None


def _extract_isrc(node: Mapping[str, Any]) -> str | None:
    for key in ("external_ids", "externalIds", "external_ids_map"):
        container = _as_dict(node.get(key))
        if container is not None:
            value = container.get("isrc") or container.get("ISRC")
            if isinstance(value, str) and value.strip():
                return value.strip()
    value = node.get("isrc")
    return value.strip() if isinstance(value, str) and value.strip() else None


def parse_track_node(node: Mapping[str, Any]) -> Track | None:
    """Один узел трека Pathfinder/embed → Track (None, если не похож на трек).

    Защитно: обёртка ``{"track": {...}}`` разворачивается; имя — name/title;
    длительность — duration.totalMilliseconds | duration_ms/durationMs;
    uri/id → source_id; ISRC — external_ids.isrc, если сервис его отдаёт.
    """
    data = _as_dict(node)
    if data is None:
        return None
    inner = _as_dict(data.get("track")) or _as_dict(data.get("item"))
    if inner is not None and parse_track_node(inner) is not None:
        data = inner
    title = data.get("name") or data.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    uri = data.get("uri") if isinstance(data.get("uri"), str) else None
    raw_id = data.get("id") if isinstance(data.get("id"), str) else None
    artists = _artist_names(data)
    duration_ms = _coerce_duration_ms(data)
    album = _album_name(data)
    looks_like = bool(
        (uri and ":track:" in uri)
        or raw_id
        or artists
        or duration_ms is not None
        or album
        or _extract_isrc(data)
        or isinstance(data.get("subtitle"), str)
    )
    if not looks_like:
        return None
    source_id = _track_id_from_uri(uri) or raw_id
    extra: dict[str, Any] = {}
    if uri:
        extra["uri"] = uri
    return Track(
        title=title.strip(),
        artists=artists,
        album=album,
        duration_ms=duration_ms,
        isrc=_extract_isrc(data),
        source_service="spotify",
        source_id=source_id,
        extra=extra,
    )


def extract_track_nodes(payload: Any) -> list[Track]:
    """Все трек-узлы из произвольного Pathfinder-JSON (защитный обход).

    Дедуп — по identity исходных объектов JSON (обёртка ``{"track": X}`` и сам
    X не должны давать два трека); одинаковые треки разными объектами
    (легитимные дубли плейлиста) сохраняются.
    """
    tracks: list[Track] = []
    seen_objects: set[int] = set()
    for obj in _walk(payload):
        if id(obj) in seen_objects:
            continue
        data = _as_dict(obj)
        if data is None:
            continue
        raw_wrapped = obj.get("track") or obj.get("item")  # type: ignore[attr-defined]
        candidate_obj = raw_wrapped if isinstance(raw_wrapped, Mapping) else obj
        if id(candidate_obj) in seen_objects:
            continue
        track = parse_track_node(
            candidate_obj if isinstance(candidate_obj, Mapping) else data
        )
        if track is not None:
            seen_objects.add(id(obj))
            seen_objects.add(id(candidate_obj))
            tracks.append(track)
    return tracks


def parse_playlist_refs(payload: Any) -> list[PlaylistRef]:
    """Ссылки плейлистов из libraryV3-подобного JSON (защитный обход)."""
    refs: list[PlaylistRef] = []
    seen: set[str] = set()
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        uri = data.get("uri") if isinstance(data.get("uri"), str) else None
        name = data.get("name") or data.get("title")
        playlist_id = None
        if uri and ":playlist:" in uri:
            playlist_id = _id_from_uri_or_id(uri)
        elif str(data.get("type") or "").lower() == "playlist":
            playlist_id = _id_from_uri_or_id(data.get("id"))
        if not playlist_id or playlist_id in seen:
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        count = 0
        for key in ("track_count", "trackCount", "totalCount", "total_count", "size"):
            value = data.get(key)
            if isinstance(value, int | float) and not isinstance(value, bool):
                count = int(value)
                break
        if not count:
            tracks_node = _as_dict(data.get("tracks"))
            if tracks_node is not None:
                for key in ("totalCount", "total_count", "count"):
                    value = tracks_node.get(key)
                    if isinstance(value, int | float) and not isinstance(value, bool):
                        count = int(value)
                        break
        seen.add(playlist_id)
        refs.append(PlaylistRef(id=playlist_id, name=name.strip(), track_count=count))
    return refs


def _find_playlist_name(payload: Any) -> str | None:
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        uri = data.get("uri") if isinstance(data.get("uri"), str) else ""
        if ":playlist:" in uri:
            name = data.get("name") or data.get("title")
            if isinstance(name, str) and name.strip():
                return name.strip()
    # Запасной вариант: контейнер с именем и списком items/tracks.
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        name = data.get("name") or data.get("title")
        if not (isinstance(name, str) and name.strip()):
            continue
        if any(isinstance(data.get(key), list) for key in ("items", "tracks", "trackList")):
            return name.strip()
    return None


# --- embed: публичный плейлист без логина (стратегия A) ----------------------------


def parse_spotify_embed(html: str, playlist_id: str | None = None) -> Playlist:
    """Чистый парсер embed-страницы: __NEXT_DATA__ → entity.trackList.

    Embed отдаёт ≤100 треков и (по RESEARCH §3.5) без URI/ISRC/длительности;
    всё, что реально присутствует в фикстуре/живом ответе, подхватывается
    защитно. Лимит документируется в ``playlist.extra``:
    ``{"truncated_possible": len(tracks) >= 100, "source": "embed"}`` —
    у модели Playlist поля extra нет, атрибут ставится динамически, а также
    у каждого трека помечается ``embed_limited``.
    """
    script_match = re.search(
        r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>',
        html or "",
        flags=re.DOTALL | re.IGNORECASE,
    )
    if not script_match:
        raise ValidationError(
            "Не получилось прочитать страницу плейлиста Spotify. "
            "Возможно, плейлист закрыт или ссылка устарела.",
        )
    try:
        data = json.loads(script_match.group(1))
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValidationError(
            "Не получилось прочитать страницу плейлиста Spotify. "
            "Попробуйте открыть ссылку ещё раз.",
        ) from exc
    entity: dict[str, Any] | None = None
    for obj in _walk(data):
        candidate = _as_dict(obj)
        if candidate is not None and isinstance(candidate.get("trackList"), list):
            entity = candidate
            break
    if entity is None:
        raise ValidationError(
            "На странице плейлиста не нашлось списка треков. "
            "Возможно, плейлист закрыт или ссылка устарела.",
        )
    resolved_id = playlist_id
    if not resolved_id:
        resolved_id = _id_from_uri_or_id(entity.get("uri")) or _id_from_uri_or_id(entity.get("id"))
    name = entity.get("name") or entity.get("title")
    tracks: list[Track] = []
    for item in entity.get("trackList") or []:
        track = parse_track_node(item) if isinstance(item, Mapping) else None
        if track is None:
            continue
        track.extra["embed_limited"] = True
        tracks.append(track)
    playlist = Playlist(
        id=resolved_id,
        name=str(name).strip() if isinstance(name, str) and name.strip() else "Плейлист Spotify",
        tracks=tracks,
        owner=(
            str(entity.get("subtitle")).strip()
            if isinstance(entity.get("subtitle"), str) and entity.get("subtitle").strip()
            else None
        ),
        source="spotify",
        kind="playlist",
    )
    playlist.extra = {"truncated_possible": len(tracks) >= 100, "source": "embed"}  # type: ignore[attr-defined]
    return playlist


# --- spclient payload helpers (формы UNVERIFIED-live) --------------------------------


def parse_rootlist_revision(payload: Any) -> Any:
    """baseRevision/revision из ответа rootlist (защитный поиск по ключам)."""
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        for key in ("baseRevision", "base_revision", "revision"):
            value = data.get(key)
            if value is not None and not isinstance(value, bool):
                return value
    raise TransientNetworkError(
        "Сервис не отдал актуальную ревизию списка плейлистов. Попробуйте ещё раз.",
        detail="rootlist revision missing",
    )


def parse_created_playlist_id(payload: Any) -> str:
    """id созданного плейлиста из spclient-ответа (uri или id, защитно)."""
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        uri = data.get("uri")
        if isinstance(uri, str) and ":playlist:" in uri:
            found = _id_from_uri_or_id(uri)
            if found:
                return found
        playlist_id = _id_from_uri_or_id(data.get("id"))
        if playlist_id and (isinstance(uri, str) or "playlist" in data):
            return playlist_id
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        playlist_id = _id_from_uri_or_id(data.get("id"))
        if playlist_id:
            return playlist_id
    raise TransientNetworkError(
        "Сервис создал плейлист, но не сказал его адрес. "
        "Проверьте список плейлистов и не плодите дубли.",
        detail="created playlist id missing",
    )


def _is_persisted_failure(status: int, payload: Any) -> bool:
    if status == 412:
        return True
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        for key in ("code", "message", "error", "errorType"):
            value = data.get(key)
            if isinstance(value, str) and "PersistedQueryNotFound" in value:
                return True
            if isinstance(value, str) and "PERSISTED_QUERY_NOT_FOUND" in value.upper():
                return True
        extensions = _as_dict(data.get("extensions") or data.get("error"))
        if extensions is not None:
            code = extensions.get("code")
            if isinstance(code, str) and "PERSISTED" in code.upper():
                return True
    return False


def _retry_after_from_payload(payload: Any) -> float | None:
    for obj in _walk(payload):
        data = _as_dict(obj)
        if data is None:
            continue
        for key in ("retryAfter", "retry_after", "Retry-After"):
            parsed = _parse_retry_after(data.get(key))
            if parsed is not None:
                return parsed
        headers = _as_dict(data.get("headers"))
        if headers is not None:
            for key, value in headers.items():
                if str(key).lower() == "retry-after":
                    parsed = _parse_retry_after(value)
                    if parsed is not None:
                        return parsed
    return None


# --- транспорт: синхронный интерфейс -----------------------------------------------


class SpotifyTransport:
    """Транспорт веб-сессии: Pathfinder + spclient + страница, синхронно.

    Базовая реализация даёт рабочие rootlist-хелперы поверх ``spclient``;
    Playwright-реализация переопределяет только три примитива. Фейки в
    тестах наследуют этот класс и переопределяют примитивы. Формы payload
    spclient/rootlist — UNVERIFIED-live (см. docstring методов).
    """

    user_id: str | None = None

    def graphql(self, operation_name: str, variables: dict) -> dict:
        """Pathfinder POST /pathfinder/v2/query (persisted hash из HashProvider)."""
        raise NotImplementedError

    def spclient(self, method: str, path: str, payload: dict | None = None) -> dict:
        """spclient.wg.spotify.com (protobuf-JSON дельты), напр. playlist/v2."""
        raise NotImplementedError

    def fetch_via_page(self, url: str) -> str:
        """Текст страницы/ресурса через fetch внутри страницы (embed HTML)."""
        raise NotImplementedError

    # -- rootlist: новый плейлист обязан попасть в rootlist, иначе невидим ------
    def _resolve_user_id(self) -> str:
        user_id = getattr(self, "user_id", None) or getattr(self, "_user_id", None)
        current = getattr(self, "current_user_id", None)
        if not user_id and callable(current):
            user_id = current()
        return str(user_id) if user_id else "me"  # UNVERIFIED-live: wg может не знать "me"

    def rootlist_revision(self) -> Any:
        """Актуальный baseRevision rootlist — КАЖДЫЙ раз свежий, без кэша.

        UNVERIFIED-live: путь ``/user/{user_id}/rootlist`` и ключи ревизии.
        """
        user_id = self._resolve_user_id()
        payload = self.spclient("GET", f"/user/{user_id}/rootlist", None)
        return parse_rootlist_revision(payload)

    def create_playlist_spclient(self, name: str) -> str:
        """Создать плейлист через spclient POST /playlist/v2/playlist → id.

        UNVERIFIED-live: поля payload (``name``; приватность по умолчанию
        сервера не выдумываем). Возвращается голый id (без spotify:playlist:).
        """
        payload = self.spclient("POST", "/playlist/v2/playlist", {"name": name})
        return parse_created_playlist_id(payload)

    def rootlist_add(self, playlist_uri: str) -> dict:
        """Добавить созданный плейлист в rootlist: свежая ревизия → POST changes.

        Порядок принципиален: сначала чтение актуального baseRevision,
        затем один POST /user/{user_id}/rootlist/changes с действием ADD.
        UNVERIFIED-live: форма changes (action/uris) и путь с user_id.
        """
        revision = self.rootlist_revision()
        user_id = self._resolve_user_id()
        payload = {
            "baseRevision": revision,
            "changes": [{"action": "ADD", "uris": [playlist_uri]}],
        }
        result = self.spclient("POST", f"/user/{user_id}/rootlist/changes", payload)
        return result if isinstance(result, dict) else {"result": result}


_PATHFINDER_FETCH_JS = """
async ({url, payload}) => {
  const response = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: {"content-type": "application/json"},
    body: JSON.stringify(payload),
  });
  return {
    status: response.status,
    retryAfter: response.headers.get("retry-after"),
    text: await response.text(),
  };
}
"""

_FETCH_TEXT_JS = """
async ({url, method, payload}) => {
  const options = {method: method, credentials: "include"};
  if (payload !== null && payload !== undefined) {
    options.headers = {"content-type": "application/json"};
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(url, options);
  return {
    status: response.status,
    retryAfter: response.headers.get("retry-after"),
    text: await response.text(),
  };
}
"""

_COLLECT_JS_TEXTS_JS = """
async () => {
  const entries = performance.getEntriesByType("resource")
    .filter(e => e.name.includes(".js"))
    .map(e => e.name);
  const texts = [];
  for (const url of entries.slice(0, 40)) {
    try {
      const r = await fetch(url, {credentials: "include"});
      if (r.ok) texts.push(await r.text());
    } catch (e) { /* бандл не критичен по одному */ }
  }
  return texts;
}
"""

_PROBE_JS = """
() => {
  const userWidget = document.querySelector(
    '[data-testid="user-widget-link"], [data-testid="user-widget"]');
  const loginButton = document.querySelector('[data-testid="login-button"]');
  return {
    userWidget: Boolean(userWidget),
    loginButton: Boolean(loginButton),
    text: document.body ? document.body.innerText.slice(0, 4000) : "",
  };
}
"""


class PlaywrightSpotifyTransport(SpotifyTransport):
    """UNVERIFIED-live: видимый установленный браузер, persistent profile.

    Компактная живая реализация: ленивый импорт playwright, цепочка каналов
    msedge → chrome → executable_path, headed persistent context, goto
    open.spotify.com, перехват заголовков живых Pathfinder-запросов только
    в память (диагностический fallback; первично — fetch в странице, куки
    нативные). Re-harvest хэшей ровно один раз при PersistedQueryNotFound/412,
    затем один повтор; второй провал — SpotifyPersistedQueryError.

    Жизненный цикл: транспорт владеет браузером, пока сессия жива;
    ``close()`` закрывает контекст, профиль на диске НЕ удаляет.
    """

    def __init__(
        self,
        profile_dir: Any = None,
        hash_provider: HashProvider | None = None,
        *,
        page: Any = None,
        user_id: str | None = None,
        channels: tuple[str, ...] = ("msedge", "chrome"),
        login_timeout_s: float = 60.0,
    ) -> None:
        self.profile_dir = profile_dir
        self.hash_provider = hash_provider
        self.user_id = user_id
        self._channels = channels
        self._login_timeout_s = login_timeout_s
        self._page = page
        self._own_page = page is None
        self._context = None
        self._playwright = None
        self._pw_handle = None
        self._started_headless = False
        self._hash_cache: dict[str, str] = {}
        # Только память текущего контекста: никогда не пишется на диск/keyring.
        self._captured_auth_headers: dict[str, str] = {}

    # -- запуск -------------------------------------------------------------------
    def _ensure_page(self) -> Any:
        if self._page is not None:
            return self._page
        self.ensure_started()
        if self._page is None:
            raise TransientNetworkError("Браузер Spotify не открылся.", detail="no page")
        return self._page

    def ensure_started(self, headless: bool = False) -> Any:
        """Открыть (один раз) установленный браузер на профиле.

        headless=True — тихая проба сохранённой сессии (restore): окно не
        всплывает. Видимый режим нужен только настоящему логину (капча/2FA)
        и поднимается сам при следующем запросе, если стартовали в фоне.
        """
        if self._page is not None:
            if headless or not self._started_headless:
                return self._page
            self.close()  # был headless, нужен видимый (логин) — перезапуск
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - живой путь
            raise TransientNetworkError(
                "Не получилось открыть браузер для Spotify.",
                detail=type(exc).__name__,
            ) from exc
        if self.profile_dir is None:  # pragma: no cover - живой путь
            raise ValidationError("Не задан каталог профиля браузера Spotify.")
        user_data_dir = str(self.profile_dir)
        last_error: Exception | None = None
        handle = sync_playwright().start()
        try:
            context = None
            for channel in self._channels:
                try:
                    context = handle.chromium.launch_persistent_context(
                        user_data_dir=user_data_dir,
                        channel=channel,
                        headless=headless,
                    )
                    break
                except Exception as exc:  # канал не установлен — следующий
                    last_error = exc
            if context is None:  # executable_path fallback (UNVERIFIED-live)
                executable = self._find_browser_executable()
                if executable:
                    context = handle.chromium.launch_persistent_context(
                        user_data_dir=user_data_dir,
                        executable_path=executable,
                        headless=headless,
                    )
            if context is None:
                raise last_error or RuntimeError("no browser channel")
        except Exception as exc:
            try:
                handle.stop()
            except Exception:
                pass
            if isinstance(exc, TunecrossingError):
                raise
            raise _browser_missing_or_transient(exc, last_error) from exc
        self._pw_handle = handle
        self._context = context
        self._started_headless = headless
        self._page = context.pages[0] if context.pages else context.new_page()
        self._own_page = True
        self._install_header_capture(self._page)
        self._page.goto(f"{_OPEN_BASE}/", wait_until="domcontentloaded",
                        timeout=int(self._login_timeout_s * 1000))
        self._try_harvest_from_page()
        return self._page

    # Алиасы, которыми пользуется AuthStrategy у разных транспортных фейков.
    start = ensure_started
    launch = ensure_started

    def _find_browser_executable(self) -> str | None:  # pragma: no cover - живой путь
        import shutil
        from pathlib import Path

        for candidate in ("msedge", "chrome", "microsoft-edge", "google-chrome"):
            found = shutil.which(candidate)
            if found:
                return found
        windows_paths = [
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        ]
        for path in windows_paths:
            if path.exists():
                return str(path)
        return None

    def _install_header_capture(self, page: Any) -> None:  # pragma: no cover - живой путь
        def _on_request(request: Any) -> None:
            try:
                if "api-partner.spotify.com" not in str(getattr(request, "url", "")):
                    return
                headers = getattr(request, "headers", {}) or {}
                lowered = {str(k).lower(): v for k, v in dict(headers).items()}
                for key in ("authorization", "client-token"):
                    if lowered.get(key):
                        self._captured_auth_headers[key] = str(lowered[key])
            except Exception:
                return

        try:
            page.on("request", _on_request)
        except Exception:
            pass

    def close(self) -> None:
        try:
            if self._context is not None:
                self._context.close()
        except Exception:
            pass
        try:
            if self._pw_handle is not None:
                self._pw_handle.stop()
        except Exception:
            pass
        self._context = None
        self._pw_handle = None
        self._started_headless = False
        # _page сбрасываем только у настоящего браузера; инжектированную
        # тестовую страницу не трогаем молча — просто закрываем контекст.
        if hasattr(self, "_own_page") and self._own_page:
            self._page = None

    def probe_logged_in(self) -> bool:
        """Живой зонд входа: виджет пользователя или Pathfinder-успех эвристики."""
        try:
            page = self._ensure_page()
            result = page.evaluate(_PROBE_JS)
        except Exception:
            return False
        if isinstance(result, Mapping):
            if result.get("userWidget"):
                return True
            return looks_logged_in(str(result.get("text") or ""))
        return looks_logged_in(str(result or ""))

    # -- хэши -----------------------------------------------------------------------
    def _resolve_hash(self, operation_name: str) -> str | None:
        provider = self.hash_provider
        if provider is not None:
            getter = getattr(provider, "hash_for", None) or getattr(provider, "get", None)
            if callable(getter):
                value = getter(operation_name)
                if value:
                    return str(value)
        return self._hash_cache.get(operation_name)

    def _collect_js_texts_via_page(self, page: Any) -> list[str]:
        result = page.evaluate(_COLLECT_JS_TEXTS_JS)
        if isinstance(result, list | tuple):
            return [str(item) for item in result]
        return [str(result)] if result else []

    def _reharvest_once(self) -> dict[str, str]:
        harvested: dict[str, str] = {}
        try:
            page = self._ensure_page()
            harvested = harvest_hashes(self._collect_js_texts_via_page(page))
        except Exception:
            harvested = {}
        if not harvested and self.hash_provider is not None:
            reharvest = getattr(self.hash_provider, "reharvest", None)
            if callable(reharvest):
                try:
                    supplied = reharvest() or {}
                except Exception:
                    supplied = {}
                if isinstance(supplied, Mapping):
                    harvested = {str(k): str(v) for k, v in supplied.items()}
        if harvested:
            self._hash_cache.update(harvested)
            updater = getattr(self.hash_provider, "update", None)
            if callable(updater):
                try:
                    updater(harvested)
                except Exception:
                    pass
        return dict(self._hash_cache)

    def reharvest_hashes(self) -> dict[str, str]:
        """Один ре-харвест из живого бандла (публичный вход для диагностики)."""
        return self._reharvest_once()

    def _try_harvest_from_page(self) -> None:
        try:
            self._reharvest_once()
        except Exception:
            pass

    # -- примитивы --------------------------------------------------------------------
    def _call_page_fetch(
        self, page: Any, url: str, payload: dict | None, method: str = "POST"
    ) -> tuple[int, Any, float | None]:
        result = page.evaluate(
            _FETCH_TEXT_JS if payload is not None or method != "POST" else _PATHFINDER_FETCH_JS,
            {"url": url, "method": method, "payload": payload},
        )
        if isinstance(result, str):
            return 200, _parse_json_text(result), None
        if not isinstance(result, Mapping):
            return 200, {}, None
        status_value = result.get("status", 200)
        status = int(status_value) if isinstance(status_value, int | float) else 200
        retry_after = _parse_retry_after(result.get("retryAfter") or result.get("retry_after"))
        if "json" in result:
            return status, result.get("json"), retry_after
        text = str(result.get("text") or "")
        return status, _parse_json_text(text), retry_after

    def graphql(self, operation_name: str, variables: dict) -> dict:
        page = self._ensure_page()
        digest = self._resolve_hash(operation_name)
        if not digest:
            self._reharvest_once()
            digest = self._resolve_hash(operation_name)
        status, payload, retry_after = self._graphql_once(
            page, operation_name, variables, digest
        )
        if _is_persisted_failure(status, payload):
            self._reharvest_once()
            digest = self._resolve_hash(operation_name)
            status, payload, retry_after = self._graphql_once(
                page, operation_name, variables, digest
            )
            if _is_persisted_failure(status, payload):
                raise SpotifyPersistedQueryError()
        if status == 429:
            retry = _retry_after_from_payload(payload) or retry_after
            raise SpotifyHttpError(429, retry_after=retry)
        if status >= 400:
            raise SpotifyHttpError(status, retry_after=retry_after)
        return payload if isinstance(payload, dict) else {"data": payload}

    def _graphql_once(
        self, page: Any, operation_name: str, variables: dict, digest: str | None
    ) -> tuple[int, Any, float | None]:
        extensions: dict[str, Any] = {}
        if digest:
            extensions["persistedQuery"] = {"version": 1, "sha256Hash": digest}
        payload: dict[str, Any] = {
            "operationName": operation_name,
            "variables": variables,
            "extensions": extensions,
        }
        return self._call_page_fetch(page, _PATHFINDER_URL, payload, method="POST")

    def spclient(self, method: str, path: str, payload: dict | None = None) -> dict:
        page = self._ensure_page()
        if path.startswith("http"):
            url = path
        else:
            url = f"{_SPCLIENT_BASE}{path if path.startswith('/') else '/' + path}"
        status, body, retry_after = self._call_page_fetch(
            page, url, payload, method=method.upper()
        )
        if status >= 400:
            raise SpotifyHttpError(
                status, retry_after=_retry_after_from_payload(body) or retry_after
            )
        return body if isinstance(body, dict) else {"result": body}

    def fetch_via_page(self, url: str) -> str:
        page = self._ensure_page()
        result = page.evaluate(_FETCH_TEXT_JS, {"url": url, "method": "GET", "payload": None})
        if isinstance(result, str):
            return result
        if isinstance(result, Mapping):
            status = result.get("status", 200)
            if isinstance(status, int | float) and int(status) >= 400:
                retry = _parse_retry_after(result.get("retryAfter"))
                raise SpotifyHttpError(int(status), retry_after=retry)
            return str(result.get("text") or "")
        return str(result or "")


def _browser_missing_or_transient(  # pragma: no cover - живой путь
    exc: Exception, last_error: Exception | None = None
) -> TunecrossingError:
    from tunecrossing.core.errors import BrowserMissingError

    text = f"{type(exc).__name__}: {exc} {last_error or ''}".lower()
    tokens = ("executable", "channel", "chromium", "browser", "msedge", "chrome")
    if any(token in text for token in tokens):
        return BrowserMissingError(detail="installed Edge/Chrome not found")
    return TransientNetworkError(
        "Не получилось открыть браузер для Spotify.", detail=type(exc).__name__
    )


def _parse_json_text(text: str) -> Any:
    if not text:
        return {}
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return {"raw": text[:2000]}


# --- вход: зонд залогиненности ------------------------------------------------------


def looks_logged_in(page_text: str) -> bool:
    """Эвристика «страница залогинена» по видимому тексту (UNVERIFIED-live).

    Чистый помощник для зондa страницы: маркеры залогиненной оболочки
    (Your Library / Liked Songs и RU-эквиваленты) побеждают; страница только
    с Log in/Sign up — не залогинена. Значения кук здесь не читаются вообще.
    """
    if not page_text or not page_text.strip():
        return False
    low = page_text.lower()
    logged_in_markers = (
        "your library", "liked songs", "ваша библиотека", "любимые треки",
        "user-widget", "home search your library",
    )
    if any(marker in low for marker in logged_in_markers):
        return True
    if any(marker in low for marker in ("log in", "sign up", "войти", "зарегистрируйтесь")):
        return False
    return False


# --- публичная стратегия без логина (stub, стратегия B) -----------------------------


class SpotifyAnonPublicStrategy:
    """Анонимный Pathfinder для публичных плейлистов — ЗАГЛУШКА v1.

    RESEARCH §3.5 называет анонимный токен основным путём полного чтения
    публичных плейлистов, но минтинг такого токена (TOTP-обмен) в v1
    сознательно НЕ реализован: метод всегда бросает UnsupportedAction с
    человеческой подсказкой, а сервис падает обратно на embed-стратегию A.
    Включение стратегии целиком — отдельный ADR после живого теста MT-03.
    """

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled

    def read_public_link(self, url: str) -> Playlist:
        raise UnsupportedAction(
            "Полное чтение публичного плейлиста Spotify без входа "
            "пока недоступно в этой версии",
            hint="Пока читаем первые треки со страницы плейлиста. "
            "Войдите в Spotify — тогда прочитаем свой плейлист целиком.",
        )

    read = read_public_link


# --- адаптер сервиса -------------------------------------------------------------------


class SpotifyMusicService(MusicService):
    """Spotify через веб-сессию (ADR-006): Pathfinder-чтение, wg-запись.

    Право free-аккаунта на запись — UNVERIFIED-live (RESEARCH §3.7):
    ``write_needs_subscription=False`` означает только «по документации
    Premium конечному пользователю не требуется»; UI до MT-01 обязан
    предупреждать «на бесплатном аккаунте запись может не заработать».
    Все формы variables/payload помечены UNVERIFIED-live у каждой операции.
    """

    name = "spotify"
    display_name_ru = "Spotify"
    display_name_en = "Spotify"

    def __init__(
        self,
        transport: Any,
        *,
        hash_provider: HashProvider | None = None,
        auth: AuthStrategy | None = None,
        anon_strategy: SpotifyAnonPublicStrategy | None = None,
        user_id: str | None = None,
    ) -> None:
        super().__init__(auth=auth)
        self.capabilities = Capabilities(
            read_library=True,
            read_public_link=True,  # embed-лимит ≤100 — в extra результата
            search=True,
            write_playlists=True,
            write_likes=True,
            write_needs_subscription=False,  # UNVERIFIED-live для free (MT-01)
            file_import_hint=False,
        )
        self._transport = transport
        self.transport = transport
        self.hash_provider = hash_provider or getattr(transport, "hash_provider", None)
        if user_id and getattr(transport, "user_id", None) is None:
            try:
                transport.user_id = user_id
            except Exception:
                pass
        self._anon_strategy = anon_strategy or SpotifyAnonPublicStrategy()
        if self.auth is None:
            self.auth = PlaywrightBrowserAuthStrategy(transport=transport)

    # -- низкоуровневые вызовы с маппингом ошибок -----------------------------------
    def _resolve_operation(self, candidates: tuple[str, ...]) -> str:
        provider = self.hash_provider
        if provider is not None:
            getter = getattr(provider, "hash_for", None) or getattr(provider, "get", None)
            if callable(getter):
                for name in candidates:
                    if getter(name):
                        return name
        return candidates[0]

    def _check_graphql_payload(self, payload: Any) -> dict:
        if isinstance(payload, Mapping):
            errors = payload.get("errors")
            if isinstance(errors, list | tuple) and errors:
                raise _error_from_graphql_errors(errors)
            status = payload.get("__httpStatus") or payload.get("httpStatus")
            if isinstance(status, int | float):
                raise map_spotify_http_error(int(status))
        return payload if isinstance(payload, dict) else {"data": payload}

    def _graphql(self, operation_name: str, variables: dict) -> dict:
        try:
            payload = self._transport.graphql(operation_name, variables)
        except SpotifyPersistedQueryError as exc:
            raise _broken_error() from exc
        except TunecrossingError:
            raise
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        return self._check_graphql_payload(payload)

    def _graphql_candidates(self, candidates: tuple[str, ...], variables: dict) -> dict:
        return self._graphql(self._resolve_operation(candidates), variables)

    def _spclient(self, method: str, path: str, payload: dict | None = None) -> dict:
        try:
            result = self._transport.spclient(method, path, payload)
        except TunecrossingError:
            raise
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        return result if isinstance(result, dict) else {"result": result}

    # -- чтение библиотеки -------------------------------------------------------------
    def _paged_tracks(
        self,
        candidates: tuple[str, ...],
        base_variables: dict,
    ) -> list[Track]:
        tracks: list[Track] = []
        offset = 0
        for _page in range(_MAX_PAGES):
            variables = dict(base_variables)
            variables["limit"] = LIBRARY_PAGE_SIZE
            variables["offset"] = offset
            payload = self._graphql_candidates(candidates, variables)
            page_tracks = extract_track_nodes(payload)
            tracks.extend(page_tracks)
            if len(page_tracks) < LIBRARY_PAGE_SIZE:
                break
            offset += LIBRARY_PAGE_SIZE
        return tracks

    def read_liked_tracks(self) -> list[Track]:
        """Лайки: fetchLibraryTracks пачками по 50 (fallback-имя — libraryV3).

        UNVERIFIED-live: форма variables; здесь ``{limit, offset,
        filter: "LIKED_TRACKS"}`` — имя/значение фильтра подтвердить живым
        тестом, защитный парсинг треков от формы не зависит.
        """
        return self._paged_tracks(
            (OP_FETCH_LIBRARY_TRACKS, OP_LIBRARY_V3),
            {"filter": "LIKED_TRACKS"},
        )

    def list_playlists(self) -> list[PlaylistRef]:
        """Свои плейлисты: libraryV3 пачками по 50 (UNVERIFIED-live variables)."""
        refs: list[PlaylistRef] = []
        seen: set[str] = set()
        offset = 0
        for _page in range(_MAX_PAGES):
            payload = self._graphql(
                self._resolve_operation((OP_LIBRARY_V3, OP_FETCH_LIBRARY_TRACKS)),
                {"limit": LIBRARY_PAGE_SIZE, "offset": offset, "types": ["PLAYLIST"]},
            )
            page_refs = parse_playlist_refs(payload)
            new_refs = [ref for ref in page_refs if ref.id not in seen]
            for ref in new_refs:
                seen.add(ref.id)
                refs.append(ref)
            if len(page_refs) < LIBRARY_PAGE_SIZE or not new_refs:
                break
            offset += LIBRARY_PAGE_SIZE
        return refs

    def read_playlist(self, ref_or_link: PlaylistRef | str) -> Playlist:
        """Свой/доступный плейлист по fetchPlaylist (UNVERIFIED-live variables)."""
        ref_name: str | None = None
        if isinstance(ref_or_link, PlaylistRef):
            playlist_id = ref_or_link.id
            ref_name = ref_or_link.name
        else:
            text = str(ref_or_link)
            playlist_id = _id_from_uri_or_id(text) or text.strip()
            if not playlist_id:
                raise ValidationError("Не указан плейлист Spotify.")
        tracks: list[Track] = []
        name: str | None = ref_name
        offset = 0
        for _page in range(_MAX_PAGES):
            payload = self._graphql(
                OP_FETCH_PLAYLIST,
                {"playlistId": playlist_id, "limit": LIBRARY_PAGE_SIZE, "offset": offset},
            )
            if name is None:
                name = _find_playlist_name(payload)
            page_tracks = extract_track_nodes(payload)
            tracks.extend(page_tracks)
            if len(page_tracks) < LIBRARY_PAGE_SIZE:
                break
            offset += LIBRARY_PAGE_SIZE
        return Playlist(
            id=playlist_id,
            name=name or "Плейлист Spotify",
            tracks=tracks,
            source="spotify",
            kind="playlist",
        )

    def read_destination_playlist(self, ref_or_link: PlaylistRef | str) -> Playlist:
        """Чтение целевого плейлиста для идемпотентности записи (§6.5)."""
        return self.read_playlist(ref_or_link)

    # -- публичная ссылка ----------------------------------------------------------------
    def read_public_link(self, url: str) -> Playlist:
        """Публичный плейлист: стратегия A — embed (≤100 треков, без URI/ISRC
        в общем случае); анонимный Pathfinder (стратегия B) — выключенный
        stub, TOTP-минтинг отложен (см. SpotifyAnonPublicStrategy)."""
        playlist_id = parse_spotify_link(url)
        anon = self._anon_strategy
        if anon is not None and getattr(anon, "enabled", False):
            return anon.read_public_link(url)
        embed_url = f"{_OPEN_BASE}/embed/playlist/{playlist_id}"
        try:
            html = self._transport.fetch_via_page(embed_url)
        except TunecrossingError:
            raise
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        playlist = parse_spotify_embed(str(html), playlist_id=playlist_id)
        if playlist.id is None:
            playlist.id = playlist_id
        return playlist

    # -- поиск ---------------------------------------------------------------------------
    def search_catalog(self, query: Track | str) -> list[Track]:
        """Каталог Spotify: searchDesktop (fallback searchTracks) по HashProvider.

        UNVERIFIED-live: форма variables ``{searchTerm, limit}``. Кандидаты
        матчатся движком по нормализованным Track; uri — в extra (source_id —
        голый трек-id).
        """
        if isinstance(query, str):
            query_track = Track(title=query, source_service="spotify")
        else:
            query_track = query
        if query_track.isrc:
            term = query_track.isrc
        else:
            parts = [*(query_track.artists or ()), query_track.title]
            term = " ".join(part for part in parts if part).strip()
        payload = self._graphql_candidates(
            (OP_SEARCH_DESKTOP, OP_SEARCH_TRACKS),
            {"searchTerm": term, "limit": SEARCH_LIMIT},
        )
        return extract_track_nodes(payload)

    # -- запись: плейлисты -----------------------------------------------------------------
    def create_playlist(self, name: str) -> str:
        """spclient-create → ОБЯЗАТЕЛЬНО rootlist_add (иначе плейлист невидим).

        Порядок: create_playlist_spclient(name) → rootlist_add(uri), внутри
        rootlist_add сначала свежее чтение baseRevision. UNVERIFIED-live:
        payload /playlist/v2/playlist и форма rootlist/changes.
        """
        transport = self._transport
        try:
            creator = getattr(transport, "create_playlist_spclient", None)
            if callable(creator):
                raw = creator(name)
            else:  # дук-транспорт без хелперов: та же последовательность по spclient
                raw = parse_created_playlist_id(
                    self._spclient("POST", "/playlist/v2/playlist", {"name": name})
                )
        except TunecrossingError:
            raise
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        playlist_id = _id_from_uri_or_id(raw) or str(raw)
        playlist_uri = (
            playlist_id if str(playlist_id).startswith("spotify:playlist:")
            else f"spotify:playlist:{playlist_id}"
        )
        try:
            adder = getattr(transport, "rootlist_add", None)
            if callable(adder):
                adder(playlist_uri)
            else:
                revision = parse_rootlist_revision(
                    self._spclient("GET", "/user/me/rootlist", None)
                )
                self._spclient(
                    "POST",
                    "/user/me/rootlist/changes",
                    {
                        "baseRevision": revision,
                        "changes": [{"action": "ADD", "uris": [playlist_uri]}],
                    },
                )
        except TunecrossingError:
            raise
        except Exception as exc:
            raise _map_transport_error(exc) from exc
        return playlist_id

    def _playlist_track_uris(self, playlist_id: str) -> set[str]:
        playlist = self.read_playlist(playlist_id)
        uris: set[str] = set()
        for track in playlist.tracks:
            uri = _track_uri(track)
            if uri:
                uris.add(uri)
        return uris

    def add_tracks_idempotent(
        self,
        playlist_id: str,
        tracks: Iterable[Track],
    ) -> None:
        """Добавить только отсутствующие; слепые ретраи запрещены (§8.2).

        Перед каждой пачкой — перечитывание целевого плейлиста. После ошибки
        вызова (возможна запись-успех при HTTP 500) — снова перечитывание, и
        повтор только по реально отсутствующим URI; если всё уже на месте —
        тихо успех. UNVERIFIED-live: variables addToPlaylist
        ``{playlistId, playlistItemUris}`` (запасной ключ — константа
        ADD_TO_PLAYLIST_FALLBACK_URI_KEY, пачки по 100).
        """
        wanted: list[str] = []
        seen: set[str] = set()
        for track in tracks:
            uri = _track_uri(track)  # type: ignore[arg-type]
            if uri and uri not in seen:
                seen.add(uri)
                wanted.append(uri)
        if not wanted:
            return
        playlist_ref = _id_from_uri_or_id(playlist_id) or str(playlist_id)
        present = self._playlist_track_uris(playlist_ref)
        missing = [uri for uri in wanted if uri not in present]
        for start in range(0, len(missing), ADD_BATCH_SIZE):
            batch = missing[start:start + ADD_BATCH_SIZE]
            self._add_batch_idempotent(playlist_ref, batch)

    def _add_batch_idempotent(self, playlist_id: str, batch: list[str]) -> None:
        pending = list(batch)
        last_error: TunecrossingError | None = None
        for _attempt in range(2):
            if not pending:
                return
            try:
                self._graphql(
                    OP_ADD_TO_PLAYLIST,
                    {"playlistId": playlist_id, ADD_TO_PLAYLIST_URI_KEY: list(pending)},
                )
                return
            except TunecrossingError as exc:
                last_error = exc
                # Перечитывание — единственный допустимый путь после ошибки:
                # запись могла успеть при упавшем ответе.
                try:
                    present = self._playlist_track_uris(playlist_id)
                except TunecrossingError:
                    raise last_error from None
                pending = [uri for uri in batch if uri not in present]
                if not pending:
                    return
                if isinstance(last_error, AuthExpiredError):
                    raise last_error from None
                # вторая попытка — только по pending (перед ней снова
                # перечитывание произойдёт при следующей ошибке)
        if pending and last_error is not None:
            raise last_error

    def add_tracks(self, playlist_id: str, tracks: Iterable[Track]) -> None:
        self.add_tracks_idempotent(playlist_id, tracks)

    # -- запись: лайки ----------------------------------------------------------------------
    def like_tracks(self, tracks: Iterable[Track]) -> None:
        """addToLibrary пачками по 40. Повторный лайк у Spotify идемпотентен
        на стороне сервиса; UNVERIFIED-live: ключ URI (LIKE_URI_KEY)."""
        uris: list[str] = []
        seen: set[str] = set()
        for track in tracks:
            uri = _track_uri(track)  # type: ignore[arg-type]
            if uri and uri not in seen:
                seen.add(uri)
                uris.append(uri)
        for start in range(0, len(uris), LIKE_BATCH_SIZE):
            batch = uris[start:start + LIKE_BATCH_SIZE]
            self._graphql(
                OP_ADD_TO_LIBRARY,
                {LIKE_URI_KEY: batch},
            )


def _error_from_graphql_errors(errors: Any) -> TunecrossingError:
    first = errors[0] if isinstance(errors, list | tuple) and errors else {}
    data = _as_dict(first) or {}
    message = str(data.get("message") or "")
    extensions = _as_dict(data.get("extensions")) or {}
    code = str(extensions.get("code") or data.get("code") or "")
    blob = f"{message} {code}".upper()
    if "PERSISTEDQUERYNOTFOUND" in blob.replace("_", "") or "PERSISTED" in blob:
        return _broken_error()
    if "UNAUTHENTICATED" in blob or "401" in blob:
        return AuthExpiredError(detail=message[:200])
    if "RATE_LIMITED" in blob or "429" in blob or "TOO MANY" in blob:
        retry = _parse_retry_after(extensions.get("retryAfter"))
        return RateLimitedError(retry_after=retry, detail=message[:200])
    return TunecrossingError(detail=message[:200] or "graphql error")


def _track_uri(track: Track | str) -> str | None:
    """spotify:track:URI трека-кандидата (extra.uri или spotify source_id)."""
    if isinstance(track, str):
        text = track.strip()
        if text.startswith("spotify:track:"):
            found = _track_id_from_uri(text)
            return f"spotify:track:{found}" if found else None
        if _PLAYLIST_ID_RE.fullmatch(text):
            return f"spotify:track:{text}"
        return None
    extra = track.extra or {}
    uri = extra.get("uri")
    if isinstance(uri, str) and uri.startswith("spotify:track:"):
        found = _track_id_from_uri(uri)
        if found:
            return f"spotify:track:{found}"
    source_id = track.source_id or extra.get("source_id")
    if isinstance(source_id, str) and source_id.startswith("spotify:track:"):
        found = _track_id_from_uri(source_id)
        if found:
            return f"spotify:track:{found}"
    if source_id and track.source_service == "spotify":
        return f"spotify:track:{source_id}"
    if source_id and isinstance(source_id, str) and _PLAYLIST_ID_RE.fullmatch(source_id):
        return f"spotify:track:{source_id}"
    return None


# --- аутентификация ---------------------------------------------------------------------


class PlaywrightBrowserAuthStrategy(AuthStrategy):
    """Вход веб-сессии Spotify: видимый браузер, официальный open.spotify.com.

    Жизненный цикл: ``login()`` открывает persistent-контекст транспорта
    (transport.ensure_started, goto open.spotify.com) и ждёт зонд входа —
    пользователь входит только на настоящем Spotify (Google/соцсети/2FA и
    капча — в реальном браузере). Транспорт владеет браузером, пока сессия
    жива: ``restore()`` переоткрывает видимый контекст кратко и оставляет
    страницу транспорта открытой для вызовов. ``logout()`` закрывает
    транспорт, но профиль НЕ удаляет (полный wipe — действие приложения).
    Имя аккаунта — profileAttributes, если отдаёт; иначе ``"Spotify"``.
    """

    strategy_id = "spotify.web_session"

    def __init__(
        self,
        transport: Any = None,
        *,
        profile_dir: Any = None,
        page_probe: Any = None,
        account_name: str | None = None,
        poll_interval_s: float = 0.5,
    ) -> None:
        self._transport = transport
        self._profile_dir = profile_dir
        self._page_probe = page_probe
        self._display_name = account_name
        self._signed_in = False
        self._poll_interval_s = poll_interval_s
        if self._transport is None and profile_dir is not None:
            self._transport = PlaywrightSpotifyTransport(profile_dir)

    # -- зонд ---------------------------------------------------------------------
    def _probe_now(self) -> bool:
        transport = self._transport
        if transport is None:
            return False
        try:
            if callable(self._page_probe):
                return bool(self._page_probe())
            probe = getattr(transport, "probe_logged_in", None)
            if callable(probe):
                return bool(probe())
            page = getattr(transport, "_page", None) or getattr(transport, "page", None)
            if page is not None and callable(getattr(page, "evaluate", None)):
                result = page.evaluate(_PROBE_JS)
                if isinstance(result, Mapping):
                    return bool(result.get("userWidget")) or looks_logged_in(
                        str(result.get("text") or "")
                    )
                return looks_logged_in(str(result or ""))
            flag = getattr(transport, "logged_in", None)
            if flag is None:
                flag = getattr(transport, "is_logged_in", None)
            return bool(flag() if callable(flag) else flag)
        except Exception:
            return False

    def _wait_for_login(self, timeout_s: float) -> bool:
        deadline = time.monotonic() + max(timeout_s, 0.0)
        while True:
            if self._probe_now():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(min(self._poll_interval_s, max(deadline - time.monotonic(), 0.0)))

    def _ensure_transport_started(self, headless: bool = False) -> None:
        transport = self._transport
        if transport is None:
            return
        for name in ("ensure_started", "start", "launch"):
            method = getattr(transport, name, None)
            if callable(method):
                try:
                    method(headless=headless)
                except TypeError:
                    method()
                return

    def _fetch_account_name(self) -> str:
        transport = self._transport
        if transport is not None:
            graphql = getattr(transport, "graphql", None)
            if callable(graphql):
                try:
                    payload = graphql(OP_PROFILE_ATTRIBUTES, {})
                except Exception:
                    payload = None
                if isinstance(payload, Mapping):
                    for obj in _walk(payload):
                        data = _as_dict(obj)
                        if data is None:
                            continue
                        for key in ("displayName", "display_name", "name"):
                            value = data.get(key)
                            if isinstance(value, str) and value.strip():
                                return value.strip()
        return "Spotify"

    # -- AuthStrategy -----------------------------------------------------------------
    def login(self, timeout_s: float = 300.0) -> str | None:
        """Открыть видимый браузер; ждать входа пользователя на open.spotify.com."""
        self._ensure_transport_started()
        if self._wait_for_login(timeout_s):
            self._signed_in = True
            self._display_name = self._fetch_account_name()
            return self._display_name
        self._signed_in = False
        return None

    def restore(self) -> bool:
        """Тихая headless-проба сохранённой сессии; окно не всплывает."""
        try:
            self._ensure_transport_started(headless=True)
        except Exception:
            self._signed_in = False
            return False
        if self._wait_for_login(0.0):
            self._signed_in = True
            if not self._display_name:
                self._display_name = self._fetch_account_name()
            return True
        self._signed_in = False
        return False

    def logout(self) -> None:
        """Закрыть транспорт. Профиль на диске не удаляем (wipe — у приложения)."""
        transport = self._transport
        if transport is not None:
            for name in ("close", "stop"):
                method = getattr(transport, name, None)
                if callable(method):
                    try:
                        method()
                    except Exception:
                        pass
                    break
        self._signed_in = False
        self._display_name = None

    @property
    def is_signed_in(self) -> bool:
        if self._transport is None:
            return False
        return self._probe_now()

    @property
    def display_name(self) -> str | None:
        return self._display_name if self._signed_in or self._display_name else None


#: Канонический идентификатор стратегии из ARCHITECTURE §7.2 (spotify.web_session).
SpotifyAuthStrategy = PlaywrightBrowserAuthStrategy
