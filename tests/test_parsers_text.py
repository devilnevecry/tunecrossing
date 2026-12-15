"""Тесты текстового парсера: разделители, префиксы, соглашения."""

import pytest

from tunecrossing.parsers import parse_text_list
from tunecrossing.parsers.text_list import split_artist_title


def test_em_dash_artist_first():
    tracks = parse_text_list("Лунный Хор — Туманы над водой\nЭхо Вершин — Каменный мост")
    assert [t.title for t in tracks] == ["Туманы над водой", "Каменный мост"]
    assert tracks[0].artists == ("Лунный Хор",)
    assert tracks[0].source_service == "file"


def test_separator_variants():
    text = (
        "Артист А – Название один\n"
        "Артист Б - Название два\n"
        "Артист В | Название три\n"
        "Артист Г: Название четыре\n"
    )
    tracks = parse_text_list(text)
    assert [t.artists[0] for t in tracks] == ["Артист А", "Артист Б", "Артист В", "Артист Г"]
    assert [t.title for t in tracks][-1] == "Название четыре"


def test_em_dash_priority_over_colon():
    artist, title = split_artist_title("Артист — Название: подзаголовок")
    assert artist == "Артист"
    assert title == "Название: подзаголовок"


def test_skips_empty_and_comments():
    tracks = parse_text_list("\n# комментарий\n\nИсполнитель — Песня\n   \n")
    assert len(tracks) == 1
    assert tracks[0].title == "Песня"


def test_tolerates_number_bullet_and_quotes():
    text = (
        "1. Исполнитель — Первая\n"
        "2) Исполнитель — Вторая\n"
        "- Исполнитель — Третья\n"
        '"Исполнитель — Четвёртая"'
    )
    tracks = parse_text_list(text)
    assert [t.title for t in tracks] == ["Первая", "Вторая", "Третья", "Четвёртая"]
    assert all(t.artists == ("Исполнитель",) for t in tracks)


def test_no_separator_goes_to_title():
    tracks = parse_text_list("Просто название без исполнителя")
    assert tracks[0].title == "Просто название без исполнителя"
    assert tracks[0].artists == ()


def test_garbage_raises_ru_value_error():
    with pytest.raises(ValueError, match="Не получилось прочитать файл"):
        parse_text_list("\n# только комментарий\n\n")
