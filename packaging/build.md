# Локальная сборка Tunecrossing (для разработчиков)

Короткая инструкция. Полная (CI/релиз по тегу) — `.github/workflows/release.yml`.

## Что нужно

- Python 3.12;
- зависимости desktop: `pip install -e ".[desktop]"` + `pip install pyinstaller`;
- на macOS дополнительно ничего (Xcode не требуется), но сборка `.app` работает только на macOS.

## Команды (Windows, PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[desktop]"
pip install pyinstaller
pyinstaller packaging\tunecrossing.spec --noconfirm
```

На macOS/Linux — те же шаги с `python3 -m venv .venv` и `.venv/bin/activate`.

## Что получится

- Windows/Linux: `dist/Tunecrossing/` (onedir) — внутри `Tunecrossing.exe`, рядом папка `_internal/`,
  UI лежит в `_internal/tunecrossing/ui/` (`index.html`, `styles.css`, `app.js`).
- macOS: `dist/Tunecrossing.app/` плюс onedir-папка `dist/Tunecrossing/`.

Браузеры Playwright (Chromium/Edge/Chrome) в дистрибутив **не входят**: в сборке только
Python-пакет `playwright` и его driver node — он нужен лишь при настоящем входе через
установленный у пользователя браузер. `playwright install` при сборке не вызывается.

## Проверка после сборки

```powershell
# структура
Test-Path dist\Tunecrossing\_internal\tunecrossing\ui\index.html
# smoke (консольная сборка или python -m ...)
python -m tunecrossing --check
```

Windowed-сборка (`console=False`) в консоль ничего не печатает — для smoke используйте
`python -m tunecrossing --check` из исходников либо соберите временно консольный вариант.

Имена проверочных скриптов: запускаемые файлы — `scripts/check_no_secrets.py` и
`scripts/check_auth_flows.py` (в ARCHITECTURE.md они написаны через дефис:
`check-no-secrets.py` / `check-auth-flows.py` — это те же скрипты).

## Важно: без подписи (unsigned v1)

Сборка v1 не подписана (см. ADR-008). Windows покажет SmartScreen
(«Подробнее» → «Выполнить в любом случае»), macOS — Gatekeeper
(«Системные настройки → Открыть всё равно» / Open Anyway). Это ожидается и задокументировано
в README и в настройках приложения. К релизам прикладываются SHA-256 контрольные суммы —
сверяйте скачанный архив по ним.
