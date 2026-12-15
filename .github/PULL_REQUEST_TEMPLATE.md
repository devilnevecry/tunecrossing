## Что и зачем / What and why

<!-- Одна логическая правка на PR; Conventional Commit стиль в заголовке / One logical change per PR -->

## Проверки / Checks

- [ ] `pytest -q` — зелёно
- [ ] `ruff check src tests scripts` — чисто
- [ ] `mypy src/tunecrossing/core` — без новых ошибок (если трогали core)
- [ ] `node --check src/tunecrossing/ui/app.js` (если трогали UI)
- [ ] `python scripts/check_no_secrets.py` и `python scripts/check_auth_flows.py` — PASS
- [ ] `python -m tunecrossing --check` работает

## Секреты и аккаунты / Secrets and accounts

- [ ] Нет реальных аккаунтов, паролей, токенов и кук в коде, тестах и описании PR
- [ ] Новых общих секретов не вшито; публичные идентификаторы не выдаются за секреты и наоборот
- [ ] Живые проверки (если нужны) заведены в `docs/MANUAL_TESTS.md` как UNVERIFIED, а не обещаны в UI

## Документация / Docs

- [ ] `CHANGELOG.md` (Unreleased) обновлён, если меняется поведение
- [ ] `docs/AUTH.md` / `docs/ADDING_A_SERVICE.md` обновлены, если затронуты вход/контракт сервиса
