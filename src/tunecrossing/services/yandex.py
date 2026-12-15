"""Адаптер Яндекс Музыки: тонкий REST-клиент, Implicit Flow и MusicService.

Авторизация — только Implicit Flow (ADR-004): видимый установленный браузер,
перехват фрагмента ``#access_token=`` после редиректа на страницы Яндекса,
токен хранится в OS keyring. Никакого секрета приложения, Device Flow,
password grant и refresh в коде нет по построению; ``PUBLIC_CLIENT_ID`` —
публичный идентификатор официального приложения, а не секрет.

Формы запросов сверены с OpenAPI библиотеки (ym.marshal.dev, декабрь 2026)
и её исходниками: вставка трека идёт через
``POST /users/{uid}/playlists/{kind}/change`` с JSON-``diff``
(``[{"op": "insert", "at": N, "tracks": [{"id": ..., "albumId": ...}]}]``),
отдельного эндпойнта insert-track в OpenAPI нет. Лайки — ``add-multiple``
с полем ``track-ids``, метаданные пачкой — ``POST /tracks`` с ``track-ids``.

UNVERIFIED (живые тесты автора, RESEARCH §10.2):
- право бесплатного аккаунта на запись (создание плейлистов, лайки);
- фактический срок жизни implicit-токена (~год по RESEARCH, без обещаний);
- поведение живого insert/change на реальном аккаунте.
"""

from __future__ import annotations

import json
import logging
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse

import httpx

from tunecrossing.core.errors import (
    AuthExpiredError,
    BrowserMissingError,
    GeoBlockedError,
    RateLimitedError,
    ServiceNotFoundError,
    TransientNetworkError,
    TunecrossingError,
    ValidationError,
)
from tunecrossing.core.models import Playlist, PlaylistRef, Track
from tunecrossing.services.base import AuthStrategy, Capabilities, MusicService

logger = logging.getLogger(__name__)

BASE_URL = "https://api.music.yandex.net"

#: Публичный идентификатор официального приложения Яндекс Музыки.
#: Это публичное значение из открытого OAuth-URL, секретом оно не является.
PUBLIC_CLIENT_ID = "23cabbbdc6cd418abb4b39c32c41195d"

KEYRING_SERVICE = "tunecrossing"
KEYRING_USERNAME = "yandex"
KEYRING_EXPIRES_USERNAME = "yandex_expires_at"

_YANDEX_HOSTS = {"music.yandex.ru", "next.music.yandex.ru"}
_TRACKS_BATCH = 100


# --- чистые парсеры -----------------------------------------------------------


def parse_implicit_redirect(url: str) -> tuple[str, int | None] | None:
    """Извлечь ``(access_token, expires_in)`` из URL редиректа Implicit Flow.

    Токен лежит во фрагменте (``#access_token=...&expires_in=...``) и на
    сервер не отправляется — разбор только строки URL. ``expires_in``
    отсутствует или не числовой → ``None``. Нет токена → ``None`` целиком.
    """
    if not url:
        return None
    parsed = urlparse(url)
    params = parse_qs(parsed.fragment)
    if "access_token" not in params:
        params = parse_qs(parsed.query)
    tokens = params.get("access_token") or []
    token = tokens[0] if tokens else ""
    if not token:
        return None
    expires_in: int | None = None
    raw_expires = (params.get("expires_in") or [None])[0]
    if raw_expires is not None:
        try:
            expires_in = int(raw_expires)
        except (TypeError, ValueError):
            expires_in = None
    return token, expires_in


@dataclass(frozen=True)
class LinkRef:
    """Разобранная ссылка на плейлист Яндекса (чистый результат парсинга)."""

    uuid: str | None = None
    user: str | None = None
    kind: str | None = None

    @property
    def form(self) -> str:
        return "uuid" if self.uuid else "kind"

    @property
    def user_is_numeric_uid(self) -> bool:
        return bool(self.user and self.user.isdigit())


def parse_yandex_link(url: str) -> LinkRef | None:
    """Распознать ссылку Яндекс Музыки; мусор и чужие домены → ``None``.

    Поддерживаемые формы:
    - ``music.yandex.ru/users/<user>/playlists/<kind>`` (user — числовой uid
      или имя пользователя, сохраняется как есть);
    - ``music.yandex.ru/playlists/<uuid>``;
    - ``next.music.yandex.ru/playlists/<uuid>``.
    """
    if not url or not isinstance(url, str):
        return None
    candidate = url.strip()
    if "://" not in candidate:
        candidate = "//" + candidate
    parsed = urlparse(candidate)
    if parsed.netloc not in _YANDEX_HOSTS:
        return None
    segments = [seg for seg in parsed.path.split("/") if seg]
    if len(segments) >= 2 and segments[0] == "playlists":
        return LinkRef(uuid=segments[1])
    if len(segments) >= 4 and segments[0] == "users" and segments[2] == "playlists":
        return LinkRef(user=segments[1], kind=segments[3])
    return None


