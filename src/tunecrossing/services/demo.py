"""Демо-адаптер с полностью выдуманным каталогом (ARCHITECTURE §8.4).

Ни одного настоящего исполнителя: все имена и названия выдуманы для этого
файла. Сети, браузера и keyring нет; «запись» идёт только в память.
Каталог специально содержит: пару «кириллица <-> латиница» одного фиктивного
трека, трек с конфликтом длительности (зона review) и исходный трек, которого
в каталоге нет (зона not_found).
"""

from __future__ import annotations

from collections.abc import Iterable

from tunecrossing.core.errors import ServiceNotFoundError
from tunecrossing.core.models import Playlist, PlaylistRef, Track
from tunecrossing.core.normalize import normalize_for_match, string_variants
from tunecrossing.services.base import AuthStrategy, Capabilities, MusicService

# --- выдуманный каталог назначения (source_service="demo") ---------------------

def _catalog_track(
    source_id: str,
    title: str,
    artists: tuple[str, ...],
    *,
    album: str | None,
    duration_ms: int,
    isrc: str | None = None,
) -> Track:
    return Track(
        title=title,
        artists=artists,
        album=album,
        duration_ms=duration_ms,
        isrc=isrc,
        source_service="demo",
        source_id=source_id,
    )


def demo_catalog() -> list[Track]:
    """Фиктивный каталог назначения демо-сервиса."""
    return [
        _catalog_track("demo-cat-mist", "Туманы над водой", ("Лунный Хор",),
                       album="Северные берега", duration_ms=204_000, isrc="DEMO26000001"),
        _catalog_track("demo-cat-mist-lat", "Tumany nad vodoi", ("Lunniy Hor",),
                       album="Severnye berega", duration_ms=204_000, isrc="DEMO26000001"),
        _catalog_track("demo-cat-bridge", "Каменный мост", ("Эхо Вершин",),
                       album="Горные тропы", duration_ms=187_000, isrc="DEMO26000002"),
        _catalog_track("demo-cat-bridge-lat", "Kamenny most", ("Echo Vershin",),
                       album="Gornye tropy", duration_ms=187_000, isrc="DEMO26000002"),
        _catalog_track("demo-cat-lighthouse", "Зимний маяк", ("Полярная Лиса",),
                       album="Северные берега", duration_ms=231_000, isrc="DEMO26000003"),
        _catalog_track("demo-cat-waltz", "Снежный вальс", ("Лунный Хор",),
                       album="Первый снег", duration_ms=176_000, isrc="DEMO26000004"),
        # Та же песня, что в исходном списке, но заметно длиннее -> зона review.
        _catalog_track("demo-cat-road-long", "Песнь о дороге", ("Ветры Степей",),
                       album="Долгий путь", duration_ms=300_000, isrc="DEMO26000005"),
        _catalog_track("demo-cat-river", "Река в апреле", ("Тихие Струны",),
                       album="Весенняя вода", duration_ms=198_000, isrc="DEMO26000006"),
    ]


def demo_source_playlists() -> list[Playlist]:
    """Фиктивные исходные плейлисты демо-сервиса (то, что читает пользователь демо)."""
    mist = Track(title="Туманы над водой", artists=("Лунный Хор",),
                 album="Северные берега", duration_ms=204_000, isrc="DEMO26000001",
                 source_service="demo", source_id="demo-src-mist")
    bridge = Track(title="Каменный мост", artists=("Эхо Вершин",),
                   album="Горные тропы", duration_ms=187_000,
                   source_service="demo", source_id="demo-src-bridge")
    road = Track(title="Песнь о дороге", artists=("Ветры Степей",),
                 album="Долгий путь", duration_ms=180_000,
                 source_service="demo", source_id="demo-src-road")
    ghost = Track(title="Несуществующая мелодия", artists=("Призрачный Оркестр",),
                  album="Тишина", duration_ms=150_000,
                  source_service="demo", source_id="demo-src-ghost")
    waltz = Track(title="Снежный вальс", artists=("Лунный Хор",),
                  album="Первый снег", duration_ms=176_000,
                  source_service="demo", source_id="demo-src-waltz")
    river = Track(title="Река в апреле", artists=("Тихие Струны",),
                  album="Весенняя вода", duration_ms=198_000,
                  source_service="demo", source_id="demo-src-river")
    evening = Playlist(
        id="demo-pl-evening", name="Вечер у реки",
        tracks=[mist, bridge, road, ghost],
        owner="Демо-пользователь", source="demo",
    )
    road_trip = Playlist(
        id="demo-pl-road", name="Дорога и туман",
        tracks=[waltz, river, mist],
        owner="Демо-пользователь", source="demo",
    )
    return [evening, road_trip]


def demo_liked_tracks() -> list[Track]:
    src = demo_source_playlists()
    return [src[0].tracks[0], src[1].tracks[0]]


def _tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for variant in string_variants(text):
        tokens.update(normalize_for_match(variant).split())
    return tokens


class DemoAuthStrategy(AuthStrategy):
    """Демо-вход: всегда «вошёл», имя — «Демо-пользователь»."""

    def __init__(self, display_name: str = "Демо-пользователь") -> None:
        self._display_name = display_name
        self._signed_in = True

    def login(self) -> str | None:
        self._signed_in = True
        return self._display_name

    def restore(self) -> bool:
        self._signed_in = True
        return True

    def logout(self) -> None:
        self._signed_in = False

    @property
    def is_signed_in(self) -> bool:
        return self._signed_in

    @property
    def display_name(self) -> str | None:
        return self._display_name if self._signed_in else None


