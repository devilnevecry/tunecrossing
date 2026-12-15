# Changelog

Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/), версии проекта — по SemVer.

## [Unreleased]

## [0.1.0] - 2026-12-15

### Added

- Мастер переноса из 5 шагов (источник → список → назначение → состав → проверка/перенос) на pywebview + локальном HTML/CSS/JS UI (RU/EN, светлая/тёмная тема), demo-режим без аккаунтов и MockApi-fallback для браузерного запуска (`?demo=1`).
- Демо- и mock-адаптеры с выдуманным каталогом; ядро: парсеры текста/CSV/JSON/M3U/iTunes XML, нормализация и транслитерация RU↔EN, скоринг RapidFuzz с ISRC и якорем длительности ±3000 мс, журнал SQLite (jobs/items/write_keys/match_cache/isrc_index) с идемпотентной записью и dry-run по умолчанию при первом запуске.
- Paths вне Git: Yandex — Implicit Flow + тонкий собственный REST (без секретов в коде); Spotify — веб-сессия в установленном браузере, harvest persisted-хэшей в рантайме, запись пачками с перечитыванием назначения; Apple — `media-user-token` в keyring, анонимный bearer из публичного JS, пейсинг ~1 запрос/с, только добавление в избранное, HTTP 40015 → «нужна подписка».
  - **UNVERIFIED:** живой вход и запись на настоящих аккаунтах ещё не проверены — ручные тесты автора `docs/MANUAL_TESTS.md` (MT-01…MT-13) в процессе; бесплатная запись Spotify/Yandex и анонимный поиск Spotify до прохождения не обещаются.
- Упаковка PyInstaller onedir (Windows windowed, macOS `.app`), unsigned v1 со SmartScreen/Gatekeeper-подсказками в настройках и README; CI (Windows+Ubuntu: ruff, mypy core, pytest, node --check, офлайн check-скрипты) и release по тегу `v*` с SHA256SUMS; документация (README RU/EN, CONTRIBUTING, AUTH, ADDING_A_SERVICE, MANUAL_TESTS, SECURITY, ROADMAP).