def _first_album(data: dict[str, Any]) -> tuple[str | None, Any]:
    albums = data.get("albums")
    if isinstance(albums, list) and albums:
        first = albums[0]
        if isinstance(first, dict):
            title = first.get("title") or first.get("name")
            return (str(title) if title else None), first.get("id")
        return str(first), None
    return None, None


def parse_track_json(data: Any) -> Track:
    """Нормализовать JSON трека Яндекса (или TrackShort-обёртку) в ``Track``.

    Дефенсивно: отсутствующие поля → ``None``/пустые значения, падать нельзя.
    Обёртка вида ``{"id": ..., "albumId": ..., "track": {...}}`` разворачивается,
    внешний ``albumId`` подхватывается, если у вложенного трека альбома нет.
    ``source_id`` — ``"track:album"`` при наличии альбома, иначе ``"track"``;
    сырые ``track_id``/``album_id`` сохраняются в ``extra`` для вставки.
    """
    if not isinstance(data, dict):
        raise ValidationError("Не удалось прочитать данные трека Яндекс Музыки.")
    inner: dict[str, Any] = data
    outer_album_id: Any = None
    nested = data.get("track")
    if isinstance(nested, dict):
        inner = nested
        outer_album_id = data.get("albumId") or data.get("album_id")
    album_title, album_id = _first_album(inner)
    if album_id is None:
        album_id = outer_album_id if outer_album_id is not None else inner.get("albumId")
    track_id = inner.get("id", data.get("id"))
    artists: tuple[str, ...] = ()
    raw_artists = inner.get("artists")
    if isinstance(raw_artists, list):
        names: list[str] = []
        for artist in raw_artists:
            if isinstance(artist, dict):
                name = artist.get("name")
            else:
                name = artist
            if name:
                names.append(str(name))
        artists = tuple(names)
    duration = inner.get("durationMs")
    duration_ms = int(duration) if isinstance(duration, int | float) else None
    if track_id is None:
        source_id: str | None = None
    elif album_id is not None:
        source_id = f"{track_id}:{album_id}"
    else:
        source_id = str(track_id)
    extra: dict[str, Any] = {}
    if track_id is not None:
        extra["track_id"] = track_id
    if album_id is not None:
        extra["album_id"] = album_id
    return Track(
        title=str(inner.get("title") or ""),
        artists=artists,
        album=album_title,
        duration_ms=duration_ms,
        isrc=inner.get("isrc"),
        source_service="yandex",
        source_id=source_id,
        extra=extra,
    )


def _account_fields(status_result: Any) -> tuple[str | None, str | None]:
    """``(uid, отображаемое имя)`` из результата ``/account/status``."""
    if not isinstance(status_result, dict):
        return None, None
    account = status_result.get("account")
    if not isinstance(account, dict):
        account = status_result
    uid = account.get("uid") or account.get("id")
    name = (
        account.get("displayName")
        or account.get("fullName")
        or account.get("login")
        or account.get("firstName")
    )
    return (str(uid) if uid is not None else None, str(name) if name else None)


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


# --- REST-клиент --------------------------------------------------------------


