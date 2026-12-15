# Contributing / Как участвовать

Спасибо за интерес! Tunecrossing — локальное desktop-приложение (pywebview + Python), без сервера и без телеметрии. Этот файл — короткий путь в разработку.

## Dev setup (Python 3.12)

```powershell
# Windows (PowerShell); на macOS/Linux venv-пути .venv/bin/...
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev,desktop]"
```

Что ставится:

- `.[dev]` — pytest, ruff, mypy;
- `.[desktop]` — pywebview (окно) и playwright (драйвер уже установленного у пользователя браузера; браузеры при этом **не скачиваются** — `playwright install` для тестов не нужен).

## Проверки перед пушем

```bash
pytest -q
ruff check src tests scripts
mypy src/tunecrossing/core
node --check src/tunecrossing/ui/app.js
python scripts/check_no_secrets.py
python scripts/check_auth_flows.py
python -m tunecrossing --check
```

CI (`.github/workflows/ci.yml`) гоняет то же на Windows и Ubuntu. Имена скриптов в ARCHITECTURE.md записаны через дефис (`check-no-secrets.py` / `check-auth-flows.py`) — запускаемые файлы используют подчёркивания.

## Демо-режим без аккаунтов

- В приложении: карточка «Демо-режим» на первом шаге мастера.
- В браузере (без pywebview): открыть `src/tunecrossing/ui/index.html?demo=1` — работает MockApi с выдуманными данными, сеть настоящая не используется.

## Правила тестов

- **Никаких реальных аккаунтов, паролей и токенов в тестах и PR.** Только demo/mock-адаптеры и синтетические фикстуры (`tests/` генерирует фейковые JWT — они не настоящие и не должны попадать в продакшен-код).
- Браузерный Playwright в CI не запускается: тесты идут по mock/demo путям.
- Санитайзер диагностики покрыт тестами на фиктивных секретах — новая ветка диагностики без теста не принимается.

## Секреты: жёсткие правила

- Никаких общих `client_secret`, developer-токенов или приватных ключей в коде, тестах, доках и собранном артефакте. Публичные идентификаторы (например, публичный `client_id` Яндекса) секретами не являются и могут жить в коде открыто.
- `scripts/check_no_secrets.py` обязан оставаться зелёным; он ищет паттерны, а не значения, и сам заимствованный секрет в нём не зашит.
- Нашли в PR чужой токен/пароль — остановитесь и сообщите автору приватно (см. [SECURITY.md](SECURITY.md)), не комментируйте значение в публичном обсуждении.

## Коммиты

Conventional Commits: `feat:`, `fix:`, `docs:`, `test:`, `chore:`, `refactor:` + краткое описание. Один коммит — одна логическая правка. Ветку под задачу называет автор мейнтейна (в worktree — `agent/<account>/<task>`).

## Что почитать перед первой правкой

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — ядро, адаптеры, журнал, матчер;
- [docs/DECISIONS.md](docs/DECISIONS.md) — ADR и отвергнутые альтернативы;
- [docs/AUTH.md](docs/AUTH.md) — стратегии входа по сервисам;
- [docs/ADDING_A_SERVICE.md](docs/ADDING_A_SERVICE.md) — контракт нового сервиса;
- [docs/MANUAL_TESTS.md](docs/MANUAL_TESTS.md) — что проверяет только автор на живых аккаунтах (это не CI).
