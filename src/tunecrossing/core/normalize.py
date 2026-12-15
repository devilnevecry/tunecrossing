"""Нормализация строк, транслитерация RU<->EN и варианты для скоринга (ARCH §6.3).

Сырые значения в ``Track`` не изменяются: нормализация живёт только внутри
матчера. Транслитерация строится в обе стороны; обратная неоднозначна, поэтому
для сравнения хранятся все варианты, а не одна «каноническая» форма.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Кириллица -> латиница. Схема практическая (не паспортная ISO): ъ/ь опускаются,
# ё -> yo, щ -> shch, ю -> yu, я -> ya.
_RU_TO_EN: dict[str, str] = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "yo",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}

# Латиница -> кириллица: сначала многобуквенные соответствия (жадное сканирование).
_EN_DIGRAPHS: tuple[tuple[str, str], ...] = (
    ("shch", "щ"),
    ("shh", "щ"),
    ("sch", "щ"),
    ("kh", "х"),
    ("zh", "ж"),
    ("ts", "ц"),
    ("ch", "ч"),
    ("sh", "ш"),
    ("yu", "ю"),
    ("ya", "я"),
    ("yo", "ё"),
    ("ye", "е"),
    ("iy", "ий"),  # только в конце слова: Yuriy -> Юрий (см. translit_en_to_ru)
)

_EN_TO_RU: dict[str, str] = {
    "a": "а",
    "b": "б",
    "c": "ц",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "дж",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "ы",
    "z": "з",
}


def translit_ru_to_en(text: str) -> str:
    """Транслитерация кириллицы в латиницу (сохраняет регистр первой буквы)."""
    out: list[str] = []
    for ch in text:
        lower = ch.casefold()
        replacement = _RU_TO_EN.get(lower)
        if replacement is None:
            out.append(ch)
            continue
        if ch.isupper() and replacement:
            replacement = replacement[0].upper() + replacement[1:]
        out.append(replacement)
    return "".join(out)


def translit_en_to_ru(text: str) -> str:
    """Транслитерация латиницы в кириллицу (жадное сканирование диграфов)."""
    out: list[str] = []
    i = 0
    while i < len(text):
        matched = False
        for latin, cyrillic in _EN_DIGRAPHS:
            chunk = text[i : i + len(latin)]
            if latin == "iy" and i + len(latin) < len(text) \
                    and text[i + len(latin)].isalpha():
                continue
            if chunk.casefold() == latin:
                if chunk[:1].isupper():
                    cyrillic = cyrillic[0].upper() + cyrillic[1:]
                out.append(cyrillic)
                i += len(latin)
                matched = True
                break
        if matched:
            continue
        ch = text[i]
        lower = ch.casefold()
        if lower in _EN_TO_RU and ("a" <= lower <= "z"):
            replacement = _EN_TO_RU[lower]
            if ch.isupper():
                replacement = replacement[0].upper() + replacement[1:]
            out.append(replacement)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


_PUNCT_RE = re.compile(r"[^\w\s]", flags=re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Базовая нормализация: регистр, пунктуация и скобки -> пробел, схлопнуть пробелы."""
    lowered = text.casefold().replace("_", " ")
    spaced = _PUNCT_RE.sub(" ", lowered)
    return _WHITESPACE_RE.sub(" ", spaced).strip()


_FEATURING_RE = re.compile(
    r"\s*(?:[-–—(]\s*)?(?:feat\.?|ft\.?|featuring|при\s+участии)\b.*$",
    flags=re.IGNORECASE,
)
_BRACKET_RE = re.compile(r"\s*[\(\[\{][^\)\]\}]*[\)\]\}]")
_DASH_VERSION_RE = re.compile(
    r"\s+[-–—]\s*(?:remaster(?:ed)?|live|концертная\s+версия|radio\s+edit|"
    r"single\s+version|album\s+version|version|edit|remix|mix|version\s*\d+.*|"
    r"remaster(?:ed)?\s*\d{4}.*)\b.*$",
    flags=re.IGNORECASE,
)
_TRAILING_VERSION_RE = re.compile(
    r"(?:\s+(?:remaster(?:ed)?|live|radio\s+edit|single\s+version|"
    r"album\s+version|version|edit|remix|acoustic|instrumental))"
    r"(?:\s+\d{4})?\s*$",
    flags=re.IGNORECASE,
)
_TRAILING_SEPARATORS_RE = re.compile(r"[\s\-–—|,:;]+$")


