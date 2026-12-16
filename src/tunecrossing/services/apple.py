"""Apple Music: amp-api веб-сессии, поиск iTunes, вход через видимый браузер.

Основание: docs/RESEARCH.md §4, docs/ARCHITECTURE.md §8.3, ADR-007.

Правила реализации, которые нельзя нарушать:

- Анонимный AMPWeb bearer **никогда не вшивается** в дистрибутив и не
  хардкодится в этом модуле: он собирается в рантайме из публичного
  JS-бандла music.apple.com (`fetch_bearer_from_web`) и ротирует.
- Пользовательский Music-User-Token берётся только из cookie
  ``media-user-token`` после входа пользователя на официальной странице
  music.apple.com в видимом установленном Chrome/Edge
  (`AppleAuthStrategy`) и хранится только в OS keyring (`TokenStore`).
  Ручной вставки токенов пользователем (UI для вставки из DevTools) нет.
- Официальные MusicKit-credentials проекта не используются и не
  принимаются: они требуют платной программы разработчика и встроенного
  общего секрета, что запрещено ограничениями RESEARCH §1 / ADR-007.
- Favorites — **только добавление**. Операции удаления из избранного в
  этом адаптере не существует: Apple Support (2026-09-28) запрещает
  удаление избранного веб-путём (RESEARCH §4.3). UI такую кнопку не
  показывает, движок её не вызывает.
- Запись без подписки Apple Music (или триала) сервер отклоняет кодом
  40015 — это маппится в `SubscriptionRequired` до/во время записи.
- Аудио не скачивается: preview URL из iTunes — только метаданные.

UNVERIFIED живьём (только ручные тесты MT-06/MT-07, ARCHITECTURE §13):
частота ротации bearer; задержка появления созданного плейлиста в
библиотеке (propagation delay); HTTP 404 на favorites у части аккаунтов;
сохранность persistent-профиля браузера на Windows между запусками;
форма ответа /me/storefront (имя аккаунта оттуда не читается).
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import warnings
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from urllib.parse import quote, urljoin, urlparse, urlunparse

import httpx

from tunecrossing.core.errors import (
    AuthExpiredError as _CoreAuthExpiredError,
)
from tunecrossing.core.errors import (
    BrowserMissingError,
    ServiceNotFoundError,
    TransientNetworkError,
    TunecrossingError,
    ValidationError,
    sanitize_diagnostics,
)
from tunecrossing.core.errors import (
    RateLimitedError as _CoreRateLimitedError,
)
from tunecrossing.core.errors import (
    SubscriptionRequiredError as _CoreSubscriptionRequiredError,
)
from tunecrossing.core.models import Playlist, PlaylistRef, Track
from tunecrossing.services.base import AuthStrategy, Capabilities, MusicService

__all__ = [
    "AMP_BASE_URL",
    "ITUNES_SEARCH_URL",
    "MUSIC_USER_TOKEN_KEY",
    "TOKEN_STORE_SERVICE",
    "AppleAmpClient",
    "AppleAuthStrategy",
    "AppleLink",
    "AppleMusicService",
    "AuthExpiredError",
    "FavoritesWarning",
    "InMemoryTokenStore",
    "ITunesSearchClient",
    "KeyringTokenStore",
    "RateLimited",
    "RateLimitedError",
    "SessionExpired",
    "SessionExpiredError",
    "SubscriptionRequired",
    "SubscriptionRequiredError",
    "TokenStore",
    "decode_jwt",
    "decode_jwt_claims",
    "decode_jwt_header",
    "extract_amp_bearer",
    "fetch_bearer_from_web",
    "find_media_user_token",
    "find_script_sources",
    "parse_apple_link",
    "parse_itunes_search_results",
    "track_from_amp_resource",
]

AMP_BASE_URL = "https://amp-api.music.apple.com/v1"
AMP_HOST_ROOT = "https://amp-api.music.apple.com"
MUSIC_WEB_URL = "https://music.apple.com"
ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
ITUNES_BASE_URL = "https://itunes.apple.com"
DEFAULT_STOREFRONT = "us"
TOKEN_STORE_SERVICE = "tunecrossing"
MUSIC_USER_TOKEN_KEY = "apple-music-user-token"
MEDIA_USER_TOKEN_COOKIE = "media-user-token"

_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_SCRIPT_SRC_RE = re.compile(
    r"<script\b[^>]*?\bsrc\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s>]+))",
    re.IGNORECASE,
)
_APPLE_LINK_RE = re.compile(
    r"music\.apple\.com/"
    r"(?:(?P<storefront>[A-Za-z]{2}(?:-[A-Za-z]{2})?)/)?"
    r"playlist/"
    r"(?:(?P<slug>[^/?#]+)/)?"
    r"(?P<playlist_id>pl\.[^/?#]+|[0-9]+)"
    r"(?:[/?#].*)?$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Ошибки (Apple-специфичные подклассы общих типизированных ошибок)
# ---------------------------------------------------------------------------


class SubscriptionRequired(_CoreSubscriptionRequiredError):
    """Запись требует подписки Apple Music: сервер вернул код 40015.

    RU/EN-сообщения: ``message_ru``/``message_en``; код —
    ``subscription_required`` из общей таблицы ошибок.
    """

    code = "subscription_required"

    def __init__(self, message: str | None = None, **kwargs: Any) -> None:
        super().__init__(
            message
            or "Для записи нужна подписка Apple Music (или пробный период): "
            "без неё сервис не даёт сохранять треки в библиотеку. "
            "Читать и искать можно и без подписки.",
            **kwargs,
        )

    @property
    def message_en(self) -> str:
        return (
            "An Apple Music subscription (or trial) is required to save tracks "
            "to your library. Reading and searching work without one."
        )


SubscriptionRequiredError = SubscriptionRequired


class SessionExpired(_CoreAuthExpiredError):
    """401/403 от amp-api: сессия/токен мертвы, нужен повторный вход."""


SessionExpiredError = SessionExpired
AuthExpiredError = SessionExpired


class RateLimited(_CoreRateLimitedError):
    """429 от сервиса; ``retry_after`` — секунды из заголовка, если был."""


RateLimitedError = RateLimited


class FavoritesWarning(TunecrossingError):
    """Предупреждение favorites: POST /v1/me/favorites вернул 404.

    Это отдельный warning-Тип, а не фатальная сессионная ошибка: на части
    аккаунтов amp-api отдаёт 404 на добавление в избранное (UNVERIFIED
    живьём, MT-06). Клиент поднимает его вызывающему; сервис
    `AppleMusicService.like_tracks` перехватывает, сохраняет в
    ``last_warning`` и продолжает работу, не теряя результат остальной
    операции. Удаления из избранного не существует вовсе — см. модуль.
    """

    code = "favorites_warning"

    def __init__(
        self,
        message: str | None = None,
        *,
        detail: str | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(
            message
            or "Apple Music не подтвердил добавление в избранное (HTTP 404).",
            code="favorites_warning",
            hint=hint
            or "На части аккаунтов добавление в избранное возвращает 404 "
            "(UNVERIFIED живьём). Это предупреждение, а не потеря входа: "
            "остальной перенос продолжается.",
            detail=detail,
        )

    @property
    def message_en(self) -> str:
        return "Apple Music did not confirm the favorite (HTTP 404)."


# ---------------------------------------------------------------------------
# JWT / bearer: извлечение анонимного AMPWeb-токена из публичного JS
# ---------------------------------------------------------------------------


def _b64url_decode_json(part: str) -> dict[str, Any]:
    padded = part + "=" * (-len(part) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JWT часть не является JSON-объектом")
    return value


def decode_jwt(token: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Декодировать header и payload JWT без проверки подписи.

    Проверка подписи намеренно не выполняется: токен публичный (лежит в
    открытом JS-бандле), нам нужна только селекция по ``iss``/``exp``.
    Бросает `ValueError` на битом входе.
    """
    parts = str(token).strip().split(".")
    if len(parts) != 3:
        raise ValueError("JWT должен состоять из трёх частей через точку")
    return _b64url_decode_json(parts[0]), _b64url_decode_json(parts[1])


def decode_jwt_claims(token: str) -> dict[str, Any]:
    """Payload (claims) JWT без проверки подписи; `ValueError` на битом входе."""
    return decode_jwt(token)[1]


def decode_jwt_header(token: str) -> dict[str, Any]:
    """Header JWT без проверки подписи; `ValueError` на битом входе."""
    return decode_jwt(token)[0]


def _jwt_tier(payload: Mapping[str, Any]) -> int | None:
    """Приоритет кандидата: 0 — AMPWebPlay, 1 — флаг amp-web-play, 2 — web iss."""
    iss = str(payload.get("iss") or "")
    iss_lower = iss.lower()
    if iss.startswith("AMPWebPlay") or iss_lower.startswith("ampwebplay"):
        return 0
    try:
        serialized = json.dumps(payload, ensure_ascii=False).lower()
    except (TypeError, ValueError):
        serialized = ""
    if "amp-web-play" in serialized or "ampwebplay" in serialized:
        return 1
    if "web" in iss_lower:
        return 2
    return None


