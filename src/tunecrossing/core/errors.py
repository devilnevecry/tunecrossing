"""Типизированные ошибки Tunecrossing и санитайзер диагностики.

Каждая ошибка несёт человеческие сообщения RU/EN и подсказку пользователю.
Технические детали (коды, HTTP) — только под «Подробнее» в UI (UX §11).
Диагностика никогда не содержит токенов и секретов: ``sanitize_diagnostics``
редактирует их в ``***`` перед копированием/логом (ARCHITECTURE §10, ADR-012).
"""

from __future__ import annotations

import re
from typing import Any

# code -> (message_ru, message_en, hint_ru, hint_en)
ERROR_MESSAGES: dict[str, tuple[str, str, str, str]] = {
    "unknown": (
        "Что-то пошло не так",
        "Something went wrong",
        "Попробуйте ещё раз. Если не помогает — скопируйте диагностику и пришлите нам.",
        "Try again. If it keeps failing, copy the diagnostics and send it to us.",
    ),
    "auth_expired": (
        "Снова нужен вход",
        "Please sign in again",
        "Войдите ещё раз в официальном окне браузера — перенос продолжится с того же места.",
        "Sign in again in the official browser window — the transfer will resume where it stopped.",
    ),
    "subscription_required": (
        "Нужна подписка Apple Music",
        "An Apple Music subscription is required",
        "Для переноса в Apple Music нужна активная подписка или пробный период. "
        "Читать и искать можно и без подписки.",
        "Transferring to Apple Music requires an active subscription or trial. "
        "Reading and searching work without one.",
    ),
    "geo_blocked": (
        "Яндекс Музыка недоступна в вашем регионе",
        "Yandex Music is unavailable in your region",
        "Попробуйте сменить регион или VPN там, где вы обычно слушаете музыку.",
        "Try switching region or VPN where you usually listen to music.",
    ),
    "rate_limited": (
        "Сервис просит подождать",
        "The service asked us to slow down",
        "Мы замедлились и продолжим сами через короткое время.",
        "We slowed down and will continue shortly on our own.",
    ),
    "transient_network": (
        "Не получилось связаться с сервисом",
        "Could not reach the service",
        "Проверьте интернет и попробуйте ещё раз — уже сделанное не потеряется.",
        "Check your connection and try again — finished work is not lost.",
    ),
    "service_not_found": (
        "Похоже, этот плейлист закрыт или ссылка устарела",
        "This playlist looks private or the link is outdated",
        "Проверьте, что ссылка публичная, и попробуйте ещё раз.",
        "Check that the link is public and try again.",
    ),
    "validation": (
        "Не получилось прочитать входные данные",
        "Could not read the input",
        "Проверьте ссылку или файл и попробуйте ещё раз.",
        "Check the link or file and try again.",
    ),
    "unsupported_action": (
        "Это действие здесь не поддерживается",
        "This action is not supported here",
        "Сервис не разрешает такую операцию. Мы честно покажем только доступные действия.",
        "The service does not allow this operation. We only show actions it supports.",
    ),
    "parse_error": (
        "Не получилось прочитать файл",
        "Could not read the file",
        "Проверьте, что это файл списка треков: текст (.txt), таблица (.csv), "
        "JSON (.json), список воспроизведения (.m3u/.m3u8) или библиотека iTunes (.xml).",
        "Check that this is a track list: text (.txt), spreadsheet (.csv), "
        "JSON (.json), playlist file (.m3u/.m3u8) or iTunes library (.xml).",
    ),
    "browser_missing": (
        "Нужен установленный браузер Edge или Chrome",
        "An installed Edge or Chrome browser is required",
        "Мы открываем официальный сайт сервиса в настоящем браузере. "
        "Установите Edge или Chrome и попробуйте ещё раз.",
        "We open the official service site in a real browser. "
        "Install Edge or Chrome and try again.",
    ),
}


def message_for(code: str, lang: str = "ru") -> str:
    """Человеческое сообщение по коду ошибки."""
    ru, en, _hint_ru, _hint_en = ERROR_MESSAGES.get(code, ERROR_MESSAGES["unknown"])
    return en if lang == "en" else ru


def hint_for(code: str, lang: str = "ru") -> str:
    """Подсказка пользователю по коду ошибки."""
    _ru, _en, hint_ru, hint_en = ERROR_MESSAGES.get(code, ERROR_MESSAGES["unknown"])
    return hint_en if lang == "en" else hint_ru