def split_featuring(text: str) -> tuple[str, str]:
    """Разделить «основная часть feat. гость» на (основная, featuring-часть)."""
    match = _FEATURING_RE.search(text)
    if not match:
        return text.strip(), ""
    main = _TRAILING_SEPARATORS_RE.sub("", text[: match.start()]).strip()
    return main, text[match.start() :].strip()


def strip_versions(text: str) -> str:
    """Отбросить из основной формы служебные хвосты версий.

    Убирает featuring-часть, скобочные группы ``(Live)``/``[Remastered 2011]``,
    суффиксы вида ``- Remastered 2011``, ``- Live``, ``Remastered``, ``Radio Edit``.
    Регистр оставшейся части сохраняется; сырой ``Track.title`` не меняется.
    """
    result = text.strip()
    result = split_featuring(result)[0]
    result = _BRACKET_RE.sub("", result)
    result = _DASH_VERSION_RE.sub("", result)
    while True:
        stripped = _TRAILING_VERSION_RE.sub("", result).strip()
        if stripped == result:
            break
        result = stripped
    result = _TRAILING_SEPARATORS_RE.sub("", result).strip()
    return _WHITESPACE_RE.sub(" ", result).strip()


def normalize_for_match(text: str) -> str:
    """Полная нормализация для скоринга: версии прочь, затем базовая нормализация."""
    return normalize_text(strip_versions(text))


def string_variants(text: str) -> list[str]:
    """Варианты строки: оригинал, транслит в обе стороны и очищенные от версий формы."""
    candidates = [
        text,
        translit_ru_to_en(text),
        translit_en_to_ru(text),
        strip_versions(text),
        strip_versions(translit_ru_to_en(text)),
        strip_versions(translit_en_to_ru(text)),
    ]
    seen: set[str] = set()
    result: list[str] = []
    for candidate in candidates:
        cleaned = candidate.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def text_variants(track: object) -> list[tuple[str, tuple[str, ...]]]:
    """Варианты (название, исполнители) трека для межъязыкового скоринга.

    Возвращает пары ``(title_variant, artists_variant_tuple)``: оригинал,
    транслит кириллица->латиница, транслит латиница->кириллица и формы без
    версий/featuring. Матчер берёт максимум скора по всем парам вариантов
    источника и кандидата.
    """
    title: str = getattr(track, "title", "") or ""
    artists: Iterable[str] = getattr(track, "artists", ()) or ()

    title_variants = string_variants(title)

    artist_tuples: list[tuple[str, ...]] = []
    artists_list = list(artists)
    artist_tuples.append(tuple(artists_list))
    artist_tuples.append(tuple(translit_ru_to_en(a) for a in artists_list))
    artist_tuples.append(tuple(translit_en_to_ru(a) for a in artists_list))
    artist_tuples.append(tuple(split_featuring(a)[0] for a in artists_list))
    artist_tuples.append(tuple(strip_versions(a) for a in artists_list))

    unique_artists: list[tuple[str, ...]] = []
    seen_artist_tuples: set[tuple[str, ...]] = set()
    for variant_tuple in artist_tuples:
        cleaned = tuple(a.strip() for a in variant_tuple if a.strip())
        if cleaned not in seen_artist_tuples:
            seen_artist_tuples.add(cleaned)
            unique_artists.append(cleaned)

    combos: list[tuple[str, tuple[str, ...]]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for title_variant in title_variants:
        for artists_variant in unique_artists:
            combo = (title_variant, artists_variant)
            if combo not in seen:
                seen.add(combo)
                combos.append(combo)
    return combos


def track_variants(track: object) -> list[tuple[str, tuple[str, ...]]]:
    """Алиас :func:`text_variants`."""
    return text_variants(track)