def extract_amp_bearer(
    js_texts: Iterable[str] | str,
    *,
    now: float | None = None,
    current_time: float | None = None,
) -> str | None:
    """Найти анонимный AMPWeb bearer среди JWT в текстах JS-бандлов.

    Детерминированный выбор: сначала класс токена (``iss`` начинается с
    ``AMPWebPlay``; иначе payload содержит флаг ``amp-web-play``; иначе
    ``web`` в ``iss``), внутри класса — самый долгоживущий (максимальный
    ``exp``), при равенстве — первый встреченный. Токены с истёкшим
    ``exp`` отбрасываются; токен без ``exp`` допускается, но проигрывает
    любому с будущим ``exp``. Подпись не проверяется (публичный токен).
    Возвращает None, если подходящего JWT нет. Ничего не логирует.
    """
    if now is None:
        now = current_time if current_time is not None else time.time()
    texts: Iterable[str] = [js_texts] if isinstance(js_texts, str) else js_texts
    candidates: list[tuple[int, float, int, str]] = []
    seen: set[str] = set()
    index = 0
    for text in texts:
        if not text:
            continue
        for match in _JWT_RE.finditer(str(text)):
            token = match.group(0)
            if token in seen:
                continue
            seen.add(token)
            try:
                _header, payload = decode_jwt(token)
            except (ValueError, TypeError):
                continue
            tier = _jwt_tier(payload)
            if tier is None:
                continue
            exp_raw = payload.get("exp")
            try:
                exp = float(exp_raw) if exp_raw is not None else None
            except (TypeError, ValueError):
                exp = None
            if exp is not None and exp <= now:
                continue
            longevity = exp if exp is not None else -1e18
            candidates.append((tier, longevity, index, token))
            index += 1
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], -item[1], item[2]))
    return candidates[0][3]


def find_script_sources(html: str) -> list[str]:
    """src-ы всех `<script src=...>` из HTML в порядке документа."""
    sources: list[str] = []
    for match in _SCRIPT_SRC_RE.finditer(html or ""):
        src = next(group for group in match.groups() if group)
        if src and src not in sources:
            sources.append(src)
    return sources


def _response_text(response: Any) -> str | None:
    if isinstance(response, str):
        return response
    if isinstance(response, bytes | bytearray):
        return bytes(response).decode("utf-8", errors="replace")
    status = getattr(response, "status_code", None)
    if isinstance(status, int) and status >= 400:
        return None
    text = getattr(response, "text", None)
    if isinstance(text, str):
        return text
    content = getattr(response, "content", None)
    if isinstance(content, bytes | bytearray):
        return bytes(content).decode("utf-8", errors="replace")
    return str(response) if response is not None else None


def _http_get_text(http: Any, url: str) -> str | None:
    """GET через инжектируемый клиент/колбэл; None при любой HTTP-ошибке."""
    try:
        if http is not None and hasattr(http, "get"):
            response = http.get(url)
        elif callable(http):
            response = http(url)
        elif http is None:
            with httpx.Client(timeout=30.0, follow_redirects=True) as client:
                response = client.get(url)
        else:
            return None
    except Exception:  # noqa: BLE001 — сбор bearer не должен падать HTTP-исключениями наружу
        return None
    return _response_text(response)


def fetch_bearer_from_web(
    client_get: Any = None,
    *,
    client: Any = None,
    get: Any = None,
    http_client: Any = None,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 30.0,
) -> str | None:
    """Собрать AMPWeb bearer: GET music.apple.com → его JS-бандлы → JWT.

    ``client_get`` — httpx.Client (с ``.get``), callable ``get(url)``,
    возвращающий httpx.Response/str/bytes, либо None (реальный клиент
    создаётся сам). Алиасы ``client=``/``get=``/``http_client=``/
    ``transport=`` поддерживаются для удобной инъекции в тестах.
    Приоритет источников скриптов: ``/assets/index*.js``, затем прочие
    скрипты страницы. Текст самой страницы тоже участвует в поиске.
    Возвращает None, если bearer не нашёлся или страница недоступна;
    исключений наружу не бросает.
    """
    http = client_get if client_get is not None else client
    if http is None:
        http = get if get is not None else http_client
    owned: httpx.Client | None = None
    if http is None:
        owned = httpx.Client(
            transport=transport, timeout=timeout, follow_redirects=True
        )
        http = owned
    try:
        homepage = _http_get_text(http, MUSIC_WEB_URL + "/")
        if homepage is None:
            return None
        sources = find_script_sources(homepage)

        def _rank(item: tuple[int, str]) -> tuple[int, int]:
            idx, src = item
            path = urlparse(src).path
            basename = path.rsplit("/", 1)[-1]
            is_index = basename.startswith("index") or "/assets/index" in path
            return (0 if is_index else 1, idx)

        ordered = [src for _idx, src in sorted(enumerate(sources), key=_rank)]
        js_sources = [
            src for src in ordered if urlparse(src).path.endswith(".js")
        ] or ordered
        js_texts: list[str] = [homepage]
        for src in js_sources:
            text = _http_get_text(http, urljoin(MUSIC_WEB_URL + "/", src))
            if text:
                js_texts.append(text)
        return extract_amp_bearer(js_texts)
    finally:
        if owned is not None:
            owned.close()


# ---------------------------------------------------------------------------
# Cookie Music-User-Token (чистый помощник, тестируется без браузера)
# ---------------------------------------------------------------------------


def find_media_user_token(cookies: Any) -> str | None:
    """Найти значение cookie ``media-user-token`` в списке кук Playwright.

    Поддерживает: список dict-ов вида ``{"name": ..., "value": ...}``
    (формат `context.cookies()`), объекты с атрибутами name/value,
    dict-mapping имя→значение. Пустые значения пропускаются.
    """
    if cookies is None:
        return None
    if isinstance(cookies, Mapping) and "name" not in cookies:
        value = cookies.get(MEDIA_USER_TOKEN_COOKIE)
        return str(value) if value else None
    try:
        items = list(cookies)  # type: ignore[arg-type]
    except TypeError:
        return None
    for cookie in items:
        name: Any = None
        value: Any = None
        if isinstance(cookie, Mapping):
            name = cookie.get("name")
            value = cookie.get("value")
            if name is None and MEDIA_USER_TOKEN_COOKIE in cookie:
                name = MEDIA_USER_TOKEN_COOKIE
                value = cookie.get(MEDIA_USER_TOKEN_COOKIE)
        else:
            name = getattr(cookie, "name", None)
            value = getattr(cookie, "value", None)
        if name is not None and str(name).lower() == MEDIA_USER_TOKEN_COOKIE:
            if value:
                return str(value)
    return None


# ---------------------------------------------------------------------------
# Хранилище токенов: keyring по умолчанию, in-memory для тестов
# ---------------------------------------------------------------------------


class TokenStore(Protocol):
    """Минимальный контракт хранилища пользовательских токенов."""

    def get(self, service: str, username: str) -> str | None: ...
    def set(self, service: str, username: str, value: str) -> None: ...
    def delete(self, service: str, username: str) -> None: ...


class InMemoryTokenStore:
    """In-memory TokenStore для тестов и явной инъекции (не по умолчанию в проде)."""

    def __init__(
        self, initial: Mapping[tuple[str, str], str] | None = None
    ) -> None:
        self._data: dict[tuple[str, str], str] = dict(initial or {})

    def get(self, service: str, username: str) -> str | None:
        return self._data.get((service, username))

    def set(self, service: str, username: str, value: str) -> None:
        self._data[(service, username)] = value

    def delete(self, service: str, username: str) -> None:
        self._data.pop((service, username), None)

    get_token = get
    set_token = set
    delete_token = delete

    def clear(self) -> None:
        self._data.clear()


class KeyringTokenStore:
    """TokenStore поверх OS keyring; библиотека keyring импортируется лениво."""

    def _keyring(self) -> Any:
        try:
            import keyring
        except Exception as exc:  # noqa: BLE001
            raise TunecrossingError(
                "Не удалось сохранить вход: OS keyring недоступен.",
                detail=f"keyring import failed: {type(exc).__name__}",
            ) from exc
        return keyring

    def get(self, service: str, username: str) -> str | None:
        try:
            value = self._keyring().get_password(service, username)
        except Exception:  # noqa: BLE001 — чтение fail-closed: нет токена
            return None
        return str(value) if value else None

    def set(self, service: str, username: str, value: str) -> None:
        try:
            self._keyring().set_password(service, username, value)
        except TunecrossingError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise TunecrossingError(
                "Не удалось сохранить вход в OS keyring.",
                detail=f"keyring set failed: {type(exc).__name__}",
            ) from exc

    def delete(self, service: str, username: str) -> None:
        try:
            self._keyring().delete_password(service, username)
        except Exception:  # noqa: BLE001 — удаление best-effort
            pass

    get_token = get
    set_token = set
    delete_token = delete


def _store_get(store: Any, service: str, username: str) -> str | None:
    if store is None:
        return None
    if isinstance(store, Mapping):
        for key in ((service, username), username, f"{service}:{username}"):
            value = store.get(key)  # type: ignore[attr-defined]
            if value:
                return str(value)
        return None
    for method_name in ("get", "get_token", "get_password"):
        method = getattr(store, method_name, None)
        if not callable(method):
            continue
        for args in ((service, username), (username,), ((service, username),)):
            try:
                value = method(*args)
            except TypeError:
                continue
            except Exception:  # noqa: BLE001 — чтение сессии не должно падать
                return None
            return str(value) if value else None
    return None


