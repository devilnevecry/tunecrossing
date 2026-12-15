"""Mock-адаптер для тестов: фикстуры в памяти + инъекция отказов записи."""

from __future__ import annotations

from collections.abc import Iterable

from tunecrossing.core.errors import TransientNetworkError
from tunecrossing.core.models import Playlist, Track
from tunecrossing.services.demo import DemoAuthStrategy, DemoService


class MockService(DemoService):
    """Конфигурируемый мок поверх демо-реализации.

    ``catalog`` — Iterable[Track] или mapping ключ->треки для поиска;
    ``fail_add_times`` — сколько первых вызовов add_tracks упадёт
    TransientNetworkError (для проверки per-track failure в движке).
    """

    name = "mock"
    display_name_ru = "Mock"
    display_name_en = "Mock"

    def __init__(
        self,
        *,
        catalog: Iterable[Track] | dict[str, Iterable[Track]] | None = None,
        playlists: list[Playlist] | None = None,
        liked: list[Track] | None = None,
        fail_add_times: int = 0,
        account_name: str = "Тестовый пользователь",
    ) -> None:
        catalog_list: list[Track] | None = None
        self._catalog_map: dict[str, list[Track]] = {}
        if isinstance(catalog, dict):
            self._catalog_map = {str(k): list(v) for k, v in catalog.items()}
            catalog_list = [t for tracks in self._catalog_map.values() for t in tracks]
        elif catalog is not None:
            catalog_list = list(catalog)
        super().__init__(
            catalog=catalog_list,
            source_playlists=playlists,
            liked=liked,
            auth=DemoAuthStrategy(display_name=account_name),
        )
        self._fail_add_remaining = int(fail_add_times)

    def search_catalog(self, query: Track) -> list[Track]:
        if self._catalog_map:
            found: list[Track] = []
            keys = [
                query.title,
                " ".join(query.artists),
                f"{' '.join(query.artists)} - {query.title}" if query.artists else "",
                f"{query.title} - {' '.join(query.artists)}" if query.artists else "",
            ]
            for key in keys:
                for track in self._catalog_map.get(key, []):
                    if track not in found:
                        found.append(track)
            if found:
                return found
        return super().search_catalog(query)

    def add_tracks(self, playlist_id: str, tracks: Iterable[Track]) -> None:
        if self._fail_add_remaining > 0:
            self._fail_add_remaining -= 1
            raise TransientNetworkError("Сбой сети при записи в mock (инъекция теста).")
        super().add_tracks(playlist_id, tracks)