class DemoService(MusicService):
    """Демо-адаптер: чтение фиктивной библиотеки, поиск с near-match, запись в память."""

    name = "demo"
    display_name_ru = "Демо-режим"
    display_name_en = "Demo"

    def __init__(
        self,
        *,
        catalog: list[Track] | None = None,
        source_playlists: list[Playlist] | None = None,
        liked: list[Track] | None = None,
        auth: AuthStrategy | None = None,
    ) -> None:
        super().__init__(auth=auth or DemoAuthStrategy())
        self.capabilities = Capabilities(
            read_library=True,
            read_public_link=True,
            search=True,
            write_playlists=True,
            write_likes=True,
            write_needs_subscription=False,
            file_import_hint=True,
        )
        self._catalog = list(catalog) if catalog is not None else demo_catalog()
        self._source_playlists = (
            list(source_playlists) if source_playlists is not None else demo_source_playlists()
        )
        self._source_liked = list(liked) if liked is not None else demo_liked_tracks()
        # Состояние назначения (только память): созданные плейлисты и лайки.
        self.created_playlists: dict[str, Playlist] = {}
        self.destination_liked: list[Track] = []
        self._created_counter = 0

    # -- чтение ------------------------------------------------------------------
    def read_liked_tracks(self) -> list[Track]:
        return list(self._source_liked)

    def list_playlists(self) -> list[PlaylistRef]:
        refs = [playlist.to_ref() for playlist in self._source_playlists]
        refs.append(PlaylistRef(
            id="demo-liked", name="Любимые треки", track_count=len(self._source_liked)
        ))
        return refs

    def _find_playlist(self, ref_or_id: str) -> Playlist | None:
        for playlist in self._source_playlists:
            if playlist.id == ref_or_id or playlist.name == ref_or_id:
                return playlist
        if ref_or_id == "demo-liked":
            return Playlist(id="demo-liked", name="Любимые треки",
                            tracks=list(self._source_liked), kind="likes", source="demo")
        return self.created_playlists.get(ref_or_id)

    def read_playlist(self, ref_or_link: PlaylistRef | str) -> Playlist:
        ref_id = ref_or_link.id if isinstance(ref_or_link, PlaylistRef) else str(ref_or_link)
        playlist = self._find_playlist(ref_id)
        if playlist is None and isinstance(ref_or_link, PlaylistRef):
            playlist = self._find_playlist(ref_or_link.name)
        if playlist is None:
            raise ServiceNotFoundError(
                "Не получилось найти демо-плейлист. Проверьте название или ссылку."
            )
        return Playlist(
            id=playlist.id, name=playlist.name, tracks=list(playlist.tracks),
            owner=playlist.owner, source=playlist.source or "demo", kind=playlist.kind,
        )

    def read_public_link(self, url: str) -> Playlist:
        candidate = url.rstrip("/").rsplit("/", 1)[-1]
        playlist = self._find_playlist(candidate) or self._find_playlist(url)
        if playlist is None:
            raise ServiceNotFoundError(
                "Похоже, этот плейлист закрыт или ссылка устарела. "
                "В демо работают ссылки вида demo://playlist/demo-pl-evening."
            )
        return self.read_playlist(playlist.id or "")

    # -- поиск ---------------------------------------------------------------------
    def search_catalog(self, query: Track) -> list[Track]:
        query_tokens = _tokens(query.title)
        for artist in query.artists:
            query_tokens.update(_tokens(artist))
        if query.isrc:
            exact = [t for t in self._catalog if t.isrc == query.isrc]
            rest = [
                t for t in self._catalog
                if t not in exact
                and _tokens(t.title) & _tokens(query.title)
            ]
            return exact + rest
        scored: list[tuple[int, int, Track]] = []
        for position, track in enumerate(self._catalog):
            overlap = len(query_tokens & _tokens(track.title))
            artist_overlap = 0
            for artist in track.artists:
                artist_overlap += len(query_tokens & _tokens(artist))
            if overlap or artist_overlap:
                scored.append((-(overlap * 2 + artist_overlap), position, track))
        scored.sort(key=lambda item: (item[0], item[1]))
        return [track for _neg, _pos, track in scored]

    # -- запись (только отсутствующие, без дублей) ----------------------------------
    def create_playlist(self, name: str) -> str:
        self._created_counter += 1
        playlist_id = f"demo-created-{self._created_counter}"
        self.created_playlists[playlist_id] = Playlist(
            id=playlist_id, name=name, tracks=[], source="demo"
        )
        return playlist_id

    @staticmethod
    def _append_missing(target: list[Track], tracks: Iterable[Track]) -> None:
        keys = {track.identity_key() for track in target}
        for track in tracks:
            key = track.identity_key()
            if key not in keys:
                target.append(track)
                keys.add(key)

    def add_tracks(self, playlist_id: str, tracks: Iterable[Track]) -> None:
        playlist = self.created_playlists.get(playlist_id)
        if playlist is None:
            raise ServiceNotFoundError("Плейлист назначения не найден в демо-состоянии.")
        self._append_missing(playlist.tracks, tracks)

    def like_tracks(self, tracks: Iterable[Track]) -> None:
        self._append_missing(self.destination_liked, tracks)

    # -- удобные проверки состояния для тестов ---------------------------------------
    def destination_playlist_tracks(self, playlist_id: str) -> list[Track]:
        playlist = self.created_playlists.get(playlist_id)
        return list(playlist.tracks) if playlist else []

    def destination_playlist_by_name(self, name: str) -> Playlist | None:
        for playlist in self.created_playlists.values():
            if playlist.name == name:
                return playlist
        return None