class YandexRestClient:
    """Тонкий синхронный клиент ``api.music.yandex.net`` (10 операций §5.2).

    Транспорт инжектируется (``transport=httpx.MockTransport(...)`` в тестах);
    по умолчанию — ``httpx.Client`` с таймаутом 30 с. Без токена клиент ходит
    анонимно: публичные чтения плейлистов токена не требуют. Ответы
    разворачиваются из конверта ``{"result": ...}``; поля могут отсутствовать
    (дефенсивный парсинг — сервис обязан не падать на полупустом JSON).
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        http_client: httpx.Client | None = None,
        timeout: float = 30.0,
        uid: str | int | None = None,
        base_url: str = BASE_URL,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token: str | None = token or None
        self._uid: str | None = str(uid) if uid is not None else None
        self._owns_client = http_client is None
        if http_client is not None:
            self._http = http_client
        elif transport is not None:
            self._http = httpx.Client(base_url=base_url, transport=transport, timeout=timeout)
        else:
            self._http = httpx.Client(base_url=base_url, timeout=timeout)

    # -- служебное ---------------------------------------------------------------
    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    @property
    def token(self) -> str | None:
        return self._token

    def set_token(self, token: str | None) -> None:
        self._token = token or None

    def clear_token(self) -> None:
        self._token = None

    @property
    def uid(self) -> str | None:
        return self._uid

    def _url(self, path: str) -> str:
        return f"{self._base_url}/{path.lstrip('/')}"

    def _raise_for_status(self, response: httpx.Response, *, public: bool) -> None:
        status = response.status_code
        detail = f"HTTP {status}"
        if status in (401, 403):
            if public:
                raise ServiceNotFoundError(detail=detail)
            raise AuthExpiredError(detail=detail)
        if status == 451:
            raise GeoBlockedError(detail=detail)
        if status == 429:
            raise RateLimitedError(detail=detail, retry_after=_retry_after(response))
        if status == 404:
            raise ServiceNotFoundError(detail=detail)
        if status >= 500:
            raise TransientNetworkError(detail=detail)
        raise TunecrossingError(code="validation", detail=detail)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        use_auth: bool = True,
    ) -> Any:
        headers = {"Accept-Language": "ru"}
        if use_auth and self._token:
            headers["Authorization"] = f"OAuth {self._token}"
        try:
            response = self._http.request(
                method, self._url(path), params=params, data=data, headers=headers
            )
        except httpx.HTTPError as exc:
            raise TransientNetworkError(detail=type(exc).__name__) from exc
        if response.status_code >= 400:
            self._raise_for_status(response, public=not use_auth)
        try:
            payload: Any = response.json()
        except ValueError as exc:
            raise TunecrossingError(
                "Сервис вернул ответ, который не удалось прочитать.",
                detail=f"invalid JSON from {path}",
            ) from exc
        if isinstance(payload, dict) and "result" in payload:
            return payload["result"]
        return payload

    def _resolve_uid(self, uid: str | int | None = None) -> str:
        if uid is not None:
            return str(uid)
        if self._uid is not None:
            return self._uid
        status = self.get_account_status()
        resolved, _name = _account_fields(status)
        if resolved is None:
            raise TunecrossingError(
                "Сервис не сообщил идентификатор аккаунта. Попробуйте войти ещё раз.",
                detail="account uid missing in /account/status",
            )
        self._uid = resolved
        return resolved

    # -- аккаунт -------------------------------------------------------------------
    def get_account_status(self) -> Any:
        """GET /account/status → сырой результат (dict со статусом аккаунта)."""
        return self._request("GET", "/account/status")

    # -- плейлисты -------------------------------------------------------------------
    def list_playlists(self, uid: str | int | None = None) -> Any:
        """GET /users/{uid}/playlists/list → список dict плейлистов."""
        resolved = self._resolve_uid(uid)
        return self._request("GET", f"/users/{resolved}/playlists/list")

    def get_playlist_by_kind(
        self, kind: str | int, uid: str | int | None = None, *, public: bool = False
    ) -> Any:
        """GET /users/{uid}/playlists/{kind} → dict плейлиста."""
        resolved = self._resolve_uid(uid)
        return self._request(
            "GET", f"/users/{resolved}/playlists/{kind}", use_auth=not public
        )

    def get_playlist_by_uuid(self, uuid: str, *, use_auth: bool = False) -> Any:
        """GET /playlist/{uuid} → dict плейлиста; по умолчанию без токена."""
        return self._request("GET", f"/playlist/{uuid}", use_auth=use_auth)

    def get_playlist(
        self, kind_or_uuid: str | int, uid: str | int | None = None, *, public: bool = False
    ) -> Any:
        """Чтение плейлиста: числовой kind → по владельцу, иначе по UUID."""
        if str(kind_or_uuid).isdigit():
            return self.get_playlist_by_kind(kind_or_uuid, uid, public=public)
        return self.get_playlist_by_uuid(str(kind_or_uuid))

    def create_playlist(
        self, title: str, uid: str | int | None = None, visibility: str = "public"
    ) -> Any:
        """POST /users/{uid}/playlists/create {title, visibility} → dict плейлиста."""
        resolved = self._resolve_uid(uid)
        return self._request(
            "POST",
            f"/users/{resolved}/playlists/create",
            data={"title": title, "visibility": visibility},
        )

    def insert_track(
        self,
        kind: str | int,
        track_id: str | int,
        album_id: str | int,
        *,
        at: int = 0,
        revision: int = 1,
        uid: str | int | None = None,
    ) -> Any:
        """Вставить один трек: POST .../playlists/{kind}/change с diff.

        Сверено с OpenAPI ym.marshal.dev и исходником библиотеки: отдельного
        insert-track эндпойнта нет — библиотека строит
        ``diff = [{"op": "insert", "at": at, "tracks": [{"id": track_id,
        "albumId": album_id}]}]`` и шлёт форму ``{kind, revision, diff}``
        на ``/users/{uid}/playlists/{kind}/change``. Возвращает dict плейлиста
        (свежий ``revision``). Живое поведение на free-аккаунте UNVERIFIED.
        """
        resolved = self._resolve_uid(uid)
        diff = json.dumps(
            [{"op": "insert", "at": int(at),
              "tracks": [{"id": track_id, "albumId": album_id}]}],
            ensure_ascii=False,
        )
        return self._request(
            "POST",
            f"/users/{resolved}/playlists/{kind}/change",
            data={"kind": str(kind), "revision": str(revision), "diff": diff},
        )

    # -- лайки и каталог ---------------------------------------------------------------
    def get_liked_tracks(self, uid: str | int | None = None) -> Any:
        """GET /users/{uid}/likes/tracks → TracksList ``{tracks, revision}``."""
        resolved = self._resolve_uid(uid)
        return self._request("GET", f"/users/{resolved}/likes/tracks")

    def like_tracks(self, track_ids: Sequence[str | int], uid: str | int | None = None) -> Any:
        """POST /users/{uid}/likes/tracks/add-multiple {track-ids}, пачки по 100.

        Сверено с OpenAPI: эндпойнт именно ``add-multiple``, поле ``track-ids``
        (строка через запятую). Возвращает результат последней пачки.
        """
        resolved = self._resolve_uid(uid)
        ids = [str(t) for t in track_ids]
        result: Any = None
        for start in range(0, len(ids), _TRACKS_BATCH):
            chunk = ids[start:start + _TRACKS_BATCH]
            result = self._request(
                "POST",
                f"/users/{resolved}/likes/tracks/add-multiple",
                data={"track-ids": ",".join(chunk)},
            )
        return result

    def search_tracks(self, text: str, search_type: str = "track") -> Any:
        """GET /search?text=&type=track → сырой результат поиска."""
        return self._request("GET", "/search", params={"text": text, "type": search_type})

    def tracks_by_ids(self, track_ids: Sequence[str | int]) -> list[dict[str, Any]]:
        """POST /tracks {track-ids, with-positions}, пачки по 100 → list[dict].

        Сверено с OpenAPI и библиотекой: метаданные пачкой идут POST-формой,
        а не GET (GET-вариант из черновика задания в OpenAPI отсутствует).
        Пустой список → пустой результат без сети.
        """
        ids = [str(t) for t in track_ids]
        found: list[dict[str, Any]] = []
        for start in range(0, len(ids), _TRACKS_BATCH):
            chunk = ids[start:start + _TRACKS_BATCH]
            result = self._request(
                "POST",
                "/tracks",
                data={"track-ids": ",".join(chunk), "with-positions": "True"},
            )
            if isinstance(result, list):
                found.extend(item for item in result if isinstance(item, dict))
        return found


# --- хранение токена --------------------------------------------------------


@dataclass(frozen=True)
class StoredToken:
    token: str
    expires_at: float | None = None


class TokenStore(Protocol):
    """Инжектируемое хранилище токена (по умолчанию — OS keyring)."""

    def load(self) -> StoredToken | None: ...

    def save(self, token: str, expires_at: float | None = None) -> None: ...

    def delete(self) -> None: ...


class InMemoryTokenStore:
    """Хранилище в памяти: для тестов и явных in-memory сценариев."""

    def __init__(self) -> None:
        self._stored: StoredToken | None = None

    def load(self) -> StoredToken | None:
        return self._stored

    def save(self, token: str, expires_at: float | None = None) -> None:
        self._stored = StoredToken(token=token, expires_at=expires_at)

    def delete(self) -> None:
        self._stored = None


def _keyring_module() -> Any:
    try:
        import keyring
    except ImportError as exc:
        raise TunecrossingError(
            "Хранилище паролей ОС недоступно — не удалось сохранить вход.",
            hint="Установите компонент хранилища паролей ОС и попробуйте ещё раз.",
        ) from exc
    return keyring


class KeyringTokenStore:
    """Токен и срок — только OS keyring (сервис ``tunecrossing``, юзер ``yandex``).

    Fail-closed: недоступный keyring — человеческая ошибка, plaintext-фолбэка
    в файл нет (ADR-012). Конструктор keyring не трогает.
    """

    def __init__(
        self, service: str = KEYRING_SERVICE, username: str = KEYRING_USERNAME
    ) -> None:
        self._service = service
        self._username = username
        self._expires_username = KEYRING_EXPIRES_USERNAME

    def load(self) -> StoredToken | None:
        keyring = _keyring_module()
        token = keyring.get_password(self._service, self._username)
        if not token:
            return None
        raw_expiry = keyring.get_password(self._service, self._expires_username)
        expires_at: float | None = None
        if raw_expiry:
            try:
                expires_at = float(raw_expiry)
            except ValueError:
                expires_at = None
        return StoredToken(token=str(token), expires_at=expires_at)

    def save(self, token: str, expires_at: float | None = None) -> None:
        keyring = _keyring_module()
        keyring.set_password(self._service, self._username, token)
        if expires_at is not None:
            keyring.set_password(
                self._service, self._expires_username, str(expires_at)
            )
        else:
            try:
                keyring.delete_password(self._service, self._expires_username)
            except Exception:
                pass

    def delete(self) -> None:
        keyring = _keyring_module()
        for username in (self._username, self._expires_username):
            try:
                keyring.delete_password(self._service, username)
            except Exception:
                pass


# --- стратегия входа ----------------------------------------------------------


def build_authorize_url() -> str:
    """URL Implicit Flow: вход только на страницах Яндекса (ADR-004)."""
    return (
        "https://oauth.yandex.ru/authorize?response_type=token"
        f"&client_id={PUBLIC_CLIENT_ID}&display=page"
    )


class YandexAuthStrategy(AuthStrategy):
    """Implicit Flow only (ADR-004): перехват ``#access_token``, без refresh.

    ``token_provider`` — инжекция для тестов: ``() -> (token, expires_in)``
    (или строка URL редиректа / сам токен). Без него вход идёт настоящим
    видимым браузером (Playwright лениво, только установленный Edge/Chrome).
    ``verifier`` — ``token -> имя аккаунта``; по умолчанию дёшево ходит в
    ``/account/status``. refresh нет: истёкший токен = повторный логин.
    """

    def __init__(
        self,
        store: TokenStore | None = None,
        *,
        token_provider: Callable[[], Any] | None = None,
        verifier: Callable[[str], str | None] | None = None,
        profile_dir: str | Path | None = None,
        login_timeout: float = 300.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._store: TokenStore = store if store is not None else KeyringTokenStore()
        self._token_provider = token_provider
        self._verifier = verifier
        self._profile_dir = (
            Path(profile_dir)
            if profile_dir is not None
            else Path(tempfile.gettempdir()) / "tunecrossing" / "yandex-profile"
        )
        self._login_timeout = float(login_timeout)
        self._clock = clock
        self._token: str | None = None
        self._account_name: str | None = None
        self._expires_at: float | None = None

    # -- внутреннее ---------------------------------------------------------------
    def _clear(self) -> None:
        self._token = None
        self._account_name = None
        self._expires_at = None

    def _is_expired(self, expires_at: float | None) -> bool:
        return expires_at is not None and self._clock() >= expires_at

    def _verify(self, token: str) -> str | None:
        if self._verifier is not None:
            return self._verifier(token)
        client = YandexRestClient(token=token)
        status = client.get_account_status()
        _uid, name = _account_fields(status)
        return name

    def _finish_login(self, token: str, expires_in: int | None) -> str | None:
        expires_at = self._clock() + expires_in if expires_in else None
        try:
            name = self._verify(token)
        except AuthExpiredError:
            self._clear()
            raise
        self._store.save(token, expires_at)
        self._token = token
        self._expires_at = expires_at
        self._account_name = name
        return name

    def _provider_pair(self) -> tuple[str, int | None] | None:
        assert self._token_provider is not None
        result = self._token_provider()
        if result is None:
            return None
        if isinstance(result, str):
            parsed = parse_implicit_redirect(result)
            return parsed if parsed is not None else (result, None)
        token, expires_in = result
        return str(token), (int(expires_in) if expires_in is not None else None)

    def _playwright_login(self) -> tuple[str, int | None]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserMissingError(
                "Для входа нужен установленный браузер Edge или Chrome.",
                hint="Установите Edge или Chrome и попробуйте ещё раз.",
            ) from exc
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        authorize_url = build_authorize_url()
        last_error: Exception | None = None
        with sync_playwright() as pw:
            for channel in ("msedge", "chrome"):
                try:
                    context = pw.chromium.launch_persistent_context(
                        user_data_dir=str(self._profile_dir),
                        channel=channel,
                        headless=False,
                    )
                except Exception as exc:  # канал не установлен — следующий
                    last_error = exc
                    continue
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    seen_urls: list[str] = []

                    def _on_navigated(frame: Any, _seen: list[str] = seen_urls) -> None:
                        try:
                            _seen.append(frame.url)
                        except Exception:
                            pass

                    page.on("framenavigated", _on_navigated)
                    page.goto(authorize_url)
                    deadline = time.monotonic() + self._login_timeout
                    while time.monotonic() < deadline:
                        for candidate in [page.url, *seen_urls]:
                            parsed = parse_implicit_redirect(candidate)
                            if parsed is not None:
                                return parsed
                        page.wait_for_timeout(500)
                    raise TunecrossingError(
                        "Вход в окне браузера не завершился вовремя. "
                        "Попробуйте ещё раз и завершите вход на странице Яндекса.",
                    )
                finally:
                    context.close()
        raise BrowserMissingError(
            detail=f"no installed Edge/Chrome channel: {type(last_error).__name__}"
        )

    # -- AuthStrategy ---------------------------------------------------------------
    def login(self) -> str | None:
        """Войти Implicit Flow; вернуть имя аккаунта или None (отмена провайдера)."""
        if self._token_provider is not None:
            pair = self._provider_pair()
            if pair is None:
                self._clear()
                return None
            token, expires_in = pair
        else:
            token, expires_in = self._playwright_login()
        if not token:
            self._clear()
            return None
        return self._finish_login(token, expires_in)

    def restore(self) -> bool:
        """Загрузить токен из хранилища и проверить ``/account/status``."""
        stored = self._store.load()
        if stored is None or not stored.token:
            self._clear()
            return False
        if self._is_expired(stored.expires_at):
            self._store.delete()
            self._clear()
            return False
        try:
            name = self._verify(stored.token)
        except AuthExpiredError:
            self._store.delete()
            self._clear()
            return False
        self._token = stored.token
        self._expires_at = stored.expires_at
        self._account_name = name
        return True

    def logout(self) -> None:
        try:
            self._store.delete()
        except Exception:
            pass
        self._clear()

    @property
    def is_signed_in(self) -> bool:
        return self._token is not None and not self._is_expired(self._expires_at)

    @property
    def display_name(self) -> str | None:
        return self._account_name if self.is_signed_in else None

    def current_token(self) -> str | None:
        """Живой токен для адаптера; истёкший → None (нужен повторный вход)."""
        return self._token if self.is_signed_in else None


# --- адаптер сервиса ----------------------------------------------------------


class YandexMusicService(MusicService):
    """Адаптер Яндекс Музыки поверх тонкого REST-клиента (ARCHITECTURE §8.1).

    Возможности: чтение библиотеки и публичных ссылок без токена, поиск,
    создание плейлистов, лайки. Право free-аккаунта на запись и срок жизни
    токена — UNVERIFIED до живого теста MT-08, в UI не обещаются.
    """

    name = "yandex"
    display_name_ru = "Яндекс Музыка"
    display_name_en = "Yandex Music"

    def __init__(
        self,
        *,
        client: YandexRestClient | None = None,
        auth: YandexAuthStrategy | None = None,
        transport: httpx.BaseTransport | None = None,
        token: str | None = None,
    ) -> None:
        super().__init__(auth=auth if auth is not None else YandexAuthStrategy())
        self.capabilities = Capabilities(
            read_library=True,
            read_public_link=True,
            search=True,
            write_playlists=True,
            write_likes=True,
            write_needs_subscription=False,
            file_import_hint=False,
        )
        if client is not None:
            self.client = client
        else:
            initial_token = token
            if initial_token is None and isinstance(self.auth, YandexAuthStrategy):
                initial_token = self.auth.current_token()
            self.client = YandexRestClient(token=initial_token, transport=transport)

    # -- токен/клиент ---------------------------------------------------------------
    def _sync_token(self) -> None:
        if isinstance(self.auth, YandexAuthStrategy):
            current = self.auth.current_token()
            if current is not None and current != self.client.token:
                self.client.set_token(current)

    def _enrich_short_tracks(self, items: list[Any]) -> list[Track]:
        """TrackShort-список → Track; голые id добираются пачкой /tracks."""
        tracks: list[Track] = []
        missing_positions: list[int] = []
        missing_ids: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            track = parse_track_json(item)
            is_full = bool(
                isinstance(item.get("track"), dict) and item["track"].get("title")
            ) or bool(item.get("title"))
            tracks.append(track)
            if not is_full:
                raw_id = item.get("id")
                if raw_id is not None:
                    missing_positions.append(len(tracks) - 1)
                    missing_ids.append(str(raw_id))
        if missing_ids:
            fetched = self.client.tracks_by_ids(missing_ids)
            by_id: dict[str, Track] = {}
            for raw in fetched:
                parsed = parse_track_json(raw)
                raw_id = raw.get("id")
                if raw_id is not None:
                    by_id[str(raw_id)] = parsed
            for position, raw_id in zip(missing_positions, missing_ids, strict=True):
                replacement = by_id.get(raw_id)
                if replacement is not None:
                    tracks[position] = replacement
        return tracks

    @staticmethod
    def _short_items(payload: Any) -> list[Any]:
        if isinstance(payload, dict):
            tracks = payload.get("tracks")
            if isinstance(tracks, list):
                return tracks
            if isinstance(tracks, dict):
                results = tracks.get("results") or tracks.get("items")
                return results if isinstance(results, list) else []
        return payload if isinstance(payload, list) else []

    def _playlist_from_payload(self, payload: Any, fallback_id: str) -> Playlist:
        if not isinstance(payload, dict):
            raise ServiceNotFoundError(
                "Не получилось прочитать плейлист Яндекс Музыки.",
                detail="playlist payload is not an object",
            )
        kind_value = payload.get("kind")
        playlist_id = str(kind_value) if kind_value is not None else fallback_id
        title = str(payload.get("title") or fallback_id)
        owner_raw = payload.get("owner")
        owner: str | None = None
        if isinstance(owner_raw, dict):
            owner_value = owner_raw.get("login") or owner_raw.get("uid")
            owner = str(owner_value) if owner_value is not None else None
        return Playlist(
            id=playlist_id,
            name=title,
            tracks=self._enrich_short_tracks(self._short_items(payload)),
            owner=owner,
            source="yandex",
            kind="playlist",
        )

    def _read_link_ref(self, link: LinkRef) -> Playlist:
        """Чтение по разобранной ссылке. Username-форма без uid — честная ошибка.

        Tokenless поддерживаются: UUID-форма (``/playlist/{uuid}``) и форма
        ``users/<числовой uid>/playlists/<kind>``. Форма с именем пользователя
        требует uid, а эндпойнта резолва username→uid в OpenAPI нет, поэтому
        при нечисловом user сразу человеческая ошибка (ограничение зафиксировано,
        а не маскируется под «плейлист закрыт»).
        """
        if link.uuid:
            payload = self.client.get_playlist_by_uuid(link.uuid)
            return self._playlist_from_payload(payload, fallback_id=link.uuid)
        if link.kind is not None and link.user_is_numeric_uid:
            payload = self.client.get_playlist_by_kind(
                link.kind, uid=link.user, public=True
            )
            return self._playlist_from_payload(payload, fallback_id=link.kind)
        raise ValidationError(
            "Ссылка с именем пользователя пока не поддерживается: "
            "нужен числовой id владельца или ссылка вида /playlists/<uuid>.",
            hint="Откройте ссылку в браузере и скопируйте адрес с числовым id "
            "или с идентификатором после /playlists/.",
        )

    # -- чтение -------------------------------------------------------------------
    def read_liked_tracks(self) -> list[Track]:
        self._sync_token()
        payload = self.client.get_liked_tracks()
        return self._enrich_short_tracks(self._short_items(payload))

    def list_playlists(self) -> list[PlaylistRef]:
        self._sync_token()
        payload = self.client.list_playlists()
        items = payload if isinstance(payload, list) else []
        refs: list[PlaylistRef] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            kind_value = item.get("kind")
            if kind_value is None:
                continue
            count_raw = item.get("trackCount")
            refs.append(
                PlaylistRef(
                    id=str(kind_value),
                    name=str(item.get("title") or ""),
                    track_count=int(count_raw) if isinstance(count_raw, int | float) else 0,
                )
            )
        return refs

    def read_playlist(self, ref_or_link: PlaylistRef | str) -> Playlist:
        self._sync_token()
        if isinstance(ref_or_link, PlaylistRef):
            payload = self.client.get_playlist_by_kind(ref_or_link.id)
            return self._playlist_from_payload(payload, fallback_id=ref_or_link.id)
        link = parse_yandex_link(str(ref_or_link))
        if link is not None:
            return self._read_link_ref(link)
        candidate = str(ref_or_link).strip()
        if candidate.isdigit():
            payload = self.client.get_playlist_by_kind(candidate)
            return self._playlist_from_payload(payload, fallback_id=candidate)
        raise ValidationError(
            "Не получилось распознать плейлист Яндекс Музыки. "
            "Проверьте ссылку или идентификатор.",
        )

    def read_public_link(self, url: str) -> Playlist:
        link = parse_yandex_link(url)
        if link is None:
            raise ValidationError(
                "Не получилось распознать ссылку Яндекс Музыки. "
                "Нужна ссылка music.yandex.ru с плейлистом.",
            )
        return self._read_link_ref(link)

    # -- поиск ---------------------------------------------------------------------
    def search_catalog(self, query: Track) -> list[Track]:
        self._sync_token()
        text = " ".join([*query.artists, query.title]).strip()
        if not text and query.isrc:
            text = query.isrc
        payload = self.client.search_tracks(text)
        results: list[Any] = []
        if isinstance(payload, dict):
            tracks_node = payload.get("tracks")
            if isinstance(tracks_node, list):
                results = tracks_node
            elif isinstance(tracks_node, dict):
                inner = tracks_node.get("results") or tracks_node.get("items") or []
                results = inner if isinstance(inner, list) else []
            elif isinstance(payload.get("results"), list):
                results = payload["results"]
        elif isinstance(payload, list):
            results = payload
        return [parse_track_json(item) for item in results if isinstance(item, dict)]

    # -- запись --------------------------------------------------------------------
    def create_playlist(self, name: str) -> str:
        self._sync_token()
        payload = self.client.create_playlist(name)
        kind_value = payload.get("kind") if isinstance(payload, dict) else None
        if kind_value is None:
            raise TunecrossingError(
                "Сервис не вернул идентификатор созданного плейлиста.",
                detail="kind missing in create response",
            )
        return str(kind_value)

    @staticmethod
    def _track_and_album_ids(track: Track) -> tuple[Any, Any]:
        track_id = track.extra.get("track_id")
        album_id = track.extra.get("album_id")
        if (track_id is None or album_id is None) and track.source_id:
            parts = str(track.source_id).split(":", 1)
            if track_id is None:
                track_id = parts[0]
            if album_id is None and len(parts) == 2:
                album_id = parts[1]
        return track_id, album_id

    def add_tracks(self, playlist_id: str, tracks: Iterable[Track]) -> None:
        """Вставка по одному треку с revision плейлиста (diff-change).

        Частичный успех: валидные треки добавляются по порядку, затем бросается
        человеческая ошибка про первый трек без альбома (уже добавленное не
        откатывается — движок перечитает назначение при возобновлении).
        """
        self._sync_token()
        kind = str(playlist_id)
        playlist = self.client.get_playlist_by_kind(kind)
        revision_raw = playlist.get("revision") if isinstance(playlist, dict) else None
        revision = int(revision_raw) if isinstance(revision_raw, int | float) else 1
        count_raw = playlist.get("trackCount") if isinstance(playlist, dict) else None
        if isinstance(count_raw, int | float):
            at = int(count_raw)
        elif isinstance(playlist, dict) and isinstance(playlist.get("tracks"), list):
            at = len(playlist["tracks"])
        else:
            at = 0
        first_bad: Track | None = None
        bad_count = 0
        added = 0
        for track in tracks:
            track_id, album_id = self._track_and_album_ids(track)
            if track_id is None or album_id is None or str(album_id) == "":
                if first_bad is None:
                    first_bad = track
                bad_count += 1
                continue
            response = self.client.insert_track(
                kind, track_id, album_id, at=at, revision=revision
            )
            new_revision = (
                response.get("revision") if isinstance(response, dict) else None
            )
            revision = int(new_revision) if isinstance(new_revision, int | float) else revision + 1
            at += 1
            added += 1
        if first_bad is not None:
            logger.warning(
                "yandex add_tracks: skipped %d track(s) without album; first=%s",
                bad_count, first_bad.title,
            )
            raise ValidationError(
                f"Не удалось добавить трек без альбома: {first_bad.title or 'без названия'} "
                f"(пропущено треков: {bad_count}, добавлено: {added}).",
                hint="Добавленные треки уже в плейлисте. Трек без альбома выберите "
                "вручную из результатов поиска Яндекс Музыки.",
            )

    def like_tracks(self, tracks: Iterable[Track]) -> None:
        """Лайки пачкой: id из extra или из ``source_id`` (``track:album``).

        Частичный успех как в add_tracks: валидные уходят пачками, затем
        человеческая ошибка про трек без идентификатора.
        """
        self._sync_token()
        ids: list[str] = []
        seen: set[str] = set()
        first_bad: Track | None = None
        bad_count = 0
        for track in tracks:
            track_id, _album_id = self._track_and_album_ids(track)
            if track_id is None or str(track_id) == "":
                if first_bad is None:
                    first_bad = track
                bad_count += 1
                continue
            key = str(track_id)
            if key not in seen:
                seen.add(key)
                ids.append(key)
        if ids:
            self.client.like_tracks(ids)
        if first_bad is not None:
            logger.warning(
                "yandex like_tracks: skipped %d track(s) without id; first=%s",
                bad_count, first_bad.title,
            )
            raise ValidationError(
                f"Не удалось отметить трек без идентификатора: "
                f"{first_bad.title or 'без названия'} (пропущено: {bad_count}).",
                hint="Выберите трек из результатов поиска Яндекс Музыки и попробуйте ещё раз.",
            )
