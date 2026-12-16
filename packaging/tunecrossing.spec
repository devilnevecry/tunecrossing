# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir для Tunecrossing (Windows/macOS/Linux).

Точка входа: tunecrossing.__main__ (src/tunecrossing/__main__.py -> app.main).
UI-статика пакета (html/css/js) кладётся в _internal/tunecrossing/ui на Windows/Linux
и в Tunecrossing.app/Contents/Resources/tunecrossing/ui на macOS (BUNDLE укладывает _internal туда же).

Браузеры Playwright (Chromium/Edge/Chrome) в дистрибутив НЕ входят никогда:
Playwright нужен только как драйвер уже установленного у пользователя браузера.
Пакет playwright в сборке — только Python-код + его driver node (нужен лишь при
реальном robot-логине); браузерные бинарники исключаются xvfb/хуком ниже
и дополнительно режутся пост-проверкой в релизном конвейере
(scripts/check_no_secrets.py по распакованному артефакту).
Тесты в сборку не входят (spec их не собирает).
"""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = []
datas += collect_data_files("tunecrossing.ui", includes=["*.html", "*.css", "*.js"])
# Явный путь к UI из файловой системы — не зависим от того, как pip-editable
# резолвит пакет tunecrossing.ui в CI (collect_data_files там может дать пусто).
import os as _os

_ui_src = _os.path.join(_os.path.abspath(SPECPATH), "..", "src", "tunecrossing", "ui")
if _os.path.isfile(_os.path.join(_ui_src, "index.html")):
    datas.append((_ui_src, "tunecrossing/ui"))
# playwright driver node и метаданные пакета — без браузеров (см. excludes ниже)
try:
    datas += collect_data_files("playwright", includes=["driver/package/*", "*.json"])
except Exception:
    pass

hiddenimports = []
hiddenimports += collect_submodules("tunecrossing")
# keyring: бэкенды по платформам подтягиваются динамически
hiddenimports += [
    "keyring",
    "keyring.backends.Windows",
    "keyring.backends.macOS",
    "keyring.backends.kwallet",
    "keyring.backends.SecretService",
    "keyring.backends.chainer",
    "keyring.backends.fail",
    # pywebview платформы (edgechromium на Windows, cocoa на macOS, gtk/qt на Linux)
    "webview",
    "webview.platforms.edgechromium",
    "webview.platforms.cocoa",
    "webview.platforms.gtk",
    "webview.platforms.qt",
    "webview.platforms.android",
    # playwright — только драйвер, без браузеров
    "playwright",
    "playwright.sync_api",
    "playwright.async_api",
]

a = Analysis(
    ["../src/tunecrossing/__main__.py"],
    pathex=["../src"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # тесты и лишние тяжёлые модули не нужны в проде
    excludes=[
        "pytest",
        "pytest_asyncio",
        "mypy",
        "ruff",
        "IPython",
        "tkinter",
        "matplotlib",
        "numpy",
        "pandas",
        # браузерные бинарники Playwright никогда не собираем:
        # пакет playwright тащит только driver; chromium/firefox/webkit сюда не попадают,
        # потому что мы никого не устанавливаем (playwright install не вызывается).
        "playwright._impl._transport",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Tunecrossing",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,  # windowed на Windows/macOS; --check в windowed-режиме не печатает в консоль
    disable_windowed_traceback=False,
    argv_emulation=True,  # macOS: аргументы/открытие файлов как у нативного приложения
    target_arch=None,
    codesign_identity=None,  # v1 без подписи (ADR-008)
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Tunecrossing",
)

# macOS: .app бандл поверх onedir-сборки (на Windows/Linux блок не выполняется)
import sys as _sys

if _sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Tunecrossing.app",
        icon=None,
        bundle_identifier="com.tunecrossing.app",
        info_plist={
            "NSHighResolutionCapable": "True",
            "LSMinimumSystemVersion": "11.0",
        },
    )