def _store_set(store: Any, service: str, username: str, value: str) -> None:
    if store is None:
        return
    if isinstance(store, dict):
        store[username] = value
        return
    if isinstance(store, Mapping):
        return  # неизменяемый mapping — молча пропускаем запись
    for method_name in ("set", "set_token", "set_password"):
        method = getattr(store, method_name, None)
        if callable(method):
            try:
                method(service, username, value)
                return
            except TypeError:
                try:
                    method(username, value)
                    return
                except TypeError:
                    continue
            except TunecrossingError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise TunecrossingError(
                    "Не удалось сохранить вход в хранилище токенов.",
                    detail=f"token store set failed: {type(exc).__name__}",
                ) from exc
    raise TunecrossingError("Хранилище токенов не поддерживает запись.")


def _store_delete(store: Any, service: str, username: str) -> None:
    if store is None:
        return
    try:
        if isinstance(store, dict):
            store.pop(username, None)
            store.pop((service, username), None)
            return
        if isinstance(store, Mapping):
            return
        for method_name in ("delete", "delete_token", "delete_password"):
            method = getattr(store, method_name, None)
            if callable(method):
                try:
                    method(service, username)
                except TypeError:
                    method(username)
                return
    except Exception:  # noqa: BLE001 — logout best-effort
        pass


# ---------------------------------------------------------------------------
# Парсинг ссылок и amp-ресурсов
# ---------------------------------------------------------------------------


class AppleLink(NamedTuple):
    """Разобранная публичная ссылка плейлиста Apple Music."""

    storefront: str
    playlist_id: str
    slug: str | None = None
    url: str = ""

    @property
    def id(self) -> str:
        return self.playlist_id

    @property
    def pl_id(self) -> str:
        return self.playlist_id


def parse_apple_link(
    url: str, *, default_storefront: str = DEFAULT_STOREFRONT
) -> AppleLink | None:
    """Разобрать https://music.apple.com/{sf}/playlist/{slug}/{pl.id}.

    Поддерживает также варианты без storefront и без slug, с query/
    fragment и хвостовым слэшем. Возвращает None для неподходящих URL.
    """
    if not url:
        return None
    match = _APPLE_LINK_RE.search(str(url).strip())
    if not match:
        return None
    storefront = (match.group("storefront") or default_storefront).lower()
    slug = match.group("slug")
    return AppleLink(
        storefront=storefront,
        playlist_id=match.group("playlist_id"),
        slug=slug or None,
        url=str(url),
    )


def _normalize_storefront(value: str | None) -> str:
    cleaned = str(value or "").strip().lower()
    return cleaned or DEFAULT_STOREFRONT


def _response_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _apple_error_codes(payload: Any, text: str = "") -> set[int]:
    codes: set[int] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key in ("code", "id", "status"):
                value = node.get(key)
                if isinstance(value, int):
                    codes.add(value)
                elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
                    codes.add(int(value.strip()))
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(payload)
    if "40015" in (text or ""):
        codes.add(40015)
    return codes


def _parse_retry_after(response: httpx.Response) -> float | None:
    header = response.headers.get("Retry-After") if response is not None else None
    if not header:
        return None
    header = header.strip()
    try:
        return max(0.0, float(header))
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(header)
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, (moment - datetime.now(UTC)).total_seconds())


