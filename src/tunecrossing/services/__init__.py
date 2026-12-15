"""Адаптеры сервисов: базовый интерфейс, демо, mock и настоящие сервисы."""

from tunecrossing.services.apple import AppleAuthStrategy, AppleMusicService
from tunecrossing.services.base import AuthStrategy, Capabilities, MusicService
from tunecrossing.services.demo import DemoAuthStrategy, DemoService
from tunecrossing.services.mock import MockService
from tunecrossing.services.spotify import (
    PlaywrightBrowserAuthStrategy,
    SpotifyAuthStrategy,
    SpotifyMusicService,
)
from tunecrossing.services.yandex import YandexAuthStrategy, YandexMusicService

__all__ = [
    "AppleAuthStrategy",
    "AppleMusicService",
    "AuthStrategy",
    "Capabilities",
    "DemoAuthStrategy",
    "DemoService",
    "MockService",
    "MusicService",
    "PlaywrightBrowserAuthStrategy",
    "SpotifyAuthStrategy",
    "SpotifyMusicService",
    "YandexAuthStrategy",
    "YandexMusicService",
]
