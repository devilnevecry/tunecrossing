"""Мост UI ↔ Python для pywebview (``js_api``): тонкий адаптер без секретов.

Каждый публичный метод ``Api`` возвращает JSON-сериализуемый результат.
Успех — словарь с ``ok: true`` и полезными ключами, ошибка —
``{"ok": false, "error": {"code", "message_ru", "message_en", "hint_ru"}}``
(``TunecrossingError`` → структурированная ошибка, неожиданная ошибка →
общее русское сообщение; диагностический текст всегда проходит
``sanitize_diagnostics``). Исключения: ``transfer_report_csv`` и
``copy_diagnostics`` возвращают plain-строку при успехе (по контракту шага).

Фабрика сервисов инжектируется (``service_factory(name, ctx)``); по умолчанию
используется ``tunecrossing.app.make_service`` лениво, чтобы импорт моста не
тянул браузерный стек. Долгие операции (вход, перенос) идут в фоновых потоках;
состояние входа/переноса читается поллингом ``auth_status``/``transfer_status``.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tunecrossing import __version__
from tunecrossing.core.errors import (
    TunecrossingError,
    ValidationError,
    sanitize_diagnostics,
)
from tunecrossing.core.models import MatchCandidate, Playlist, Track
from tunecrossing.storage.db import ItemStatus, Journal

REAL_SERVICES = ("yandex", "spotify", "apple")
SERVICE_IDS = ("yandex", "spotify", "apple", "demo")


def _cache_namespace(service_name: str) -> str:
    """Неймспейс кэша матчера; версия — после смены поискового бэкенда Apple.

    Старые iTunes-кэши содержали ложные not_found (2026-12-16): amp-search
    находит эти треки, поэтому кэш Apple живёт под новым ключом.
    """
    name = str(service_name or "")
    return f"{name}:amp-search-v1" if name == "apple" else name

_SERVICE_NAMES = {
    "yandex": ("Яндекс Музыка", "Yandex Music"),
    "spotify": ("Spotify", "Spotify"),
    "apple": ("Apple Music", "Apple Music"),
    "demo": ("Демо-режим", "Demo"),
}
# Статические capabilities настоящих адаптеров (фолбэк, если сервис не создан);
# apple требует подписку на запись.
_SERVICE_CAPS = {
    "yandex": {
        "read_library": True, "read_public_link": True, "search": True,
        "write_playlists": True, "write_likes": True,
        "write_needs_subscription": False, "file_import_hint": False,
    },
    "spotify": {
        "read_library": True, "read_public_link": True, "search": True,
        "write_playlists": True, "write_likes": True,
        "write_needs_subscription": False, "file_import_hint": False,
    },
    "apple": {
        "read_library": True, "read_public_link": True, "search": True,
        "write_playlists": True, "write_likes": True,
        "write_needs_subscription": True, "file_import_hint": False,
    },
    "demo": {
        "read_library": True, "read_public_link": True, "search": True,
        "write_playlists": True, "write_likes": True,
        "write_needs_subscription": False, "file_import_hint": True,
    },
}
_GENERIC_RU = "Что-то пошло не так. Попробуйте ещё раз."
_GENERIC_EN = "Something went wrong. Please try again."


class _PreviewCancelled(Exception):
    """Отмена пользователем идущей проверки (шаг 5)."""


def track_to_dict(track: Track) -> dict[str, Any]:
    """Track → JSON-словарь (``Track.to_dict``)."""
    return track.to_dict()


def track_from_dict(data: dict[str, Any]) -> Track:
    """JSON-словарь → Track; обёртка ``{"track": {...}}`` разворачивается."""
    if isinstance(data, dict) and isinstance(data.get("track"), dict):
        data = data["track"]
    return Track.from_dict(data)


def _caps_to_dict(caps: Any) -> dict[str, bool]:
    return {
        "read_library": bool(getattr(caps, "read_library", False)),
        "read_public_link": bool(getattr(caps, "read_public_link", False)),
        "search": bool(getattr(caps, "search", False)),
        "write_playlists": bool(getattr(caps, "write_playlists", False)),
        "write_likes": bool(getattr(caps, "write_likes", False)),
        "write_needs_subscription": bool(getattr(caps, "write_needs_subscription", False)),
        "file_import_hint": bool(getattr(caps, "file_import_hint", False)),
    }


def _version_tuple(value: str) -> tuple[int, ...]:
    text = str(value or "").strip().lstrip("vV")
    parts: list[int] = []
    for chunk in text.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


@dataclass
class ServiceContext:
    """Контекст фабрики сервисов для моста (совместим с ``app.ServiceContext``)."""

    data_dir: Path
    profiles_dir: Path
    journal: Any = None
    yandex_token_store: Any = None
    apple_token_store: Any = None
    spotify_transport: Any = None
    yandex_transport: Any = None
    apple_transport: Any = None


class Api:
    """Объект ``js_api`` окна pywebview."""

    # -- инициализация ---------------------------------------------------------
    def __init__(
        self,
        data_dir: Path | str | None = None,
        *,
        journal: Journal | None = None,
        service_factory: Callable[[str, Any], Any] | None = None,
        update_fetcher: Callable[[str], Any] | None = None,
        version: str | None = None,
    ) -> None:
        self._factory = service_factory
        self._update_fetcher = update_fetcher
        self._version = version or __version__
        if data_dir is not None:
            self._data_dir = Path(data_dir)
        else:
            from tunecrossing.app import app_data_dir

            self._data_dir = app_data_dir()
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._journal = journal
        self._services: dict[str, Any] = {}
        self._services_lock = threading.Lock()
        self._auth_state: dict[str, dict[str, Any]] = {}
        self._auth_cancel: dict[str, threading.Event] = {}
        self._jobs: dict[int, dict[str, Any]] = {}
        self._transfers: dict[int, dict[str, Any]] = {}
        self._transfers_lock = threading.Lock()
        self._previews: dict[int, dict[str, Any]] = {}
        self._previews_lock = threading.Lock()
        self._preview_seq = 0
        self._active_preview: int | None = None
        self._last_error_text = ""
        from tunecrossing.app import load_settings

        self._settings = load_settings(self._settings_file())

    # -- служебное -------------------------------------------------------------
    def _settings_file(self) -> Path:
        return self._data_dir / "settings.json"

    def _journal_db_path(self) -> Path:
        return self._data_dir / "tunecrossing.db"

    def _get_journal(self) -> Journal:
        if self._journal is None:
            self._journal = Journal(str(self._journal_db_path()))
        return self._journal

    def _ctx(self) -> ServiceContext:
        return ServiceContext(
            data_dir=self._data_dir,
            profiles_dir=self._data_dir / "profiles",
            journal=self._get_journal(),
        )

    def _get_service(self, name: str) -> Any:
        key = str(name or "").strip().lower()
        with self._services_lock:
            if key in self._services:
                return self._services[key]
            factory = self._factory
            if factory is None:
                from tunecrossing.app import make_service

                factory = make_service
            service = factory(key, self._ctx())
            self._services[key] = service
            return service

    def _signed_in(self, service: Any) -> tuple[bool, str | None]:
        auth = getattr(service, "auth", None)
        if auth is None:
            return False, None
        try:
            signed = bool(auth.is_signed_in)
        except Exception:  # noqa: BLE001
            signed = False
        name: str | None = None
        if signed:
            try:
                name = auth.display_name or service.account_name()
            except Exception:  # noqa: BLE001
                name = None
        return signed, name

    def _error_dict(self, exc: BaseException) -> dict[str, Any]:
        if isinstance(exc, TunecrossingError):
            detail = sanitize_diagnostics(str(exc.detail or ""))
            self._last_error_text = sanitize_diagnostics(
                f"{exc.code}: {exc.message_ru} {detail}".strip()
            )
            return {
                "code": exc.code,
                "message_ru": sanitize_diagnostics(exc.message_ru),
                "message_en": sanitize_diagnostics(exc.message_en),
                "hint_ru": sanitize_diagnostics(exc.hint_ru),
            }
        raw = sanitize_diagnostics(str(exc) or exc.__class__.__name__)
        self._last_error_text = raw
        return {
            "code": "unknown",
            "message_ru": _GENERIC_RU,
            "message_en": _GENERIC_EN,
            "hint_ru": (
                "Попробуйте ещё раз. Если не помогает — "
                "скопируйте диагностику и пришлите нам."
            ),
        }

    def _fail(self, exc: BaseException, **extra: Any) -> dict[str, Any]:
        result: dict[str, Any] = {"ok": False, "error": self._error_dict(exc)}
        result.update(extra)
        return result

    def _consent_error(self, service: str) -> dict[str, Any]:
        error = {
            "code": "consent_required",
            "message_ru": (
                "Нужно согласие на неофициальный способ. "
                "Прочитайте условия и нажмите «Продолжить»."
            ),
            "message_en": (
                "Consent for the unofficial method is required. "
                "Read the terms and press Continue."
            ),
            "hint_ru": (
                "Нажмите «Продолжить» в блоке согласия или "
                "выберите «Только файловый режим»."
            ),
        }
        self._last_error_text = f"consent_required: {service}"
        return {"ok": False, "consent_required": True, "error": error}

    # -- bootstrap / настройки ---------------------------------------------------
    def get_bootstrap(self) -> dict[str, Any]:
        try:
            services: list[dict[str, Any]] = []
            # Демо — не часть продового UI; доступно только разработчику (env).
            include_demo = os.environ.get("TUNECROSSING_DEMO") == "1"
            for service_id in SERVICE_IDS:
                if service_id == "demo" and not include_demo:
                    continue
                name_ru, name_en = _SERVICE_NAMES.get(
                    service_id, (service_id, service_id)
                )
                caps = dict(_SERVICE_CAPS.get(service_id, {}))
                signed_in = False
                account_name: str | None = None
                try:
                    service = self._get_service(service_id)
                    # Авто-восстановление сохранённой сессии без браузера:
                    # только токеновые сервисы (Spotify открывает профиль —
                    # его restore делается по кнопке входа, не при старте).
                    if service_id in ("yandex", "apple"):
                        auth = getattr(service, "auth", None)
                        if auth is not None:
                            try:
                                if auth.restore():
                                    self._auth_state[service_id] = {
                                        "state": "signed_in",
                                        "account_name": getattr(
                                            auth, "display_name", None),
                                    }
                            except Exception:  # noqa: BLE001
                                pass
                    caps = _caps_to_dict(getattr(service, "capabilities", None))
                    display_ru = getattr(service, "display_name_ru", "") or name_ru
                    display_en = getattr(service, "display_name_en", "") or name_en
                    signed_in, account_name = self._signed_in(service)
                except Exception:  # noqa: BLE001 — bootstrap не падает из-за одного сервиса
                    display_ru, display_en = name_ru, name_en
                services.append({
                    "id": service_id,
                    "name_ru": display_ru,
                    "name_en": display_en,
                    "capabilities": caps,
                    "needs_consent": service_id in REAL_SERVICES,
                    "needs_subscription_for_write": bool(
                        caps.get("write_needs_subscription", False)
                    ),
                    "signed_in": signed_in,
                    "account_name": account_name,
                })
            return {
                "ok": True,
                "services": services,
                "settings": self._settings.to_dict(),
                "version": self._version,
                "demo_available": include_demo,
            }
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def set_consent(self, service: str, on: bool) -> dict[str, Any]:
        try:
            from tunecrossing.app import save_settings

            key = str(service or "").strip().lower()
            if key not in SERVICE_IDS:
                raise ValidationError("Неизвестный сервис для согласия.")
            self._settings.consents[key] = bool(on)
            save_settings(self._settings, self._settings_file())
            return {"ok": True, "service": key, "consent": bool(on)}
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def get_settings(self) -> dict[str, Any]:
        return {"ok": True, "settings": self._settings.to_dict()}

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        try:
            from tunecrossing.app import apply_settings_patch, save_settings

            apply_settings_patch(self._settings, patch or {})
            save_settings(self._settings, self._settings_file())
            return {"ok": True, "settings": self._settings.to_dict()}
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- вход ---------------------------------------------------------------------
    def auth_start(self, service: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        if key in REAL_SERVICES and not self._settings.consents.get(key):
            return self._consent_error(key)
        try:
            svc = self._get_service(key)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
        state = self._auth_state.get(key, {})
        if state.get("state") == "working":
            return {"ok": True, "started": False, "already": True, "state": "working"}
        cancel = threading.Event()
        self._auth_cancel[key] = cancel
        self._auth_state[key] = {"state": "working", "account_name": None}

        def _run() -> None:
            try:
                # Сначала — сохранённая сессия: браузер/пароль не нужны.
                restored = False
                if svc.auth is not None:
                    try:
                        restored = bool(svc.auth.restore())
                    except Exception:  # noqa: BLE001
                        restored = False
                account = None
                if not restored and svc.auth is not None:
                    account = svc.auth.login()
                if cancel.is_set():
                    try:
                        if svc.auth is not None:
                            svc.auth.logout()
                    except Exception:  # noqa: BLE001
                        pass
                    self._auth_state[key] = {"state": "idle", "account_name": None}
                    return
                signed, display = self._signed_in(svc)
                name = account or display
                if signed or name:
                    self._auth_state[key] = {
                        "state": "signed_in", "account_name": name,
                    }
                else:
                    self._auth_state[key] = {
                        "state": "signed_in", "account_name": name,
                    }
            except Exception as exc:  # noqa: BLE001
                self._auth_state[key] = {
                    "state": "error", "account_name": None,
                    "error": self._error_dict(exc),
                }

        threading.Thread(target=_run, daemon=True, name=f"auth-{key}").start()
        return {"ok": True, "started": True, "state": "working"}

    def auth_status(self, service: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        if key not in SERVICE_IDS:
            return self._fail(ValidationError("Неизвестный сервис."))
        state = self._auth_state.get(key)
        if state is not None and state.get("state") in ("working", "error"):
            result: dict[str, Any] = {
                "ok": True, "service": key, "state": state["state"],
                "account_name": state.get("account_name"),
                "message_ru": "Входим…" if state["state"] == "working" else "",
            }
            if "error" in state:
                result["error"] = state["error"]
            return result
        try:
            svc = self._get_service(key)
            signed, name = self._signed_in(svc)
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
        if state is not None and state.get("state") == "signed_in":
            signed, name = True, state.get("account_name") or name
        return {
            "ok": True, "service": key,
            "state": "signed_in" if signed else "idle",
            "account_name": name if signed else None,
            "message_ru": f"Вы вошли как {name}" if signed and name else (
                "Вы вошли" if signed else "Не вошли"
            ),
        }

    def auth_cancel(self, service: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        event = self._auth_cancel.get(key)
        if event is not None:
            event.set()
        state = self._auth_state.get(key, {})
        if state.get("state") == "working":
            self._auth_state[key] = {"state": "idle", "account_name": None}
            return {"ok": True, "cancelled": True, "state": "idle"}
        return {"ok": True, "cancelled": False, "state": state.get("state", "idle")}

    def logout(self, service: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        try:
            svc = self._get_service(key)
            if svc.auth is not None:
                svc.auth.logout()
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)
        self._auth_state[key] = {"state": "idle", "account_name": None}
        return {"ok": True, "service": key, "state": "idle"}

    # -- источники ------------------------------------------------------------------
    def _require_signed(self, key: str, service: Any) -> dict[str, Any] | None:
        if key == "demo":
            return None
        signed, _name = self._signed_in(service)
        state = self._auth_state.get(key, {})
        if signed or state.get("state") == "signed_in":
            return None
        return {
            "ok": False,
            "error": {
                "code": "auth_expired",
                "message_ru": "Сначала войдите в сервис.",
                "message_en": "Please sign in to the service first.",
                "hint_ru": "Нажмите «Войти» и завершите вход в настоящем браузере.",
            },
        }

    def source_list(self, service: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        try:
            svc = self._get_service(key)
            blocked = self._require_signed(key, svc)
            if blocked is not None:
                return blocked
            refs = svc.list_playlists()
            playlists: list[dict[str, Any]] = []
            for ref in refs:
                name = str(getattr(ref, "name", "") or "")
                ref_id = str(getattr(ref, "id", "") or "")
                kind = "likes" if ref_id == "demo-liked" or (
                    name.strip().casefold() in ("любимые треки", "liked tracks", "liked songs")
                ) else "playlist"
                playlists.append({
                    "id": ref_id, "name": name,
                    "track_count": int(getattr(ref, "track_count", 0) or 0),
                    "kind": kind,
                })
            signed, account = self._signed_in(svc)
            return {
                "ok": True, "service": key, "playlists": playlists,
                "liked_available": bool(
                    getattr(svc.capabilities, "read_library", False)
                ),
                "signed_in": signed, "account_name": account,
            }
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def source_read_liked(self, service: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        try:
            svc = self._get_service(key)
            blocked = self._require_signed(key, svc)
            if blocked is not None:
                return blocked
            tracks = svc.read_liked_tracks()
            return {
                "ok": True, "service": key, "count": len(tracks),
                "tracks": [track_to_dict(t) for t in tracks],
            }
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def source_read_playlist(self, service: str, ref_id: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        try:
            svc = self._get_service(key)
            blocked = self._require_signed(key, svc)
            if blocked is not None:
                return blocked
            playlist = svc.read_playlist(str(ref_id))
            return {
                "ok": True, "service": key,
                "playlist": {
                    "id": playlist.id, "name": playlist.name,
                    "track_count": len(playlist.tracks), "kind": playlist.kind,
                },
                "count": len(playlist.tracks),
                "tracks": [track_to_dict(t) for t in playlist.tracks],
            }
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def source_read_public_link(self, service: str, url: str) -> dict[str, Any]:
        key = str(service or "").strip().lower()
        try:
            svc = self._get_service(key)
            playlist = svc.read_public_link(str(url or ""))
            limited = bool(
                isinstance(playlist.extra, dict) and playlist.extra.get("limited_embed")
            ) if hasattr(playlist, "extra") else False
            return {
                "ok": True, "service": key,
                "playlist": {
                    "id": playlist.id, "name": playlist.name,
                    "track_count": len(playlist.tracks), "kind": playlist.kind,
                },
                "count": len(playlist.tracks),
                "limited_embed": limited,
                "tracks": [track_to_dict(t) for t in playlist.tracks],
            }
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def source_parse_text(self, text: str) -> dict[str, Any]:
        try:
            from tunecrossing.parsers.text_list import parse_text_list

            tracks = parse_text_list(str(text or ""))
            return {
                "ok": True, "count": len(tracks),
                "tracks": [track_to_dict(t) for t in tracks],
            }
        except ValueError as exc:
            return self._fail(_parse_error(exc))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def source_parse_file(self, name: str, content_text: str) -> dict[str, Any]:
        """Распарсить файл списка: csv/json/m3u/xml/txt по расширению или содержимому.

        JS читает файл через ``FileReader.readAsText`` (UTF-8, ошибки →
        U+FFFD), поэтому сюда приходит строка; XML собирается из неё же.
        """
        try:
            tracks, fmt = _parse_file_content(str(name or ""), str(content_text or ""))
            return {
                "ok": True, "format": fmt, "count": len(tracks),
                "tracks": [track_to_dict(t) for t in tracks],
            }
        except ValueError as exc:
            return self._fail(_parse_error(exc))
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- предпросмотр и перенос -------------------------------------------------------
    def preview_and_match(self, job_spec: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._preview_and_match(job_spec or {})
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    def _preview_and_match(
        self,
        spec: dict[str, Any],
        progress: Callable[[dict[str, Any]], None] | None = None,
        on_job: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        merged: dict[str, Any] = dict(spec)
        payload = spec.get("payload")
        if isinstance(payload, dict):
            merged = {**payload, **spec}
            merged.pop("payload", None)
        source_kind = str(merged.get("source_kind") or "library").lower()
        source_service = str(merged.get("source_service") or "").lower()
        destination = str(merged.get("destination_service") or "").lower()
        template = str(merged.get("playlist_name_template") or "{name} (Tunecrossing)")
        groups_spec = merged.get("groups") or []

        grouped = self._resolve_source_groups(
            merged, source_kind, source_service, groups_spec
        )
        flat = [t for _n, tracks, _k in grouped for t in tracks]

        journal = self._get_journal()
        file_mode = destination == "file_mode"
        job_id = journal.create_job(source_service or source_kind, destination or "file_mode")
        if on_job is not None:
            on_job(job_id)
        if flat:
            journal.add_items(job_id, flat)

        if file_mode:
            items = [
                {
                    "idx": idx, "group": _group_for_idx(idx, grouped),
                    "title": t.title, "artists": list(t.artists),
                    "status": "pending", "score": None,
                    "chosen": None, "candidates": [],
                }
                for idx, t in enumerate(flat)
            ]
            totals = {
                "playlists": len(grouped), "tracks": len(flat),
                "auto": 0, "review": 0, "not_found": 0,
            }
        else:
            from tunecrossing.core.matcher import Matcher
            from tunecrossing.transfer.engine import TransferEngine

            dest_service = self._get_service(destination)
            matcher = Matcher(
                service=dest_service, cache=journal,
                dest_service=_cache_namespace(
                    getattr(dest_service, "name", destination) or destination),
            )
            engine = TransferEngine(dest_service, journal, matcher, sleep=lambda _s: None)
            playlists = [
                Playlist(name=gname, tracks=list(tracks), kind=gkind, source=source_service)
                for gname, tracks, gkind in grouped
            ]
            engine.run(
                job_id, groups=playlists, dry_run=True,
                playlist_name_template=template,
                progress=progress,
            )
            items = self._items_for_job(job_id, grouped, destination)
            totals = {
                "playlists": len(grouped),
                "tracks": len(flat),
                "auto": sum(1 for i in items if i["status"] == "matched"),
                "review": sum(1 for i in items if i["status"] == "review"),
                "not_found": sum(1 for i in items if i["status"] == "not_found"),
            }
        self._jobs[job_id] = {
            "spec": merged, "grouped": grouped,
            "destination": destination, "template": template,
            "source_service": source_service,
        }
        return {
            "ok": True, "job_id": job_id, "file_mode": file_mode,
            "totals": totals,
            "groups": [
                {"name": n, "kind": k, "track_count": len(t)}
                for n, t, k in grouped
            ],
            "items": items,
        }

    # -- асинхронная проверка (шаг 5): поток + polling прогресса -------------------
    def preview_start(self, job_spec: dict[str, Any]) -> dict[str, Any]:
        """Запуск проверки в фоне; один активный preview (single-flight)."""
        with self._previews_lock:
            active = self._previews.get(self._active_preview or -1)
            if active is not None and active["state"] in ("reading", "running"):
                return {"ok": True, "preview_id": self._active_preview,
                        "started": False, "already": True}
            self._preview_seq += 1
            preview_id = self._preview_seq
            entry: dict[str, Any] = {
                "state": "reading", "done": 0, "total": 0, "current": "",
                "job_id": None, "error": None, "result": None,
                "cancel": threading.Event(),
            }
            self._previews[preview_id] = entry
            self._active_preview = preview_id

        def _progress(event: dict[str, Any]) -> None:
            with self._previews_lock:
                entry["state"] = "running"
                entry["done"] = int(event.get("done") or 0)
                entry["total"] = int(event.get("total") or 0)
                entry["current"] = str(event.get("current") or "")
            if entry["cancel"].is_set():
                raise _PreviewCancelled

        def _run() -> None:
            try:
                result = self._preview_and_match(
                    job_spec or {},
                    progress=_progress,
                    on_job=lambda jid: entry.__setitem__("job_id", jid),
                )
                with self._previews_lock:
                    if result.get("ok") is False:
                        entry["state"] = "error"
                        entry["error"] = result.get("error")
                    else:
                        entry["state"] = "done"
                        entry["result"] = result
                        entry["job_id"] = result.get("job_id", entry["job_id"])
                        entry["done"] = entry["total"] or entry["done"]
            except _PreviewCancelled:
                with self._previews_lock:
                    entry["state"] = "cancelled"
            except Exception as exc:  # noqa: BLE001
                with self._previews_lock:
                    entry["state"] = "error"
                    entry["error"] = self._error_dict(exc)
            finally:
                with self._previews_lock:
                    if self._active_preview == preview_id:
                        self._active_preview = None

        threading.Thread(
            target=_run, daemon=True, name=f"preview-{preview_id}").start()
        return {"ok": True, "preview_id": preview_id, "started": True}

    def preview_status(self, preview_id: int) -> dict[str, Any]:
        try:
            pid = int(preview_id)
        except (TypeError, ValueError):
            return self._fail(ValidationError(
                "Сначала выполните проверку (шаг 5) — номер появится там."))
        with self._previews_lock:
            entry = self._previews.get(pid)
            if entry is None:
                return self._fail(ValidationError("Проверка не найдена."))
            return {
                "ok": True, "preview_id": pid, "state": entry["state"],
                "done": entry["done"], "total": entry["total"],
                "current_title": entry["current"], "job_id": entry["job_id"],
                "error": entry["error"], "result": entry["result"],
            }

    def preview_cancel(self, preview_id: int) -> dict[str, Any]:
        try:
            pid = int(preview_id)
        except (TypeError, ValueError):
            return self._fail(ValidationError(
                "Сначала выполните проверку (шаг 5) — номер появится там."))
        with self._previews_lock:
            entry = self._previews.get(pid)
            if entry is not None:
                entry["cancel"].set()
        return {"ok": True, "preview_id": pid, "cancelled": entry is not None}

    def _resolve_source_groups(
        self,
        spec: dict[str, Any],
        source_kind: str,
        source_service: str,
        groups_spec: list[Any],
    ) -> list[tuple[str, list[Track], str]]:
        if source_kind in ("text", "file"):
            tracks = _tracks_from_spec(spec, source_kind)
            name = _first_group_name(groups_spec) or "Ваш список"
            return [(name, tracks, "playlist")]
        if source_kind == "public_link":
            url = str(spec.get("url") or spec.get("link_url") or "")
            if not url:
                raise ValidationError("Вставьте ссылку на публичный плейлист.")
            svc = self._get_service(source_service)
            playlist = svc.read_public_link(url)
            return [(playlist.name, list(playlist.tracks), "playlist")]
        # library / demo: группы из спецификации; demo без групп — первый плейлист.
        svc = self._get_service(source_service or "demo")
        if not groups_spec and (source_service or source_kind) == "demo":
            refs = svc.list_playlists()
            first = next((r for r in refs if getattr(r, "id", "") != "demo-liked"), None)
            if first is None:
                return []
            playlist = svc.read_playlist(str(first.id))
            return [(playlist.name, list(playlist.tracks), "playlist")]
        grouped: list[tuple[str, list[Track], str]] = []
        for entry in groups_spec:
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("kind") or "playlist").lower()
            ref_id = entry.get("ref_id") or entry.get("id")
            if kind == "likes":
                tracks = svc.read_liked_tracks()
                grouped.append((
                    str(entry.get("name") or "Любимые треки"), list(tracks), "likes",
                ))
            else:
                if not ref_id:
                    raise ValidationError("Укажите плейлист источника (ref_id).")
                playlist = svc.read_playlist(str(ref_id))
                grouped.append((playlist.name, list(playlist.tracks), "playlist"))
        return grouped

    def _items_for_job(
        self,
        job_id: int,
        grouped: list[tuple[str, list[Track], str]],
        destination: str = "",
    ) -> list[dict[str, Any]]:
        journal = self._get_journal()
        by_idx = {record.idx: record for record in journal.list_items(job_id)}
        items: list[dict[str, Any]] = []
        flat = [t for _n, tracks, _k in grouped for t in tracks]
        for idx, track in enumerate(flat):
            record = by_idx.get(idx)
            status = record.status.value if record is not None else "pending"
            candidates = list(record.candidates) if record else []
            if not candidates and status == "review" and destination:
                # Кэш матчера не хранит top-5: добираем кандидатов поиском для UI.
                # Только review: для not_found повторный поиск — тот же запрос.
                candidates = self._fallback_candidates(track, destination)
            items.append({
                "idx": idx, "group": _group_for_idx(idx, grouped),
                "title": track.title, "artists": list(track.artists),
                "status": status,
                "score": record.score if record is not None else None,
                "chosen": _chosen_dict(record.chosen if record else None),
                "candidates": [_candidate_dict(c) for c in candidates],
                "error": record.last_error if record else None,
            })
        return items

    def _fallback_candidates(self, track: Track, destination: str) -> list[MatchCandidate]:
        try:
            from tunecrossing.core.matcher import score_candidate

            dest = self._get_service(destination)
            found = list(dest.search_catalog(track))
        except Exception:  # noqa: BLE001 — кандидаты для UI best-effort
            return []
        scored = [
            (score_candidate(track, cand)[0], cand) for cand in found
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            MatchCandidate(track=cand, score=float(score))
            for score, cand in scored[:5]
        ]

    def transfer_start(
        self,
        job_id: int,
        dry_run: bool = True,
        manual_choices: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            jid = int(job_id)
        except (TypeError, ValueError):
            return self._fail(ValidationError(
                "Сначала выполните проверку (шаг 5) — номер переноса появится там."))
        job = self._jobs.get(jid)
        if job is None:
            grouped = self._grouped_from_journal(jid)
            if grouped is None:
                return self._fail(ValidationError("Перенос не найден."))
            job = {
                "spec": {}, "grouped": grouped,
                "destination": "", "template": "{name} (Tunecrossing)",
                "source_service": "",
            }
            self._jobs[jid] = job
        if job.get("destination") == "file_mode":
            with self._transfers_lock:
                self._transfers[jid] = {
                    "state": "done", "done": len([
                        t for _n, tracks, _k in job["grouped"] for t in tracks
                    ]),
                    "total": len([t for _n, tracks, _k in job["grouped"] for t in tracks]),
                    "current_title": "", "paused": False,
                    "started_at": time.monotonic(), "report": None, "error": None,
                }
            return {"ok": True, "job_id": jid, "started": True, "state": "done", "file_mode": True}

        manual: dict[int, Track] = {}
        for key, value in (manual_choices or {}).items():
            try:
                manual[int(key)] = track_from_dict(value)
            except Exception:  # noqa: BLE001 — плохой ключ/значение пропускаем молча
                continue
        with self._transfers_lock:
            runtime = self._transfers.get(jid)
            if runtime is None:
                runtime = {
                    "state": "running", "done": 0, "total": 0,
                    "current_title": "", "paused": False,
                    "started_at": time.monotonic(), "report": None, "error": None,
                }
                self._transfers[jid] = runtime
            else:
                runtime["state"] = "paused" if runtime.get("paused") else "running"
                runtime["started_at"] = time.monotonic()
                runtime["error"] = None

        def _run() -> None:
            try:
                from tunecrossing.core.matcher import Matcher
                from tunecrossing.transfer.engine import TransferEngine

                journal = self._get_journal()
                dest = self._get_service(job["destination"] or "demo")
                matcher = Matcher(
                    service=dest, cache=journal,
                    dest_service=_cache_namespace(
                        getattr(dest, "name", "") or job["destination"]),
                )
                engine = TransferEngine(dest, journal, matcher, sleep=lambda _s: None)
                playlists = [
                    Playlist(name=n, tracks=list(t), kind=k)
                    for n, t, k in job["grouped"]
                ]

                def _progress(event: dict[str, Any]) -> None:
                    with self._transfers_lock:
                        runtime["done"] = int(event.get("done") or 0)
                        runtime["total"] = int(event.get("total") or 0)
                        runtime["current_title"] = str(event.get("current") or "")
                        if runtime.get("paused"):
                            runtime["state"] = "paused"
                        elif runtime.get("state") != "done":
                            runtime["state"] = "running"

                report = engine.run(
                    jid, groups=playlists, dry_run=bool(dry_run),
                    manual_choices=manual or None,
                    playlist_name_template=job["template"],
                    pause_check=lambda: bool(runtime.get("paused")),
                    progress=_progress,
                )
                with self._transfers_lock:
                    runtime["report"] = report
                    runtime["state"] = "done"
                    runtime["done"] = int(report.total)
                    runtime["total"] = int(report.total)
                    runtime["current_title"] = ""
            except Exception as exc:  # noqa: BLE001
                with self._transfers_lock:
                    runtime["state"] = "error"
                    runtime["error"] = self._error_dict(exc) if isinstance(
                        exc, Exception
                    ) else None
                    self._last_error_text = sanitize_diagnostics(str(exc))

        threading.Thread(target=_run, daemon=True, name=f"transfer-{jid}").start()
        state = "paused" if runtime.get("paused") else "running"
        return {"ok": True, "job_id": jid, "started": True, "state": state}

    def transfer_status(self, job_id: int) -> dict[str, Any]:
        try:
            jid = int(job_id)
        except (TypeError, ValueError):
            return self._fail(ValidationError(
                "Сначала выполните проверку (шаг 5) — номер переноса появится там."))
        with self._transfers_lock:
            runtime = dict(self._transfers.get(jid) or {})
        journal = self._get_journal()
        try:
            records = journal.list_items(jid)
        except Exception:  # noqa: BLE001
            records = []
        counts: dict[str, int] = {}
        for record in records:
            counts[record.status.value] = counts.get(record.status.value, 0) + 1
        total = int(runtime.get("total") or len(records))
        done = int(runtime.get("done") or 0)
        if not runtime and records:
            done = sum(
                1 for r in records
                if r.status in (ItemStatus.WRITTEN, ItemStatus.MATCHED,
                                ItemStatus.REVIEW, ItemStatus.NOT_FOUND,
                                ItemStatus.SKIPPED, ItemStatus.FAILED)
            )
        state = str(runtime.get("state") or ("done" if records else "idle"))
        if runtime.get("paused") and state == "running":
            state = "paused"
        eta: int | None = None
        started = runtime.get("started_at")
        if isinstance(started, int | float) and done > 0 and total > done:
            elapsed = max(time.monotonic() - started, 0.0)
            eta = int(round(elapsed * (total - done) / done))
        report_summary: dict[str, Any] | None = None
        report = runtime.get("report")
        if report is not None:
            report_summary = {
                "written": len(getattr(report, "written", []) or []),
                "would_write": len(getattr(report, "would_write", []) or []),
                "review": len(getattr(report, "skipped_review", []) or []),
                "not_found": len(getattr(report, "not_found", []) or []),
                "failed": len(getattr(report, "failed", []) or []),
                "skipped": len(getattr(report, "skipped", []) or []),
                "dry_run": bool(getattr(report, "dry_run", False)),
            }
        return {
            "ok": True, "job_id": jid, "state": state,
            "done": done, "total": total,
            "current_title": str(runtime.get("current_title") or ""),
            "eta_seconds": eta, "counts": counts,
            "report": report_summary,
            "error": runtime.get("error"),
            "paused": bool(runtime.get("paused", False)),
        }

    def transfer_pause(self, job_id: int) -> dict[str, Any]:
        return self._set_paused(job_id, True)

    def transfer_resume(self, job_id: int) -> dict[str, Any]:
        return self._set_paused(job_id, False)

    def _set_paused(self, job_id: int, paused: bool) -> dict[str, Any]:
        try:
            jid = int(job_id)
        except (TypeError, ValueError):
            return self._fail(ValidationError(
                "Сначала выполните проверку (шаг 5) — номер переноса появится там."))
        with self._transfers_lock:
            runtime = self._transfers.get(jid)
            if runtime is None:
                runtime = {
                    "state": "paused" if paused else "idle",
                    "done": 0, "total": 0, "current_title": "",
                    "paused": paused, "started_at": time.monotonic(),
                    "report": None, "error": None,
                }
                self._transfers[jid] = runtime
            else:
                runtime["paused"] = paused
                if paused and runtime.get("state") == "running":
                    runtime["state"] = "paused"
                elif not paused and runtime.get("state") == "paused":
                    runtime["state"] = "running"
        return {
            "ok": True, "job_id": jid,
            "state": "paused" if paused else "running", "paused": paused,
        }

    def transfer_report_csv(self, job_id: int) -> Any:
        """CSV-отчёт строкой (при ошибке — словарь ``ok: false``)."""
        try:
            jid = int(job_id)
        except (TypeError, ValueError):
            return self._fail(ValidationError(
                "Сначала выполните проверку (шаг 5) — номер переноса появится там."))
        from tunecrossing.transfer.report import Report, ReportItem, report_to_csv

        with self._transfers_lock:
            report = (self._transfers.get(jid) or {}).get("report")
        if report is None:
            journal = self._get_journal()
            records = journal.list_items(jid)
            if not records:
                return self._fail(ValidationError("Отчёт не найден: нет элементов переноса."))
            report = Report(job_id=jid)
            for record in records:
                report.add(ReportItem(
                    idx=record.idx, source=record.track,
                    status=_report_status(record.status),
                    chosen=record.chosen, score=record.score,
                    error=record.last_error,
                ))
        return report_to_csv(report)

    # -- обновления / диагностика / wipe ----------------------------------------------
    def check_updates(self) -> dict[str, Any]:
        if not self._settings.check_updates:
            return {
                "ok": True, "disabled": True, "available": False,
                "latest_version": None, "url": None,
                "current_version": self._version,
            }
        repo = self._settings.update_repo or "devilnevecry/tunecrossing"
        try:
            fetcher = self._update_fetcher or _default_update_fetcher
            payload = fetcher(repo)
            if not isinstance(payload, dict):
                raise RuntimeError("unexpected update payload")
            tag = str(payload.get("tag_name") or "")
            latest = tag.lstrip("vV") or None
            url = payload.get("html_url")
            available = bool(
                latest is not None
                and _version_tuple(latest) > _version_tuple(self._version)
            )
            return {
                "ok": True, "disabled": False, "available": available,
                "latest_version": latest,
                "url": str(url) if url else None,
                "current_version": self._version,
            }
        except Exception:  # noqa: BLE001 — сеть проглатываем как «обновления нет»
            return {
                "ok": True, "disabled": False, "available": False,
                "latest_version": None, "url": None,
                "current_version": self._version,
                "error_ru": (
                    "Не удалось проверить обновления. "
                    "Проверьте интернет и попробуйте позже."
                ),
            }

    def copy_diagnostics(self, last_error_text: str = "") -> Any:
        """Санитизированный текст диагностики строкой для буфера обмена (JS)."""
        text = str(last_error_text or "").strip()
        if not text:
            text = self._last_error_text.strip()
        if not text:
            text = (
                f"Tunecrossing {self._version}; "
                f"data_dir={self._data_dir}; platform={__import__('sys').platform}"
            )
        return sanitize_diagnostics(text)

    def wipe_all_data(self) -> dict[str, Any]:
        try:
            if self._journal is not None:
                try:
                    self._journal.close()
                except Exception:  # noqa: BLE001
                    pass
                self._journal = None
            with self._services_lock:
                self._services.clear()
            self._auth_state.clear()
            self._auth_cancel.clear()
            self._jobs.clear()
            with self._transfers_lock:
                self._transfers.clear()
            from tunecrossing.app import Settings
            from tunecrossing.app import wipe_all_data as _wipe

            result = _wipe(self._data_dir)
            self._settings = Settings()
            return {"ok": True, "wiped": True, "removed": result.get("removed", [])}
        except Exception as exc:  # noqa: BLE001
            return self._fail(exc)

    # -- внутреннее для журнала ---------------------------------------------------------
    def _grouped_from_journal(
        self, job_id: int
    ) -> list[tuple[str, list[Track], str]] | None:
        try:
            records = self._get_journal().list_items(job_id)
        except Exception:  # noqa: BLE001
            return None
        if not records:
            return None
        return [("Playlist", [r.track for r in records], "playlist")]


def _parse_error(exc: BaseException) -> TunecrossingError:
    error = TunecrossingError(code="parse_error", detail=sanitize_diagnostics(str(exc)))
    return error


def _report_status(status: ItemStatus) -> str:
    return {
        ItemStatus.WRITTEN: "written",
        ItemStatus.MATCHED: "would_write",
        ItemStatus.REVIEW: "review",
        ItemStatus.NOT_FOUND: "not_found",
        ItemStatus.FAILED: "failed",
        ItemStatus.SKIPPED: "skipped",
        ItemStatus.PENDING: "pending",
    }.get(status, status.value)


def _chosen_dict(track: Track | None) -> dict[str, Any] | None:
    if track is None:
        return None
    return {
        "track": track_to_dict(track),
        "title": track.title,
        "artist": ", ".join(track.artists),
        "artists": list(track.artists),
    }


def _candidate_dict(candidate: MatchCandidate) -> dict[str, Any]:
    track = candidate.track
    return {
        "track": track_to_dict(track),
        "title": track.title,
        "artist": ", ".join(track.artists),
        "artists": list(track.artists),
        "album": track.album,
        "duration_ms": track.duration_ms,
        "score": candidate.score,
    }


def _group_for_idx(
    idx: int, grouped: list[tuple[str, list[Track], str]]
) -> str:
    cursor = 0
    for name, tracks, _kind in grouped:
        if cursor <= idx < cursor + len(tracks):
            return name
        cursor += len(tracks)
    return grouped[0][0] if grouped else ""


def _first_group_name(groups_spec: list[Any]) -> str:
    for entry in groups_spec:
        if isinstance(entry, dict) and entry.get("name"):
            return str(entry["name"])
    return ""


def _tracks_from_spec(spec: dict[str, Any], source_kind: str) -> list[Track]:
    raw_tracks = spec.get("tracks")
    if isinstance(raw_tracks, list) and raw_tracks:
        return [track_from_dict(t) for t in raw_tracks if isinstance(t, dict)]
    if source_kind == "text":
        from tunecrossing.parsers.text_list import parse_text_list

        return parse_text_list(str(spec.get("text") or ""))
    name = str(spec.get("file_name") or "")
    content = str(spec.get("content_text") or "")
    tracks, _fmt = _parse_file_content(name, content)
    return tracks


def _sniff_format(name: str, content: str) -> str:
    lower = name.strip().lower()
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith(".json"):
        return "json"
    if lower.endswith((".m3u", ".m3u8")):
        return "m3u"
    if lower.endswith(".xml"):
        return "xml"
    if lower.endswith(".txt"):
        return "txt"
    stripped = content.strip()
    if stripped.startswith(("{", "[")):
        return "json"
    if "#EXTM3U" in content[:2000] or "#EXTINF" in content[:2000]:
        return "m3u"
    if stripped.startswith(("<?xml", "<plist", "<!DOCTYPE plist", "<")):
        return "xml"
    first_line = stripped.splitlines()[0] if stripped else ""
    if "," in first_line or ";" in first_line or "\t" in first_line:
        return "csv"
    return "txt"


def _parse_file_content(name: str, content_text: str) -> tuple[list[Track], str]:
    fmt = _sniff_format(name, content_text)
    if fmt == "csv":
        from tunecrossing.parsers.csv_list import parse_csv

        return parse_csv(content_text), fmt
    if fmt == "json":
        from tunecrossing.parsers.json_list import parse_json

        return parse_json(content_text), fmt
    if fmt == "m3u":
        from tunecrossing.parsers.m3u_list import parse_m3u

        return parse_m3u(content_text), fmt
    if fmt == "xml":
        from tunecrossing.parsers.itunes_xml import parse_itunes_xml

        return parse_itunes_xml(content_text), fmt
    from tunecrossing.parsers.text_list import parse_text_list

    return parse_text_list(content_text), fmt


def _default_update_fetcher(repo: str) -> dict[str, Any]:
    import httpx

    response = httpx.get(
        f"https://api.github.com/repos/{repo}/releases/latest",
        timeout=10.0,
        headers={"Accept": "application/vnd.github+json"},
    )
    response.raise_for_status()
    payload: Any = response.json()
    return payload if isinstance(payload, dict) else {}