def track_from_amp_resource(item: Mapping[str, Any]) -> Track | None:
    """Собрать Track из amp-ресурса песни (каталог или библиотека)."""
    if not isinstance(item, Mapping):
        return None
    attrs = item.get("attributes")
    attrs = attrs if isinstance(attrs, Mapping) else {}
    title = attrs.get("name") or item.get("name") or item.get("title")
    if not title:
        return None
    artist_raw = attrs.get("artistName") or attrs.get("artist_name") or ""
    if isinstance(artist_raw, list | tuple):
        artists = tuple(str(a) for a in artist_raw if a)
    else:
        artists = (str(artist_raw),) if artist_raw else ()
    duration = attrs.get("durationInMillis", attrs.get("duration_ms"))
    try:
        duration_ms = int(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_ms = None
    album = attrs.get("albumName") or attrs.get("album_name")
    source_id = str(item["id"]) if item.get("id") is not None else None
    extra: dict[str, Any] = {}
    if source_id:
        extra["apple_id"] = source_id
    href = attrs.get("href") or item.get("href")
    if href:
        extra["href"] = str(href)
    return Track(
        title=str(title),
        artists=artists,
        album=str(album) if album else None,
        duration_ms=duration_ms,
        isrc=str(attrs["isrc"]) if attrs.get("isrc") else None,
        source_service="apple",
        source_id=source_id,
        extra=extra,
    )


_track_from_amp_resource = track_from_amp_resource


def playlist_ref_from_resource(item: Mapping[str, Any]) -> PlaylistRef | None:
    """Собрать PlaylistRef из amp-ресурса плейлиста (p.* библиотека / pl.* каталог)."""
    if not isinstance(item, Mapping):
        return None
    attrs = item.get("attributes")
    attrs = attrs if isinstance(attrs, Mapping) else {}
    playlist_id = str(item.get("id") or "")
    name = str(attrs.get("name") or item.get("name") or playlist_id)
    track_count_raw = attrs.get("trackCount")
    try:
        track_count = int(track_count_raw) if track_count_raw is not None else 0
    except (TypeError, ValueError):
        track_count = 0
    return PlaylistRef(id=playlist_id, name=name, track_count=track_count)


def _ids_from_tracks(tracks: Iterable[Any]) -> list[str]:
    ids: list[str] = []
    for track in tracks:
        candidate: Any = None
        extra = getattr(track, "extra", None)
        if isinstance(extra, Mapping):
            candidate = extra.get("apple_id") or extra.get("appleId")
        if candidate is None:
            candidate = getattr(track, "source_id", None)
        if candidate:
            ids.append(str(candidate))
    return ids


# ---------------------------------------------------------------------------
# AppleAmpClient: amp-api (POST/GET), инжектируемый httpx-клиент
# ---------------------------------------------------------------------------


class AppleAmpClient:
    """Синхронный клиент amp-api для https://amp-api.music.apple.com/v1.

    Заголовки на каждый запрос: ``Authorization: Bearer <bearer>`` (если
    задан), ``Music-User-Token: <mut>`` (если задан), ``Origin`` и
    ``Referer`` = https://music.apple.com. Bearer сюда приходит только
    из рантайм-скрейпа (`fetch_bearer_from_web`/`AppleAuthStrategy`) —
    в коде его нет и быть не должно.

    Пейсинг записи: `add_tracks` шлёт по одному запросу на трек (порядок
    сохраняется; прецедент songmirror в RESEARCH §4.2) с паузой
    ``pacing`` секунд между треками (по умолчанию 1.0, ~1 запрос/с);
    сон — инжектируемый ``sleep``/``sleeper``. На 429 — ретраи того же
    трека: пауза по ``Retry-After``, иначе экспоненциальный бэкофф от
    ``backoff_base``; максимум ``max_retries`` повторов после первого
    запроса, затем `RateLimited`.
    """

    def __init__(
        self,
        bearer: str | None = None,
        music_user_token: str | None = None,
        *,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        base_url: str = AMP_BASE_URL,
        storefront: str = DEFAULT_STOREFRONT,
        sleep: Callable[[float], None] | None = None,
        sleeper: Callable[[float], None] | None = None,
        pacing: float = 1.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        timeout: float = 30.0,
        bearer_refresher: Callable[..., str | None] | None = None,
        on_unauthorized: Callable[..., str | None] | None = None,
    ) -> None:
        self.bearer = bearer
        self.music_user_token = music_user_token
        self.storefront = _normalize_storefront(storefront)
        self.pacing = float(pacing)
        self.max_retries = int(max_retries)
        self.backoff_base = float(backoff_base)
        self._sleep = sleeper or sleep or time.sleep
        self._search_last_at: float | None = None
        self._search_lock = threading.Lock()
        self._storefront_probed = False
        self._cached_storefront: str | None = None
        self._bearer_refresher = bearer_refresher or on_unauthorized
        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
        )

    # -- жизненный цикл и заголовки ------------------------------------------
    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> AppleAmpClient:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        headers = {
            "Origin": MUSIC_WEB_URL,
            "Referer": MUSIC_WEB_URL + "/",
        }
        if self.bearer:
            headers["Authorization"] = f"Bearer {self.bearer}"
        if self.music_user_token:
            headers["Music-User-Token"] = self.music_user_token
        return headers

    def _resolve_url(self, url: str) -> str:
        if url.startswith(("http://", "https://")):
            return url
        base = str(self._client.base_url) if self._client is not None else ""
        if not base.rstrip("/"):
            if url.startswith("/v1/"):
                return AMP_HOST_ROOT + url
            return AMP_BASE_URL.rstrip("/") + "/" + url.lstrip("/")
        base_path = urlparse(base).path.strip("/")
        prefix = f"/{base_path}/" if base_path else "/"
        if base_path and url.startswith(prefix):
            return url[len(prefix):]
        return url.lstrip("/")

    def _absolute_url(self, url: str) -> str:
        resolved = self._resolve_url(url)
        if resolved.startswith(("http://", "https://")):
            return resolved
        base = str(self._client.base_url) if self._client is not None else ""
        if base.rstrip("/"):
            return urljoin(base if base.endswith("/") else base + "/", resolved)
        return resolved

    # -- транспорт ------------------------------------------------------------
    def _call_bearer_refresher(self) -> str | None:
        refresher = self._bearer_refresher
        if refresher is None:
            return None
        attempts: list[tuple[Any, ...]] = [(), (self._client,), (self,)]
        last_type_error: TypeError | None = None
        for args in attempts:
            try:
                value = refresher(*args)
            except TypeError as exc:
                last_type_error = exc
                continue
            except Exception:  # noqa: BLE001 — дальше маппинг в SessionExpired
                return None
            return str(value) if value else None
        _ = last_type_error
        return None

    def _send(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
    ) -> httpx.Response:
        response = self._client.request(
            method,
            self._resolve_url(url),
            params=dict(params) if params else None,
            json=json_body,
            headers=self._headers(),
        )
        # Ротация bearer: на 401 один раз обновляем bearer и повторяем запрос.
        if response.status_code == 401 and self._bearer_refresher is not None:
            refreshed = self._call_bearer_refresher()
            if refreshed:
                self.bearer = refreshed
                response = self._client.request(
                    method,
                    self._resolve_url(url),
                    params=dict(params) if params else None,
                    json=json_body,
                    headers=self._headers(),
                )
        return response

    def _raise_for_status(
        self, response: httpx.Response, *, favorites: bool = False
    ) -> None:
        status = response.status_code
        if 200 <= status < 300:
            return
        payload = _response_json(response)
        try:
            text = response.text
        except Exception:  # noqa: BLE001
            text = ""
        codes = _apple_error_codes(payload, text)
        detail = sanitize_diagnostics(f"HTTP {status}: {text[:300]}")
        if 40015 in codes:
            raise SubscriptionRequired(detail=detail)
        if status in (401, 403):
            raise SessionExpired(detail=detail)
        if status == 404:
            if favorites:
                raise FavoritesWarning(detail=detail)
            raise ServiceNotFoundError(
                "Apple Music не нашёл запрошенное (HTTP 404). "
                "Возможно, ссылка устарела или ресурс недоступен вашему аккаунту.",
                detail=detail,
            )
        if status == 429:
            raise RateLimited(retry_after=_parse_retry_after(response), detail=detail)
        if status >= 500:
            raise TransientNetworkError(
                "Apple Music временно недоступен. Попробуйте ещё раз.",
                detail=detail,
            )
        if status == 400:
            raise ValidationError(
                "Apple Music отклонил запрос (HTTP 400).",
                detail=detail,
            )
        raise TunecrossingError(
            f"Apple Music вернул неожиданный ответ (HTTP {status}).",
            code="unknown",
            detail=detail,
        )

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
        favorites: bool = False,
    ) -> dict[str, Any]:
        response = self._send(method, path, params=params, json_body=json_body)
        self._raise_for_status(response, favorites=favorites)
        return _response_json(response)

    def _paginate(
        self, path: str, *, params: Mapping[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        url: str = path
        current_params: dict[str, Any] | None = dict(params) if params else None
        seen: set[tuple[str, str]] = set()
        for _ in range(1000):
            key = (self._absolute_url(url), str(sorted((current_params or {}).items())))
            if key in seen:
                break
            seen.add(key)
            absolute_before = self._absolute_url(url)
            response = self._send("GET", url, params=current_params)
            self._raise_for_status(response)
            payload = _response_json(response)
            data = payload.get("data")
            if isinstance(data, list):
                items.extend(
                    item for item in data if isinstance(item, dict)
                )
            nxt = payload.get("next")
            if not nxt or not isinstance(nxt, str):
                break
            if nxt.startswith("?"):
                parsed = urlparse(absolute_before)
                url = urlunparse(parsed._replace(query=nxt[1:], fragment=""))
            else:
                url = nxt
            current_params = None
        return items

    # -- сессия / подписка -----------------------------------------------------
    def probe_subscription(self) -> bool:
        """GET /v1/me/library/playlists?limit=1; 40015 → SubscriptionRequired.

        Это лёгкая (не мутирующая) проверка: код 40015 означает отсутствие
        Cloud Library/подписки у аккаунта. Живая проверка — MT-06
        (ARCHITECTURE §13), до неё поведение на неподписчике UNVERIFIED.
        """
        self._request_json("GET", "/me/library/playlists", params={"limit": 1})
        return True

    check_subscription = probe_subscription

    def get_storefront(self) -> str | None:
        """GET /v1/me/storefront → код витрины аккаунта или None.

        Форма ответа живьём не верифицирована: ожидаем
        ``{"data": [{"id": "us", ...}]}``; имя аккаунта этот эндпоинт не
        отдаёт, поэтому персональное имя отсюда не берётся (см. сервис).
        """
        payload = self._request_json("GET", "/me/storefront")
        data = payload.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            storefront_id = data[0].get("id") or data[0].get("storefront")
            if storefront_id:
                return _normalize_storefront(str(storefront_id))
        candidate = payload.get("storefront") or payload.get("id")
        return _normalize_storefront(str(candidate)) if candidate else None

    probe_storefront = get_storefront
    fetch_storefront = get_storefront

    def get_account_info(self) -> dict[str, Any]:
        """Зонд аккаунта: {"name": None, "storefront": ..., "signed_in": bool}.

        Имя намеренно None: подтверждённой формы имени в amp-api у нас нет
        (UNVERIFIED). UI использует как подпись имя сервиса («Apple Music»),
        а факт входа — наличие Music-User-Token.
        """
        return {
            "name": None,
            "storefront": self.get_storefront(),
            "signed_in": bool(self.music_user_token),
        }

    probe_account = get_account_info

    # -- библиотека ------------------------------------------------------------
    def list_library_playlists(self) -> list[PlaylistRef]:
        """GET /v1/me/library/playlists (пагинация по next), id вида p.*."""
        refs: list[PlaylistRef] = []
        for item in self._paginate("/me/library/playlists"):
            ref = playlist_ref_from_resource(item)
            if ref is not None and ref.id:
                refs.append(ref)
        return refs

    def get_library_playlist_tracks(
        self,
        pid: str | None = None,
        *,
        playlist_id: str | None = None,
    ) -> list[Track]:
        """GET /v1/me/library/playlists/{id}/tracks (пагинация по next)."""
        target = pid or playlist_id
        if not target:
            raise ValidationError("Нужен id плейлиста библиотеки Apple Music.")
        path = f"/me/library/playlists/{quote(str(target), safe='')}/tracks"
        tracks: list[Track] = []
        for item in self._paginate(path):
            track = track_from_amp_resource(item)
            if track is not None:
                tracks.append(track)
        return tracks

    def get_library_songs(self) -> list[Track]:
        """GET /v1/me/library/songs — песни библиотеки (фолбэк чтения лайков)."""
        tracks: list[Track] = []
        for item in self._paginate("/me/library/songs"):
            track = track_from_amp_resource(item)
            if track is not None:
                tracks.append(track)
        return tracks

    def get_favorite_tracks(self) -> list[Track]:
        """GET /v1/me/favorites — избранное (только записи типа songs).

        Форма чтения favorites живьём UNVERIFIED (подтверждён только
        POST-добавление); не-song ресурсы (альбомы/плейлисты) отфильтровываются.
        """
        tracks: list[Track] = []
        for item in self._paginate("/me/favorites"):
            resource_type = str(item.get("type") or "")
            if resource_type and "song" not in resource_type.lower():
                continue
            track = track_from_amp_resource(item)
            if track is not None:
                tracks.append(track)
        return tracks

    get_liked_tracks = get_favorite_tracks

    def get_library_playlist(
        self, pid: str | None = None, *, playlist_id: str | None = None
    ) -> PlaylistRef:
        """GET /v1/me/library/playlists/{id} → ссылка с именем (детали)."""
        target = pid or playlist_id
        if not target:
            raise ValidationError("Нужен id плейлиста библиотеки Apple Music.")
        payload = self._request_json(
            "GET", f"/me/library/playlists/{quote(str(target), safe='')}"
        )
        data = payload.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            ref = playlist_ref_from_resource(data[0])
            if ref is not None:
                return ref
        return PlaylistRef(id=str(target), name=str(target))

    # -- каталог ---------------------------------------------------------------
    def get_catalog_playlist_tracks(
        self,
        pl_id: str | None = None,
        *,
        playlist_id: str | None = None,
        storefront: str | None = None,
    ) -> list[Track]:
        """GET /v1/catalog/{storefront}/playlists/{pl.id}/tracks.

        storefront: код витрины каталога; по умолчанию — значение клиента
        (по умолчанию "us"). Для RU-аккаунтов передавайте витрину из
        ссылки (`parse_apple_link`) или из GET /v1/me/storefront.
        """
        target = pl_id or playlist_id
        if not target:
            raise ValidationError("Нужен id каталогового плейлиста Apple Music (pl.*).")
        sf = _normalize_storefront(storefront or self.storefront)
        path = (
            f"/catalog/{quote(sf, safe='')}/playlists/"
            f"{quote(str(target), safe='')}/tracks"
        )
        tracks: list[Track] = []
        for item in self._paginate(path):
            track = track_from_amp_resource(item)
            if track is not None:
                tracks.append(track)
        return tracks

    def get_catalog_playlist(
        self,
        pl_id: str | None = None,
        *,
        playlist_id: str | None = None,
        storefront: str | None = None,
    ) -> PlaylistRef:
        """GET /v1/catalog/{storefront}/playlists/{pl.id} → ссылка с именем."""
        target = pl_id or playlist_id
        if not target:
            raise ValidationError("Нужен id каталогового плейлиста Apple Music (pl.*).")
        sf = _normalize_storefront(storefront or self.storefront)
        payload = self._request_json(
            "GET",
            f"/catalog/{quote(sf, safe='')}/playlists/{quote(str(target), safe='')}",
        )
        data = payload.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            ref = playlist_ref_from_resource(data[0])
            if ref is not None:
                return ref
        return PlaylistRef(id=str(target), name=str(target))

    get_catalog_playlist_details = get_catalog_playlist

    # -- запись ------------------------------------------------------------------
    def create_playlist(self, name: str) -> str:
        """POST /v1/me/library/playlists {attributes:{name}} → новый id p.*."""
        payload = self._request_json(
            "POST",
            "/me/library/playlists",
            json_body={"attributes": {"name": str(name)}},
        )
        data = payload.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            created_id = data[0].get("id")
            if created_id:
                return str(created_id)
        if payload.get("id"):
            return str(payload["id"])
        raise TunecrossingError(
            "Apple Music создал плейлист, но не вернул его id.",
            detail="create playlist response has no data[0].id",
        )

    @staticmethod
    def _normalize_ids(ids_value: Any) -> list[str]:
        if ids_value is None:
            return []
        if isinstance(ids_value, str | int):
            return [str(ids_value)]
        normalized: list[str] = []
        for value in ids_value:
            if isinstance(value, Track):
                candidate = _ids_from_tracks([value])
                normalized.extend(candidate)
            elif value is not None:
                normalized.append(str(value))
        return normalized

    def add_tracks(
        self,
        pid: str | None = None,
        apple_ids: Any = None,
        *,
        playlist_id: str | None = None,
        ids: Any = None,
    ) -> None:
        """Добавить треки в плейлист библиотеки по одному, сохраняя порядок.

        Каждый трек — отдельный POST
        ``/v1/me/library/playlists/{pid}/tracks`` с JSON-телом
        ``{"data": [{"id": apple_id, "type": "songs"}]}``. Живой тест
        2026-12-16: форма только с ``?ids[songs]=`` отклоняется HTTP 400
        code 40006 «Missing Request Body», с телом — 204. Пачечная отправка
        порядок не гарантирует (songmirror, RESEARCH §4.2), поэтому шлём по
        одному с паузой ``pacing`` между треками. На 429 — тот же трек
        повторно после ``Retry-After`` или экспоненциального бэкоффа, до
        ``max_retries`` повторов, дальше `RateLimited`.
        """
        target = pid or playlist_id
        if not target:
            raise ValidationError("Нужен id плейлиста библиотеки Apple Music.")
        id_list = self._normalize_ids(apple_ids if apple_ids is not None else ids)
        path = f"/me/library/playlists/{quote(str(target), safe='')}/tracks"
        for index, apple_id in enumerate(id_list):
            if index > 0 and self.pacing > 0:
                self._sleep(self.pacing)
            attempt = 0
            while True:
                response = self._send(
                    "POST",
                    path,
                    json_body={"data": [{"id": str(apple_id), "type": "songs"}]},
                )
                if response.status_code == 429:
                    if attempt < self.max_retries:
                        retry_after = _parse_retry_after(response)
                        if retry_after is not None:
                            delay = retry_after
                        else:
                            delay = min(
                                self.backoff_base * (2 ** attempt), 30.0
                            )
                        self._sleep(delay)
                        attempt += 1
                        continue
                    self._raise_for_status(response)
                self._raise_for_status(response)
                break

    def add_favorite(self, song_ids: Any = None, *, ids: Any = None) -> None:
        """POST /v1/me/favorites {data:[{id,type:"songs"}]} — только ADD.

        Метода удаления из избранного не существует по дизайну: Apple
        Support запрещает удаление избранного веб-путём (2026-09-28,
        RESEARCH §4.3), поэтому никакая remove-операция здесь не
        определена. HTTP 404 на этом эндпоинте маппится в
        `FavoritesWarning` (warning-тип вызывающему, не сессионная ошибка).
        """
        id_list = self._normalize_ids(song_ids if song_ids is not None else ids)
        if not id_list:
            return
        self._request_json(
            "POST",
            "/me/favorites",
            json_body={
                "data": [
                    {"id": str(song_id), "type": "songs"} for song_id in id_list
                ]
            },
            favorites=True,
        )

    add_favorites = add_favorite

    # -- поиск по ISRC -------------------------------------------------------------
    def search_isrc(
        self, isrc: str, *, storefront: str | None = None
    ) -> list[Track]:
        """GET /v1/catalog/{storefront}/songs?filter[isrc]={isrc}.

        Для каталожного чтения достаточно анонимного bearer; MUT, если
        задан, тоже уходит общим заголовком клиента.
        """
        if not isrc:
            return []
        sf = _normalize_storefront(storefront or self.storefront)
        tracks: list[Track] = []
        for item in self._paginate(
            f"/catalog/{quote(sf, safe='')}/songs",
            params={"filter[isrc]": str(isrc)},
        ):
            track = track_from_amp_resource(item)
            if track is not None:
                tracks.append(track)
        return tracks


    # -- поиск по каталогу с сессией (amp search) --------------------------------
    def _account_storefront(self) -> str | None:
        """Витрина аккаунта из /me/storefront (кэш на жизнь клиента)."""
        if self._storefront_probed:
            return self._cached_storefront
        self._storefront_probed = True
        try:
            self._cached_storefront = self.get_storefront()
        except Exception:  # noqa: BLE001 — фолбэк на self.storefront у вызывающего
            self._cached_storefront = None
        return self._cached_storefront

    def _pace_search(self) -> None:
        with self._search_lock:
            now = time.monotonic()
            if self._search_last_at is not None and self.pacing > 0:
                elapsed = now - self._search_last_at
                if elapsed < self.pacing:
                    self._sleep(self.pacing - elapsed)
                    now = time.monotonic()
            self._search_last_at = now

    def search_catalog(
        self, query: Track | str, *, storefront: str | None = None, limit: int = 25
    ) -> list[Track]:
        """GET /catalog/{sf}/search?types=songs&term=… — основной поиск назначения.

        Живой тест 2026-12-16: iTunes Search по US-сторфронту отдаёт 0/мусор
        для значительной части каталога, а amp-search с сессией находит эти
        треки точно. Пейсинг поисков — ``pacing`` сек (по умолчанию 1.0).
        """
        if isinstance(query, Track):
            text = " ".join(
                p for p in (*(query.artists or ()), query.title) if p).strip()
        else:
            text = str(query).strip()
        if not text:
            return []
        sf = _normalize_storefront(
            storefront or self._account_storefront() or self.storefront)
        self._pace_search()
        payload = self._request_json(
            "GET",
            f"/catalog/{quote(sf, safe='')}/search",
            params={"types": "songs", "term": text, "limit": int(limit)},
        )
        songs = ((payload.get("results") or {}).get("songs") or {}).get("data") or []
        tracks: list[Track] = []
        for item in songs:
            if isinstance(item, Mapping):
                track = track_from_amp_resource(item)
                if track is not None:
                    tracks.append(track)
        return tracks


# ---------------------------------------------------------------------------
# ITunesSearchClient: поиск без авторизации (~20 запросов/мин пейсинг)
# ---------------------------------------------------------------------------


def parse_itunes_search_results(payload: Mapping[str, Any]) -> list[Track]:
    """Разобрать ответ iTunes Search в Track (trackId == catalog id Apple).

    ISRC iTunes не отдаёт: isrc всегда None — матчер скорит по
    названию/исполнителям/длительности. previewUrl кладётся в extra
    только как метаданные: аудио не скачивается и как воспроизводимое
    значение нигде не используется.
    """
    results = payload.get("results") if isinstance(payload, Mapping) else None
    if not isinstance(results, list):
        return []
    tracks: list[Track] = []
    for item in results:
        if not isinstance(item, Mapping):
            continue
        track_id = item.get("trackId")
        title = item.get("trackName")
        if track_id is None or not title:
            continue
        artist = item.get("artistName")
        duration = item.get("trackTimeMillis")
        try:
            duration_ms = int(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration_ms = None
        extra: dict[str, Any] = {"apple_id": str(track_id)}
        if item.get("previewUrl"):
            extra["preview_url"] = str(item["previewUrl"])
        if item.get("artworkUrl100"):
            extra["artwork_url"] = str(item["artworkUrl100"])
        album = item.get("collectionName")
        tracks.append(
            Track(
                title=str(title),
                artists=(str(artist),) if artist else (),
                album=str(album) if album else None,
                duration_ms=duration_ms,
                isrc=None,
                source_service="apple",
                source_id=str(track_id),
                extra=extra,
            )
        )
    return tracks


class ITunesSearchClient:
    """Клиент iTunes Search API без авторизации.

    GET https://itunes.apple.com/search?term=&media=music&entity=song
    &limit=25&country={storefront}. Заголовков Authorization/
    Music-User-Token клиент не ставит никогда.

    Пейсинг: не чаще одного запроса в ``min_interval`` секунд (по
    умолчанию 3.0 — запас под лимит ~20 запросов/мин из RESEARCH §4.4).
    Сон и часы инжектируются (``sleeper``/``sleep``, ``clock``) для тестов.
    Санити-фильтр намеренно минимальный (есть trackId и название):
    остальной скоринг кандидатов — работа матчера.
    """

    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        storefront: str = DEFAULT_STOREFRONT,
        country: str | None = None,
        sleeper: Callable[[float], None] | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
        min_interval: float = 3.0,
        timeout: float = 30.0,
    ) -> None:
        resolved_country = _normalize_storefront(country or storefront)
        self.storefront = resolved_country
        self.country = resolved_country
        self.min_interval = float(min_interval)
        self._sleep = sleeper or sleep or time.sleep
        self._clock = clock or time.monotonic
        self._last_request_at: float | None = None
        self._pace_lock = threading.Lock()
        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=ITUNES_BASE_URL + "/",
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> ITunesSearchClient:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _resolve(self, url: str) -> str:
        if url.startswith(("http://", "https://")):
            return url
        base = str(self._client.base_url) if self._client is not None else ""
        if not base.rstrip("/"):
            return ITUNES_BASE_URL.rstrip("/") + "/" + url.lstrip("/")
        return url.lstrip("/")

    def _pace(self) -> None:
        # Замок: параллельные потоки (preview+transfer) не должны выпускать
        # запросы пачкой в обход min_interval — отсюда burst и 429.
        with self._pace_lock:
            now = self._clock()
            if self._last_request_at is not None and self.min_interval > 0:
                elapsed = now - self._last_request_at
                if elapsed < self.min_interval:
                    self._sleep(self.min_interval - elapsed)
                    now = self._clock()
            self._last_request_at = now

    def _raise_for_status(self, response: httpx.Response) -> None:
        status = response.status_code
        if 200 <= status < 300:
            return
        try:
            text = response.text
        except Exception:  # noqa: BLE001
            text = ""
        detail = sanitize_diagnostics(f"HTTP {status}: {text[:300]}")
        if status == 429:
            raise RateLimited(retry_after=_parse_retry_after(response), detail=detail)
        if status >= 500:
            raise TransientNetworkError(
                "iTunes Search временно недоступен. Попробуйте ещё раз.",
                detail=detail,
            )
        raise TunecrossingError(
            f"iTunes Search вернул неожиданный ответ (HTTP {status}).",
            code="unknown",
            detail=detail,
        )

    def search(
        self,
        term: str,
        *,
        country: str | None = None,
        storefront: str | None = None,
        limit: int = 25,
    ) -> list[Track]:
        """Поиск песен: term, media=music, entity=song, limit=25, country.

        Параметр attribute=songTerm намеренно не ставится: он сужал бы
        поиск только до названий песен, а запрос матчера — «исполнитель
        название» по всем полям.
        """
        resolved_country = _normalize_storefront(
            country or storefront or self.country
        )
        # iTunes отдаёт 429 раньше «20/мин» при пачечном поиске — повторяем
        # запрос после паузы (Retry-After или экспонента), а не падаем.
        for attempt in range(4):
            self._pace()
            response = self._client.request(
                "GET",
                self._resolve("/search"),
                params={
                    "term": str(term),
                    "media": "music",
                    "entity": "song",
                    "limit": limit,
                    "country": resolved_country,
                },
                headers={"Origin": MUSIC_WEB_URL, "Referer": MUSIC_WEB_URL + "/"},
            )
            try:
                self._raise_for_status(response)
            except RateLimited as exc:
                if attempt == 3:
                    raise
                retry_after = getattr(exc, "retry_after", None)
                wait = (
                    float(retry_after)
                    if retry_after is not None
                    else min(self.min_interval * (2 ** attempt), 60.0)
                )
                self._sleep(max(wait, 0.0))
                continue
            return parse_itunes_search_results(_response_json(response))
        raise RateLimited(  # pragma: no cover — недостижимо (attempt==3 бросает выше)
            retry_after=self.min_interval, detail="iTunes Search: 429 после повторов")

    parse_results = staticmethod(parse_itunes_search_results)

    def search_track(self, track: Track) -> list[Track]:
        """Запрос «исполнитель название» по треку-источнику."""
        parts = [*(track.artists or ()), track.title]
        query = " ".join(part for part in parts if part).strip()
        return self.search(query)

    def search_catalog(self, query: Track | str) -> list[Track]:
        """Совместимый вход: Track → «исполнитель название», str → как есть."""
        if isinstance(query, Track):
            return self.search_track(query)
        return self.search(str(query))


# ---------------------------------------------------------------------------
# AppleAuthStrategy: видимый браузер, media-user-token → keyring
# ---------------------------------------------------------------------------


def _default_profile_dir() -> Path:
    configured = os.environ.get("TUNECROSSING_DATA_DIR") or os.environ.get(
        "LOCALAPPDATA"
    )
    if configured:
        return Path(configured) / "tunecrossing" / "profiles" / "apple"
    return Path.home() / ".tunecrossing" / "profiles" / "apple"


class AppleAuthStrategy(AuthStrategy):
    """Вход в Apple Music в видимом установленном Chrome/Edge (Playwright).

    Пользователь входит своим Apple ID (и проходит 2FA) только на
    настоящей странице music.apple.com в настоящем браузере; стратегия
    поллит `context.cookies()` и забирает cookie ``media-user-token``
    в keyring (`TokenStore`, service ``tunecrossing``, ключ
    ``apple-music-user-token``). Анонимный bearer тут же собирается
    скрейпом публичного JS (не фатально при неудаче) и обновляется
    заново один раз при 401 через `refresh_bearer` (проводку в клиент
    делает `AppleMusicService`).

    Playwright импортируется лениво внутри `login()` — модуль безопасно
    импортируется без установленного playwright. Persistent-профиль
    (каталог на диске пользователя) здесь не стирается: полный wipe —
    отдельное действие приложения «Выйти и удалить все данные»
    (ARCHITECTURE §4.2/§10); `logout()` чистит только keyring и память.
    """

    def __init__(
        self,
        token_store: Any = None,
        *,
        store: Any = None,
        profile_dir: str | Path | None = None,
        user_data_dir: str | Path | None = None,
        profile_path: str | Path | None = None,
        music_user_token: str | None = None,
        bearer: str | None = None,
        storefront: str = DEFAULT_STOREFRONT,
        sleeper: Callable[[float], None] | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
        poll_interval: float = 2.0,
        login_timeout: float | None = 300.0,
        timeout: float | None = None,
        http_client: Any = None,
        client_get: Any = None,
        bearer_fetcher: Callable[..., Any] | None = None,
        sync_playwright_factory: Callable[[], Any] | None = None,
        playwright_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.token_store: Any = (
            token_store if token_store is not None else store
        ) or KeyringTokenStore()
        resolved_profile = profile_dir or user_data_dir or profile_path
        self.profile_dir = (
            Path(resolved_profile) if resolved_profile else _default_profile_dir()
        )
        self.storefront = _normalize_storefront(storefront)
        self.poll_interval = float(poll_interval)
        self.login_timeout = timeout if timeout is not None else login_timeout
        self._sleep = sleeper or sleep or time.sleep
        self._clock = clock or time.monotonic
        self._music_user_token = music_user_token
        self._bearer = bearer
        self._http_client = http_client
        self._client_get = client_get
        self._bearer_fetcher = bearer_fetcher
        self._sync_playwright_factory = (
            sync_playwright_factory or playwright_factory
        )

    # -- свойства сессии --------------------------------------------------------
    @property
    def music_user_token(self) -> str | None:
        if self._music_user_token:
            return self._music_user_token
        stored = _store_get(
            self.token_store, TOKEN_STORE_SERVICE, MUSIC_USER_TOKEN_KEY
        )
        if stored:
            self._music_user_token = stored
        return self._music_user_token

    @property
    def bearer(self) -> str | None:
        return self._bearer

    @property
    def is_signed_in(self) -> bool:
        return self.music_user_token is not None

    @property
    def display_name(self) -> str | None:
        # Подтверждённой формы персонального имени в amp-api нет
        # (UNVERIFIED): возвращаем None, UI показывает имя сервиса.
        return None

    # -- bearer ------------------------------------------------------------------
    def refresh_bearer(self, client_get: Any = None, **kwargs: Any) -> str | None:
        """Пересобрать анонимный bearer скрейпом; None при неудаче (не падает)."""
        token: Any = None
        if client_get is None and self._bearer_fetcher is not None:
            try:
                token = self._bearer_fetcher()
            except TypeError:
                try:
                    token = self._bearer_fetcher(
                        self._client_get or self._http_client
                    )
                except Exception:  # noqa: BLE001
                    token = None
            except Exception:  # noqa: BLE001
                token = None
            if isinstance(token, str) and token:
                self._bearer = token
                return token
            token = None
        fetched = fetch_bearer_from_web(
            client_get if client_get is not None else self._client_get,
            client=self._http_client if client_get is None else None,
            **kwargs,
        )
        if fetched:
            self._bearer = fetched
        return fetched

    def ensure_bearer(self) -> str | None:
        return self._bearer or self.refresh_bearer()

    # -- вход ---------------------------------------------------------------------
    def login(self) -> str | None:
        """Видимый вход на music.apple.com; вернуть display_name (None).

        Playwright импортируется здесь лениво. Каналы браузера — сначала
        ``chrome``, затем ``msedge`` (установленные браузеры пользователя,
        без скачивания Chromium). Persistent-профиль — `profile_dir`.
        Поллинг кук идёт до `login_timeout`; сон между опросами —
        инжектируемый sleeper.
        """
        if self._sync_playwright_factory is not None:
            playwright_cm = self._sync_playwright_factory()
        else:
            try:
                from playwright.sync_api import sync_playwright
            except Exception as exc:  # noqa: BLE001
                raise BrowserMissingError(
                    "Нужен установленный браузер Edge или Chrome, "
                    "а Playwright не установлен.",
                    detail=f"playwright import failed: {type(exc).__name__}",
                ) from exc
            playwright_cm = sync_playwright()

        music_user_token: str | None = None
        with playwright_cm as playwright:
            context: Any = None
            last_error: Exception | None = None
            for channel in ("chrome", "msedge"):
                try:
                    context = playwright.chromium.launch_persistent_context(
                        user_data_dir=str(self.profile_dir),
                        headless=False,
                        channel=channel,
                    )
                    break
                except Exception as exc:  # noqa: BLE001 — пробуем следующий канал
                    last_error = exc
                    context = None
            if context is None:
                raise BrowserMissingError(
                    "Нужен установленный браузер Edge или Chrome: "
                    "не удалось открыть ни Chrome, ни Edge.",
                    detail=(
                        f"launch failed: {type(last_error).__name__}"
                        if last_error is not None
                        else "launch failed"
                    ),
                )
            try:
                pages = getattr(context, "pages", None) or []
                page = pages[0] if pages else context.new_page()
                try:
                    page.goto(
                        MUSIC_WEB_URL + "/",
                        wait_until="domcontentloaded",
                    )
                except TypeError:
                    page.goto(MUSIC_WEB_URL + "/")
                deadline = None
                if self.login_timeout is not None:
                    deadline = self._clock() + float(self.login_timeout)
                while True:
                    try:
                        cookies = context.cookies()
                    except Exception:  # noqa: BLE001 — контекст ещё открывается
                        cookies = []
                    music_user_token = find_media_user_token(cookies)
                    if music_user_token:
                        break
                    if deadline is not None and self._clock() >= deadline:
                        raise TunecrossingError(
                            "Не удалось завершить вход в Apple Music в браузере: "
                            "токен входа не появился. Попробуйте ещё раз.",
                            code="auth_expired",
                            detail="login polling timed out before media-user-token",
                        )
                    self._sleep(self.poll_interval)
            finally:
                try:
                    context.close()
                except Exception:  # noqa: BLE001
                    pass
        if not music_user_token:
            raise TunecrossingError(
                "Не удалось завершить вход в Apple Music в браузере.",
                code="auth_expired",
            )
        _store_set(
            self.token_store,
            TOKEN_STORE_SERVICE,
            MUSIC_USER_TOKEN_KEY,
            music_user_token,
        )
        self._music_user_token = music_user_token
        # Bearer в момент логина — best effort: неудача не отменяет вход,
        # клиент позже обновит его один раз при 401.
        try:
            self.refresh_bearer()
        except Exception:  # noqa: BLE001
            self._bearer = None
        return self.display_name

    def restore(self) -> bool:
        """Восстановить MUT из TokenStore/памяти без браузера и сети."""
        return self.music_user_token is not None

    def logout(self) -> None:
        """Очистить keyring и память. Persistent-профиль не стирается:

        полный wipe профиля — отдельное действие приложения
        «Выйти и удалить все данные» (ARCHITECTURE §4.2).
        """
        _store_delete(
            self.token_store, TOKEN_STORE_SERVICE, MUSIC_USER_TOKEN_KEY
        )
        self._music_user_token = None
        self._bearer = None


# ---------------------------------------------------------------------------
# AppleMusicService: MusicService поверх amp-api + iTunes Search
# ---------------------------------------------------------------------------


def _auth_value(auth: Any, *names: str) -> Any:
    if auth is None:
        return None
    for name in names:
        value = getattr(auth, name, None)
        if callable(value):
            try:
                value = value()
            except Exception:  # noqa: BLE001
                continue
        if value:
            return value
    return None


class AppleMusicService(MusicService):
    """Адаптер Apple Music (ADR-007): чтение/поиск/запись через веб-сессию.

    Capabilities: чтение своей библиотеки (запись гейтится подпиской —
    `write_needs_subscription=True`), чтение публичного плейлиста по
    ссылке без логина, поиск по каталогу, создание плейлистов и
    добавление треков, добавление в избранное (только ADD).
    """

    name = "apple"
    display_name_ru = "Apple Music"
    display_name_en = "Apple Music"

    def __init__(
        self,
        auth: AuthStrategy | None = None,
        *,
        amp_client: Any = None,
        itunes_client: Any = None,
        bearer: str | None = None,
        music_user_token: str | None = None,
        client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        storefront: str = DEFAULT_STOREFRONT,
        sleep: Callable[[float], None] | None = None,
        sleeper: Callable[[float], None] | None = None,
        itunes_sleeper: Callable[[float], None] | None = None,
        itunes_min_interval: float | None = None,
        **_extra: Any,
    ) -> None:
        super().__init__(auth=auth)
        self.storefront = _normalize_storefront(storefront)
        self.capabilities = Capabilities(
            read_library=True,
            read_public_link=True,
            search=True,
            write_playlists=True,
            write_likes=True,
            write_needs_subscription=True,
            file_import_hint=False,
        )
        self._last_warning: TunecrossingError | None = None
        auth_mut = _auth_value(auth, "music_user_token", "media_user_token")
        auth_bearer = _auth_value(auth, "bearer")
        refresher = getattr(auth, "refresh_bearer", None)
        self._amp_explicit = amp_client is not None
        if amp_client is not None:
            self._amp_client: Any = amp_client
        else:
            self._amp_client = AppleAmpClient(
                bearer=bearer or auth_bearer,
                music_user_token=music_user_token or auth_mut,
                client=client,
                transport=transport,
                storefront=self.storefront,
                sleep=sleep,
                sleeper=sleeper,
                bearer_refresher=refresher if callable(refresher) else None,
            )
        self._initial_credentials = bool(
            bearer or music_user_token or auth_mut or auth_bearer
        )
        if itunes_client is not None:
            self._itunes_client: Any = itunes_client
        else:
            itunes_kwargs: dict[str, Any] = {"storefront": self.storefront}
            if transport is not None:
                itunes_kwargs["transport"] = transport
            if itunes_sleeper is not None:
                itunes_kwargs["sleeper"] = itunes_sleeper
            if itunes_min_interval is not None:
                itunes_kwargs["min_interval"] = itunes_min_interval
            self._itunes_client = ITunesSearchClient(**itunes_kwargs)

    # -- служебное ---------------------------------------------------------------
    @property
    def last_warning(self) -> TunecrossingError | None:
        return self._last_warning

    last_favorites_warning = last_warning

    @property
    def is_signed_in(self) -> bool:
        if self.auth is not None:
            try:
                return bool(self.auth.is_signed_in)
            except Exception:  # noqa: BLE001
                pass
        return bool(
            _auth_value(self.auth, "music_user_token")
            or getattr(self._amp_client, "music_user_token", None)
        )

    def _amp(self) -> Any:
        amp = self._amp_client
        if amp is None:
            raise TunecrossingError("Клиент Apple Music не настроен.")
        # Синхронизация секретов из auth-стратегии — только память/keyring,
        # без сети: MUT мог появиться после создания сервиса.
        mut = _auth_value(self.auth, "music_user_token", "media_user_token")
        if mut:
            try:
                amp.music_user_token = mut
            except Exception:  # noqa: BLE001
                pass
        auth_bearer = _auth_value(self.auth, "bearer")
        if auth_bearer:
            try:
                amp.bearer = auth_bearer
            except Exception:  # noqa: BLE001
                pass
        refresher = getattr(self.auth, "refresh_bearer", None)
        if callable(refresher) and getattr(amp, "_bearer_refresher", None) is None:
            try:
                amp._bearer_refresher = refresher
            except Exception:  # noqa: BLE001
                pass
        return amp

    def _amp_configured_for_isrc(self) -> bool:
        amp = self._amp_client
        if amp is None:
            return False
        if self._amp_explicit or self._initial_credentials:
            return True
        if getattr(amp, "bearer", None) or getattr(amp, "music_user_token", None):
            return True
        return bool(
            _auth_value(self.auth, "music_user_token", "bearer")
            or callable(getattr(self.auth, "refresh_bearer", None))
        )

    def account_name(self) -> str | None:
        """Персональное имя аккаунта — None (форма ответа UNVERIFIED).

        Метод дешёвый и без сети: факт входа даёт `is_signed_in`
        (наличие MUT), подпись в UI — имя сервиса «Apple Music» как
        fallback (display_name_ru/en). Реальный зонд витрины — отдельный
        `get_storefront()`/`probe_account()` ниже (GET /v1/me/storefront).
        """
        return None

    def get_storefront(self) -> str | None:
        """GET /v1/me/storefront через amp-клиент (зонд, без обещания имени)."""
        getter = getattr(self._amp(), "get_storefront", None)
        if not callable(getter):
            return None
        value = getter()
        return _normalize_storefront(str(value)) if value else None

    def probe_account(self) -> dict[str, Any]:
        """{"name": None, "storefront": ..., "signed_in": bool} — см. клиент."""
        amp = self._amp()
        info_getter = getattr(amp, "get_account_info", None)
        if callable(info_getter):
            return dict(info_getter())
        return {
            "name": None,
            "storefront": self.get_storefront(),
            "signed_in": self.is_signed_in,
        }

    # -- чтение --------------------------------------------------------------------
    def list_playlists(self) -> list[PlaylistRef]:
        return list(self._amp().list_library_playlists())

    def read_liked_tracks(self) -> list[Track]:
        """Чтение избранного; форма GET favorites живьём UNVERIFIED.

        Сначала GET /v1/me/favorites (фильтр songs), при 404 —
        GET /v1/me/library/songs как ближайший подтверждённый library-чтение.
        """
        amp = self._amp()
        getter = getattr(amp, "get_favorite_tracks", None)
        if callable(getter):
            try:
                return list(getter())
            except ServiceNotFoundError:
                fallback = getattr(amp, "get_library_songs", None)
                if callable(fallback):
                    return list(fallback())
                raise
        fallback = getattr(amp, "get_library_songs", None)
        if callable(fallback):
            return list(fallback())
        raise self._unsupported("чтение любимых треков")

    def read_public_link(self, url: str) -> Playlist:
        """Публичный плейлист по ссылке: каталог pl.* с анонимным bearer.

        Имя плейлиста: slug из ссылки (человекочитаемый), иначе общее —
        детали каталога отдельным запросом не тянутся намеренно.
        """
        parsed = parse_apple_link(url, default_storefront=self.storefront)
        if parsed is None:
            raise ValidationError(
                "Похоже, это не ссылка на плейлист Apple Music. "
                "Нужна ссылка вида music.apple.com/.../playlist/.../pl...."
            )
        tracks = self._amp().get_catalog_playlist_tracks(
            parsed.playlist_id, storefront=parsed.storefront
        )
        name = (
            parsed.slug.replace("-", " ").strip()
            if parsed.slug
            else "Плейлист Apple Music"
        ) or "Плейлист Apple Music"
        return Playlist(
            id=parsed.playlist_id,
            name=name,
            tracks=list(tracks),
            source="apple",
        )

    def read_playlist(self, ref_or_link: PlaylistRef | str) -> Playlist:
        if isinstance(ref_or_link, PlaylistRef):
            target = ref_or_link.id
            name = ref_or_link.name
            if str(target).startswith("pl."):
                tracks = self._amp().get_catalog_playlist_tracks(
                    str(target), storefront=self.storefront
                )
            else:
                tracks = self._amp().get_library_playlist_tracks(str(target))
            return Playlist(
                id=str(target),
                name=name or "Плейлист Apple Music",
                tracks=list(tracks),
                source="apple",
            )
        raw = str(ref_or_link)
        if parse_apple_link(raw, default_storefront=self.storefront) is not None:
            return self.read_public_link(raw)
        if raw.startswith("pl."):
            tracks = self._amp().get_catalog_playlist_tracks(
                raw, storefront=self.storefront
            )
            return Playlist(
                id=raw,
                name="Плейлист Apple Music",
                tracks=list(tracks),
                source="apple",
            )
        tracks = self._amp().get_library_playlist_tracks(raw)
        return Playlist(
            id=raw,
            name="Плейлист Apple Music",
            tracks=list(tracks),
            source="apple",
        )

    # -- поиск ------------------------------------------------------------------------
    @staticmethod
    def _query_variants(query: Track) -> list[str]:
        """Тексты запросов для amp-search: оригинал → чистки (скобки, *, префиксы)."""
        artists = [str(a) for a in (query.artists or ()) if str(a).strip()]
        title = str(query.title or "")

        def build(arts: list[str], tit: str) -> str:
            return " ".join(p for p in (*arts, tit) if p and p.strip()).strip()

        clean_title = " ".join(re.sub(r"\s*\(.*?\)\s*", " ", title).replace("*", "").split())
        clean_artists = [
            a.split(" - ")[-1].strip() if " - " in a else a for a in artists
        ]
        variants: list[str] = []
        for arts, tit in (
            (artists, title),
            (artists, clean_title),
            (clean_artists, clean_title),
            (clean_artists, title),
        ):
            text = build(arts, tit)
            if text and text not in variants:
                variants.append(text)
        return variants

    def _search_itunes(self, query: Track) -> list[Track]:
        client = self._itunes_client
        if client is None:
            return []
        for method_name in ("search_catalog", "search_track", "search"):
            method = getattr(client, method_name, None)
            if not callable(method):
                continue
            if method_name == "search":
                query_text = " ".join(
                    part
                    for part in (*(query.artists or ()), query.title)
                    if part
                ).strip()
                try:
                    return list(method(query_text) or [])
                except TypeError:
                    return list(method(query) or [])
            return list(method(query) or [])
        return []

    def search_catalog(self, query: Track) -> list[Track]:
        """amp-search с сессией — основной; iTunes — только фолбэк без сессии.

        Живой тест 2026-12-16: iTunes US отдавал 0 кандидатов для треков,
        которые amp-search находит точно (SODA LUV, BONES, JEEMBO, OG Buda…).
        SessionExpired пробрасывается наружу (нужен перелогин), прочие ошибки
        amp деградируют в iTunes.
        """
        if self._amp_configured_for_isrc():
            amp = self._amp()
            if query.isrc:
                try:
                    found = list(amp.search_isrc(str(query.isrc)))
                    if found:
                        return found
                except SessionExpired:
                    raise
                except TunecrossingError:
                    pass
            amp_search = getattr(amp, "search_catalog", None)
            if callable(amp_search):
                # Варианты запроса сливаются: живой тест показал, что запрос
                # "CMW - Compton's Most Wanted …" возвращает чужие треки, а
                # чистый "Compton's Most Wanted …" — точный; одного непустого
                # ответа мало, матчер выбирает по скору из всех вариантов.
                merged: list[Track] = []
                seen_ids: set[str] = set()
                for variant in self._query_variants(query):
                    try:
                        found = list(amp_search(variant))
                    except SessionExpired:
                        raise
                    except TunecrossingError:
                        break
                    for track in found:
                        key = track.source_id or f"{track.artists}|{track.title}"
                        if key not in seen_ids:
                            seen_ids.add(key)
                            merged.append(track)
                if merged:
                    return merged
        return self._search_itunes(query)

    # -- запись -------------------------------------------------------------------------
    def create_playlist(self, name: str) -> str:
        return str(self._amp().create_playlist(str(name)))

    def add_tracks(self, playlist_id: str, tracks: Iterable[Track]) -> None:
        """Треки назначения → apple_id из extra, иначе source_id."""
        ids = _ids_from_tracks(list(tracks))
        if ids:
            self._amp().add_tracks(str(playlist_id), ids)

    def like_tracks(self, tracks: Iterable[Track]) -> None:
        """Добавить в избранное (favorites ADD only, удаления не существует).

        FavoritesWarning (404 у части аккаунтов) перехватывается:
        сохраняется в `last_warning`, издаётся как UserWarning, операция
        не падает. Остальные ошибки (40015/сессия/429) пробрасываются.
        """
        ids = _ids_from_tracks(list(tracks))
        if not ids:
            return
        amp = self._amp()
        adder = getattr(amp, "add_favorite", None) or getattr(
            amp, "add_favorites", None
        )
        if not callable(adder):
            raise self._unsupported("добавление в любимые")
        try:
            adder(ids)
        except FavoritesWarning as warning_error:
            self._last_warning = warning_error
            warnings.warn(str(warning_error), UserWarning, stacklevel=2)

    # -- готовность записи ---------------------------------------------------------------
    def probe_subscription(self) -> bool:
        """Лёгкая проверка подписки перед записью (без мутаций)."""
        if not self.is_signed_in and not getattr(
            self._amp_client, "music_user_token", None
        ):
            raise SessionExpired(
                "Снова нужен вход в Apple Music перед записью.",
                detail="probe_subscription without Music-User-Token",
            )
        return bool(self._amp().probe_subscription())

    def check_write_readiness(self) -> None:
        """Preflight записи: вход жив и подписка не противоречит 40015."""
        self.probe_subscription()
