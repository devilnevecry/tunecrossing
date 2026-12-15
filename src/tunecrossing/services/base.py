"""Интерфейс адаптера сервиса и стратегии входа (ARCHITECTURE §7, ADR-011).

Движок, матчер и UI читают только capability-флаги и типизированные ошибки,
без ветвлений по именам сервисов. Неподдерживаемые методы бросают
UnsupportedAction с человеческой подсказкой.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass

from tunecrossing.core.errors import UnsupportedAction
from tunecrossing.core.models import Playlist, PlaylistRef, Track


@dataclass(frozen=True)
class Capabilities:
    """Что умеет адаптер сервиса (флаги §7.1)."""

    read_library: bool = False
    read_public_link: bool = False
    search: bool = False
    write_playlists: bool = False
    write_likes: bool = False
    write_needs_subscription: bool = False
    file_import_hint: bool = False


class AuthStrategy(ABC):
    """Изолированная стратегия входа одного сервиса: ровно четыре операции."""

    @abstractmethod
    def login(self) -> str | None:
        """Войти (видимый официальный браузер у настоящих сервисов); вернуть имя аккаунта."""
        raise NotImplementedError

    @abstractmethod
    def restore(self) -> bool:
        """Восстановить сессию без пользователя; True, если вход жив."""
        raise NotImplementedError

    @abstractmethod
    def logout(self) -> None:
        """Завершить сессию: удалить токены из keyring, закрыть контекст."""
        raise NotImplementedError

    @property
    @abstractmethod
    def is_signed_in(self) -> bool:
        """Жив ли вход сейчас (дёшево)."""
        raise NotImplementedError

    @property
    @abstractmethod
    def display_name(self) -> str | None:
        """Отображаемое имя аккаунта, если сервис его отдаёт."""
        raise NotImplementedError

    # Алиасы имён из ARCHITECTURE §7.2.
    def restore_session(self) -> bool:
        return self.restore()

    def is_alive(self) -> bool:
        return self.is_signed_in

    def account_name(self) -> str | None:
        return self.display_name


class MusicService(ABC):  # noqa: B024 — методы по умолчанию бросают UnsupportedAction
    """Протокол адаптера музыкального сервиса.

    Методы возвращают только нормализованные Track/Playlist и бросают только
    типизированные ошибки. Базовые реализации неподдерживаемых операций
    бросают UnsupportedAction.
    """

    name: str = ""
    display_name_ru: str = ""
    display_name_en: str = ""

    def __init__(self, auth: AuthStrategy | None = None) -> None:
        self.auth: AuthStrategy | None = auth
        self.capabilities: Capabilities = Capabilities()

    # -- служебное ---------------------------------------------------------------
    def _unsupported(self, action_ru: str) -> UnsupportedAction:
        return UnsupportedAction(
            f"Сервис «{self.display_name_ru or self.name}» не поддерживает: {action_ru}",
            hint="Мы честно покажем только действия, которые сервис разрешает.",
        )

    def _require(self, allowed: bool, action_ru: str) -> None:
        if not allowed:
            raise self._unsupported(action_ru)

    def account_name(self) -> str | None:
        if self.auth is not None:
            return self.auth.display_name
        return None

    # -- чтение ------------------------------------------------------------------
    def read_liked_tracks(self) -> list[Track]:
        self._require(self.capabilities.read_library, "чтение любимых треков")
        raise self._unsupported("чтение любимых треков")

    def list_playlists(self) -> list[PlaylistRef]:
        self._require(self.capabilities.read_library, "чтение списка плейлистов")
        raise self._unsupported("чтение списка плейлистов")

    def read_playlist(self, ref_or_link: PlaylistRef | str) -> Playlist:
        raise self._unsupported("чтение плейлиста")

    def read_public_link(self, url: str) -> Playlist:
        self._require(self.capabilities.read_public_link, "чтение публичного плейлиста по ссылке")
        raise self._unsupported("чтение публичного плейлиста по ссылке")

    def search_catalog(self, query: Track) -> list[Track]:
        self._require(self.capabilities.search, "поиск по каталогу")
        raise self._unsupported("поиск по каталогу")

    # Алиас короткого имени поиска из ARCHITECTURE §7.
    def search(self, query: Track) -> list[Track]:
        return self.search_catalog(query)

    # -- запись --------------------------------------------------------------------
    def create_playlist(self, name: str) -> str:
        self._require(self.capabilities.write_playlists, "создание плейлистов")
        raise self._unsupported("создание плейлистов")

    def add_tracks(self, playlist_id: str, tracks: Iterable[Track]) -> None:
        self._require(self.capabilities.write_playlists, "добавление треков в плейлист")
        raise self._unsupported("добавление треков в плейлист")

    def like_tracks(self, tracks: Iterable[Track]) -> None:
        self._require(self.capabilities.write_likes, "добавление в любимые")
        raise self._unsupported("добавление в любимые")
