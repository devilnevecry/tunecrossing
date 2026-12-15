"""Нормализация, strip_versions, транслитерация и варианты."""

from tunecrossing.core.models import Track
from tunecrossing.core.normalize import (
    normalize_text,
    split_featuring,
    string_variants,
    strip_versions,
    text_variants,
    translit_en_to_ru,
    translit_ru_to_en,
)


def test_normalize_text_case_punct_brackets():
    assert normalize_text("  Песня (Live)!  ") == "песня live"
    assert normalize_text("AC/DC — Back_In_Black") == "ac dc back in black"
    assert normalize_text("ЁЛКА") == "ёлка"


def test_strip_versions_suffixes():
    assert strip_versions("Song - Remastered 2011") == "Song"
    assert strip_versions("Song (Live at Wembley)") == "Song"
    assert strip_versions("Song [Remastered]") == "Song"
    assert strip_versions("Song - Live") == "Song"
    assert strip_versions("Song Remastered") == "Song"
    assert strip_versions("Song (Radio Edit)") == "Song"


def test_strip_versions_featuring():
    assert strip_versions("Song feat. Guest") == "Song"
    assert strip_versions("Song ft. Guest") == "Song"
    assert split_featuring("Main Artist feat. Guest") == ("Main Artist", "feat. Guest")


def test_translit_ru_to_en_full_alphabet_spot_checks():
    assert translit_ru_to_en("Привет") == "Privet"
    assert translit_ru_to_en("Москва") == "Moskva"
    assert translit_ru_to_en("Ёлка") == "Yolka"
    assert translit_ru_to_en("Щука") == "Shchuka"
    assert translit_ru_to_en("Юрий") == "Yuriy"
    assert translit_ru_to_en("Ярослав") == "Yaroslav"
    assert translit_ru_to_en("Эхо") == "Ekho"
    # ъ и ь опускаются в принятой схеме
    assert translit_ru_to_en("объект") == "obekt"
    assert translit_ru_to_en("соль") == "sol"


def test_translit_en_to_ru_spot_checks():
    assert translit_en_to_ru("Privet") == "Привет"
    assert translit_en_to_ru("Moskva") == "Москва"
    assert translit_en_to_ru("Yuriy") == "Юрий"
    assert translit_en_to_ru("Shchuka") == "Щука"
    assert translit_en_to_ru("Anna") == "Анна"


def test_string_and_text_variants_include_translits():
    assert "Privet" in string_variants("Привет")
    track = Track(title="Туманы над водой", artists=("Лунный Хор",))
    variants = text_variants(track)
    titles = {title for title, _artists in variants}
    assert "Туманы над водой" in titles
    assert "Tumany nad vodoy" in titles
    artists_flat = {a for _t, artists in variants for a in artists}
    # Наша схема: х -> kh, й -> y. Демо-каталог держит вариант с h ("Lunniy Hor")
    # как near-match; скоринг берёт максимум по вариантам с обеих сторон.
    assert "Lunnyy Khor" in artists_flat


def test_track_isrc_normalization_and_cache_keys():
    track = Track(title="Song", artists=("Artist",), isrc="demo-2600-0001",
                  source_service="file", source_id=None)
    assert track.isrc == "DEMO26000001"
    assert track.isrc_key() == "isrc:DEMO26000001"
    assert track.normalized_key().startswith("norm:")
    other = Track(title="Song", artists=("Artist",), source_service="demo", source_id="x1")
    assert other.cache_key() == "svc:demo:x1"
    assert other.identity_key() == "demo:x1"
