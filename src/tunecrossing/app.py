"""Точка входа desktop-приложения Tunecrossing: данные, настройки, фабрика сервисов.

Каталог данных платформы (без новых зависимостей):
- Windows: ``%APPDATA%\\Tunecrossing``
- macOS: ``~/Library/Application Support/Tunecrossing``
- Linux: ``$XDG_DATA_HOME/tunecrossing`` или ``~/.local/share/tunecrossing``

В ``settings.json`` секретов нет: только язык/тема/проверка обновлений/согласия.
Токены живут только в OS keyring (см. ``wipe_all_data``).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tunecrossing import __version__

APP_DIR_NAME = "Tunecrossing"
DB_FILENAME = "tunecrossing.db"
SETTINGS_FILENAME = "settings.json"
DEFAULT_UPDATE_REPO = "devilnevecry/tunecrossing"
_KEYRING_SERVICE = "tunecrossing"
# Известные записи keyring, удаляемые при полном wipe (ARCHITECTURE §10).
_KEYRING_KEYS: tuple[tuple[str, str], ...] = (
    (_KEYRING_SERVICE, "yandex"),
    (_KEYRING_SERVICE, "yandex_expires_at"),
    (_KEYRING_SERVICE, "apple-music-user-token"),
)


def app_data_dir() -> Path:
    """Каталог данных приложения по платформе."""
    system = sys.platform
    if system.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / APP_DIR_NAME
        return Path.home() / "AppData" / "Roaming" / APP_DIR_NAME
    if system == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "tunecrossing"
    return Path.home() / ".local" / "share" / "tunecrossing"


def profiles_dir(data_dir: Path | None = None) -> Path:
    """Каталог persistent-профилей браузеров (по сервису внутри)."""
    return (data_dir or app_data_dir()) / "profiles"


def db_path(data_dir: Path | None = None) -> Path:
    return (data_dir or app_data_dir()) / DB_FILENAME


def settings_path(data_dir: Path | None = None) -> Path:
    return (data_dir or app_data_dir()) / SETTINGS_FILENAME


@dataclass
class Settings:
    """Настройки интерфейса без секретов (``settings.json``)."""

    language: str = "ru"
    theme: str = "light"
    check_updates: bool = True
    consents: dict[str, bool] = field(default_factory=dict)
    update_repo: str = DEFAULT_UPDATE_REPO
    dry_run_first_run_done: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "theme": self.theme,
            "check_updates": bool(self.check_updates),
            "update_repo": self.update_repo,
            "consents": dict(self.consents),
            "dry_run_first_run_done": bool(self.dry_run_first_run_done),
        }

    @classmethod
    def from_dict(cls, data: Any) -> Settings:
        if not isinstance(data, dict):
            return cls()
        language = data.get("language")
        theme = data.get("theme")
        consents_raw = data.get("consents")
        consents: dict[str, bool] = {}
        if isinstance(consents_raw, dict):
            consents = {str(k): bool(v) for k, v in consents_raw.items()}
        return cls(
            language=language if language in ("ru", "en") else "ru",
            theme=theme if theme in ("light", "dark", "system") else "light",
            check_updates=bool(data.get("check_updates", True)),
            consents=consents,
            update_repo=str(data.get("update_repo") or DEFAULT_UPDATE_REPO),
            dry_run_first_run_done=bool(data.get("dry_run_first_run_done", False)),
        )


def load_settings(path: Path | None = None) -> Settings:
    """Прочитать ``settings.json``; отсутствующий/битый файл — значения по умолчанию."""
    target = path or default_settings_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return Settings()
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return Settings()
    return Settings.from_dict(data)


def default_settings_path() -> Path:
    return settings_path()


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    """Записать ``settings.json`` (родитель создаётся). Секретов в файле нет."""
    target = path or default_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(settings.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def apply_settings_patch(settings: Settings, patch: Any) -> Settings:
    """Применить patch к настройкам с валидацией; неизвестные ключи игнорируются."""
    if not isinstance(patch, dict):
        return settings
    if "language" in patch:
        value = patch.get("language")
        if value not in ("ru", "en"):
            from tunecrossing.core.errors import ValidationError

            raise ValidationError("Язык должен быть «ru» или «en».")
        settings.language = value
    if "theme" in patch:
        value = patch.get("theme")
        if value not in ("light", "dark", "system"):
            from tunecrossing.core.errors import ValidationError

            raise ValidationError("Тема должна быть «light», «dark» или «system».")
        settings.theme = value
    if "check_updates" in patch:
        settings.check_updates = bool(patch.get("check_updates"))
    if "update_repo" in patch:
        value = patch.get("update_repo")
        if isinstance(value, str) and value.strip():
            settings.update_repo = value.strip()
    if "dry_run_first_run_done" in patch:
        settings.dry_run_first_run_done = bool(patch.get("dry_run_first_run_done"))
    if "consents" in patch and isinstance(patch.get("consents"), dict):
        for key, value in patch["consents"].items():  # type: ignore[union-attr]
            settings.consents[str(key)] = bool(value)
    return settings


@dataclass
class ServiceContext:
    """Контекст фабрики сервисов: каталоги, журнал и инжектируемые хранилища."""

    data_dir: Path
    profiles_dir: Path
    journal: Any = None
    yandex_token_store: Any = None
    apple_token_store: Any = None
    spotify_transport: Any = None
    yandex_transport: Any = None
    apple_transport: Any = None


def _delete_keyring_entry(service: str, username: str) -> None:
    try:
        import keyring
    except ImportError:
        return
    try:
        keyring.delete_password(service, username)
    except Exception:  # noqa: BLE001 — wipe best-effort по каждой записи
        pass


def wipe_all_data(
    data_dir: Path | None = None,
    *,
    keyring_delete: Any = None,
) -> dict[str, Any]:
    """Удалить настройки, БД и профили браузеров + записи keyring известных ключей.

    Вызывающий обязан закрыть журнал до вызова (на Windows открытый файл БД
    может не удалиться). Скачанные пользователем файлы вне каталога данных
    не трогаются. Ключ Spotify — профиль на диске (удаляется вместе с
    ``profiles/``); в keyring у Spotify ничего нет.
    """
    base = data_dir or app_data_dir()
    removed: list[str] = []
    for name in (SETTINGS_FILENAME, DB_FILENAME, DB_FILENAME + "-wal", DB_FILENAME + "-shm"):
        target = base / name
        try:
            if target.is_file():
                target.unlink()
                removed.append(name)
        except OSError:
            pass
    for dirname in ("profiles", "cache", "logs"):
        target = base / dirname
        try:
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
                removed.append(dirname + "/")
        except OSError:
            pass
    deleter = keyring_delete or _delete_keyring_entry
    for service, username in _KEYRING_KEYS:
        try:
            deleter(service, username)
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "wiped": True, "removed": removed, "data_dir": str(base)}


def make_service(name: str, ctx: ServiceContext) -> Any:
    """Фабрика адаптеров: ``yandex`` / ``spotify`` / ``apple`` / ``demo``.

    Spotify: один общий транспорт для_auth и сервиса (persistent-профиль
    ``profiles/spotify`` из ctx). Apple/Yandex: стратегия получает профиль из
    ctx и свой token store (по умолчанию — OS keyring). Ленивые импорты
    настоящих адаптеров: импорт ``tunecrossing.app`` не тянет браузерный стек.
    """
    normalized = str(name or "").strip().lower()
    if normalized == "demo":
        from tunecrossing.services.demo import DemoService

        return DemoService()
    if normalized == "yandex":
        from tunecrossing.services.yandex import (
            KeyringTokenStore,
            YandexAuthStrategy,
            YandexMusicService,
        )

        store = ctx.yandex_token_store or KeyringTokenStore()
        auth = YandexAuthStrategy(store=store, profile_dir=ctx.profiles_dir / "yandex")
        return YandexMusicService(auth=auth, transport=ctx.yandex_transport)
    if normalized == "spotify":
        from tunecrossing.services.spotify import (
            PlaywrightBrowserAuthStrategy,
            PlaywrightSpotifyTransport,
            SpotifyMusicService,
        )

        transport = ctx.spotify_transport or PlaywrightSpotifyTransport(
            ctx.profiles_dir / "spotify"
        )
        auth = PlaywrightBrowserAuthStrategy(transport=transport)
        return SpotifyMusicService(transport=transport, auth=auth)
    if normalized == "apple":
        from tunecrossing.services.apple import (
            AppleAuthStrategy,
            AppleMusicService,
        )
        from tunecrossing.services.apple import (
            KeyringTokenStore as AppleKeyringTokenStore,
        )

        store = ctx.apple_token_store or AppleKeyringTokenStore()
        auth = AppleAuthStrategy(
            token_store=store, profile_dir=ctx.profiles_dir / "apple"
        )
        return AppleMusicService(auth=auth, transport=ctx.apple_transport)
    raise ValueError(f"Неизвестный сервис: {name!r}")


def default_ui_dir() -> Path:
    return Path(__file__).resolve().parent / "ui"


def run_desktop(data_dir: Path | None = None) -> None:
    """Открыть окно pywebview с локальным UI (``ui/index.html`` из пакета)."""
    try:
        import webview
    except ImportError as exc:
        raise RuntimeError(
            "Не установлен компонент окна приложения (pywebview). "
            "Установите зависимости desktop-варианта: pip install \"tunecrossing[desktop]\" "
            "и попробуйте ещё раз."
        ) from exc
    from tunecrossing.ui.bridge import Api

    base = data_dir or app_data_dir()
    base.mkdir(parents=True, exist_ok=True)
    api = Api(data_dir=base)
    index = (default_ui_dir() / "index.html").resolve()
    webview.create_window(
        "Tunecrossing",
        url=index.as_uri(),
        js_api=api,
        width=1100,
        height=760,
        min_size=(900, 600),
    )
    start_kwargs: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        start_kwargs["gui"] = "edgechromium"
    webview.start(**start_kwargs)


def main(argv: list[str] | None = None) -> int:
    """Консольный вход: ``tunecrossing``; ``--check`` печатает версию и каталог данных."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--check" in args:
        print(f"Tunecrossing {__version__}")
        print(f"data_dir: {app_data_dir()}")
        print(f"ui: {default_ui_dir() / 'index.html'}")
        return 0
    try:
        run_desktop()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