class TunecrossingError(Exception):
    """Базовая ошибка приложения с человеческими сообщениями RU/EN."""

    code: str = "unknown"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        hint: str | None = None,
        detail: str | None = None,
    ) -> None:
        if code is not None:
            self.code = code
        self._message_override = message
        self._hint_override = hint
        self.detail = detail
        super().__init__(self.message_ru)

    @property
    def message_ru(self) -> str:
        if self._message_override:
            return self._message_override
        return message_for(self.code, "ru")

    @property
    def message_en(self) -> str:
        return message_for(self.code, "en")

    @property
    def hint(self) -> str:
        """Подсказка пользователю (по умолчанию русская, язык интерфейса RU-first)."""
        if self._hint_override:
            return self._hint_override
        return hint_for(self.code, "ru")

    @property
    def hint_ru(self) -> str:
        return self.hint

    @property
    def hint_en(self) -> str:
        return hint_for(self.code, "en")

    def to_human(self, lang: str = "ru") -> str:
        """Сообщение для выбранного языка."""
        return self.message_en if lang == "en" else self.message_ru

    def __str__(self) -> str:
        return self.message_ru


class AuthExpiredError(TunecrossingError):
    code = "auth_expired"


class SubscriptionRequiredError(TunecrossingError):
    code = "subscription_required"


class GeoBlockedError(TunecrossingError):
    code = "geo_blocked"


class RateLimitedError(TunecrossingError):
    code = "rate_limited"

    def __init__(
        self,
        message: str | None = None,
        *,
        retry_after: float | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class TransientNetworkError(TunecrossingError):
    code = "transient_network"


class ServiceNotFoundError(TunecrossingError):
    code = "service_not_found"


class ValidationError(TunecrossingError):
    code = "validation"


class UnsupportedAction(TunecrossingError):
    code = "unsupported_action"


class UnsupportedCapabilityError(UnsupportedAction):
    """Синоним UnsupportedAction из ARCHITECTURE §7.3."""

    pass


class BrowserMissingError(TunecrossingError):
    code = "browser_missing"


#: Секреты и токены в диагностике редактируются в «***».
_SANITIZE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization: Bearer <token> / Authorization: <token>
    (
        re.compile(r"(?i)\b(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s\"',;]+"),
        r"\1***",
    ),
    # Bearer <token> где угодно
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9_\-\.=+/]{8,}"), r"\1***"),
    # Cookie: ... / Set-Cookie: ... (до конца строки — fail-safe для диагностики)
    (re.compile(r"(?i)\b((?:set-)?cookie\s*:[ \t]*)[^\r\n]*"), r"\1***"),
    # Cookie=<value> без заголовка (в логах и URL)
    (re.compile(r"(?i)\b((?:set-)?cookie\s*[:=]\s*)[^\s\"',;]+"), r"\1***"),
    # Ключ=значение / "ключ": "значение" для известных секретных ключей
    (
        re.compile(
            r"(?i)\b(access_token|refresh_token|id_token|media[-_]user[-_]token"
            r"|client[-_]token|sp_dc|password|passwd|secret|api[-_]?key)"
            r"(\s*[:=]\s*[\"']?)[^\s\"',;&]+"
        ),
        r"\1\2***",
    ),
    # JWT: eyJ.... .... ....
    (
        re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"),
        "***",
    ),
    # Пути с именем пользователя: C:\Users\<name>\... и /home/<name>/...
    (re.compile(r"([A-Za-z]:\\Users\\)[^\\/ \t\"']+"), r"\1***"),
    (re.compile(r"(/home/)[^/ \t\"']+"), r"\1***"),
)


def sanitize_diagnostics(text: str) -> str:
    """Убрать из диагностического текста токены, куки и иные секреты.

    Редактирует в ``***``: заголовки ``Authorization``/``Cookie``/``Set-Cookie``,
    значения ``Bearer ...``, поля вида ``access_token=...``, JWT (``eyJ...``),
    ``sp_dc=...`` и имена пользователей в путях. Остальной текст не меняется.
    """
    if not text:
        return text
    result = text
    for pattern, replacement in _SANITIZE_RULES:
        result = pattern.sub(replacement, result)
    return result
