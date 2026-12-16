/* Tunecrossing UI: vanilla JS, no build step, no CDN (offline).
   Real bridge: window.pywebview.api (desktop). Fallback MockApi below is used
   ONLY when the page is opened directly in a browser (e.g. ?demo=1) without
   pywebview — clearly a mock with fictional data, never used on desktop. */
"use strict";

const I18N = {
  ru: {
    "app.name": "Tunecrossing",
    "app.tagline": "Перевези свою музыку на другой берег",
    "app.settings": "Настройки",
    "app.demo_banner": "Демо-режим: выдуманные песни и плейлисты. Настоящая музыка не трогается.",
    "app.demo_exit": "Выйти из демо-режима",
    "wizard.step.source": "Откуда",
    "wizard.step.list": "Список",
    "wizard.step.destination": "Куда",
    "wizard.step.contents": "Что переносим",
    "wizard.step.review": "Проверка",
    "common.back": "Назад",
    "common.continue": "Продолжить",
    "common.cancel": "Отмена",
    "common.later": "Позже",
    "common.details": "Подробнее",
    "wizard.source.title": "Откуда берём музыку?",
    "wizard.source.subtitle": "Выберите сервис или дайте свой список.",
    "service.yandex": "Яндекс Музыка",
    "service.apple": "Apple Music",
    "service.card_library": "Ваши плейлисты",
    "service.card_likes": "Любимые треки (Мне нравится)",
    "service.status_logged_in": "✓ Вы уже вошли",
    "service.status_logged_in_as": "✓ Вы вошли как {name}",
    "service.status_signed_out": "Не вошли",
    "service.own_list_title": "Свой список",
    "service.own_list_desc": "Текст или файл — без входа куда-либо",
    "wizard.list.title": "Дайте список",
    "wizard.list.tab_likes": "Любимые треки",
    "wizard.list.tab_library": "Плейлисты",
    "wizard.list.tab_link": "Ссылка",
    "wizard.list.tab_text": "Текст",
    "wizard.list.tab_file": "Файл",
    "wizard.list.read_likes": "Прочитать любимые треки",
    "wizard.list.read_library": "Прочитать плейлисты",
    "wizard.list.link_placeholder": "Вставьте ссылку на публичный плейлист",
    "wizard.list.check_link": "Проверить ссылку",
    "wizard.list.link_found": "✓ Найдено: плейлист «{name}», {count} треков",
    "wizard.list.link_limited_embed": "Это первые 100 треков — у такого списка нет точных данных для проверки совпадений",
    "wizard.list.text_placeholder": "Исполнитель — Название",
    "wizard.list.text_separators": "Подойдут разделители: — – - : |",
    "wizard.list.text_recognized": "Распознано треков: {count}",
    "wizard.list.file_choose": "Выбрать файл…",
    "wizard.list.file_formats": "Подходят файлы: текст (.txt), таблица (.csv), JSON (.json), список (.m3u/.m3u8), библиотека iTunes (.xml)",
    "wizard.list.file_read": "✓ Прочитано: «{file}» — {format}, {count} треков",
    "wizard.destination.title": "Куда переносим?",
    "wizard.destination.same_as_source": "Оттуда уже взяли музыку — выберите другой берег",
    "wizard.destination.signin_button": "Войти в {service} в браузере",
    "wizard.destination.subscription_warning": "Для переноса в Apple Music нужна активная подписка Apple Music (или пробный период). Без неё Apple не позволит создать плейлист и вернёт ошибку. Читать и искать можно и без подписки.",
    "wizard.destination.spotify_free_note": "На бесплатном аккаунте Spotify запись может не заработать — мы не знаем заранее. Попробуем и честно скажем, если не получится.",
    "wizard.destination.apple_file_notice": "Файлом в Apple Music перенести нельзя: Apple оставляет при импорте только песни, которые уже есть в вашей библиотеке. Мы подготовим файлы со списком — их можно открыть в любом плеере.",
    "consent.spotify.title": "Продолжить неофициальным способом?",
    "consent.spotify.body": "Tunecrossing откроет настоящий сайт Spotify в вашем браузере. Вы войдёте только там. Приложение сможет читать и записывать плейлисты от вашего имени, пока вы вошли. Мы не видим ваш пароль и никуда его не отправляем. Это неофициальный способ: Spotify может изменить правила или ограничить доступ в любой момент.",
    "consent.yandex.body": "Tunecrossing откроет настоящий сайт Яндекс Музыки в вашем браузере. Вы войдёте только там. Приложение сохранит разрешение на вашем компьютере и будет читать и записывать плейлисты от вашего имени, пока вы вошли. Мы не видим ваш пароль и никуда его не отправляем. Это неофициальный способ: Яндекс может изменить правила или ограничить доступ в любой момент.",
    "consent.apple.body": "Tunecrossing откроет настоящий сайт Apple Music в вашем браузере. Вы войдёте только там своим Apple ID. Приложение будет читать и записывать плейлисты от вашего имени, пока вы вошли. Мы не видим ваш пароль и никуда его не отправляем. Это неофициальный способ: Apple может изменить правила или ограничить доступ в любой момент.",
    "consent.details_note": "Вход — только в настоящем браузере на настоящем сайте сервиса. Профиль браузера хранится на вашем компьютере; «Выйти и удалить все данные» в настройках стирает его.",
    "consent.file_mode_only": "Только файловый режим",
    "consent.continue": "Продолжить",
    "wizard.contents.title": "Что переносим?",
    "wizard.contents.your_list": "Ваш список — {count} треков",
    "wizard.contents.likes_spotify": "Любимые треки — добавить в библиотеку",
    "wizard.contents.likes_yandex": "Любимые треки",
    "wizard.contents.likes_apple": "Добавить в избранное",
    "wizard.contents.likes_apple_note": "Только добавляем: Apple не разрешает убирать избранное через наш способ",
    "wizard.contents.dest_new": "Создать новый плейлист",
    "wizard.contents.playlist_name": "Название нового плейлиста",
    "wizard.contents.name_hint": "Подсказка: {name} — название исходного плейлиста",
    "wizard.contents.summary": "Выбрано: {playlists} плейлиста и любимые треки • всего {tracks} треков",
    "wizard.review.title": "Проверка и перенос",
    "wizard.review.summary": "Будет создано {playlists} плейлистов, {tracks} треков; не найдено ~{percent}%",
    "wizard.review.manual_needed": "Нужно проверить вручную: {count} треков",
    "wizard.review.dry_run": "Сначала только проверить — ничего не менять",
    "wizard.review.dry_run_first": "При первом запуске включено всегда",
    "wizard.review.dry_run_confirm": "Мы создадим плейлисты и добавим треки в ваш {service}. Это можно будет отменить только вручную в самом сервисе.",
    "wizard.review.no_preview": "Сначала дождитесь результатов проверки на этом экране.",
    "wizard.review.preview_cancel": "Отменить проверку",
    "wizard.review.preview_cancelled": "Проверка отменена. Можно вернуться назад и попробовать снова.",
    "wizard.review.dry_run_keep": "Оставить проверку",
    "wizard.review.start_check": "Начать проверку",
    "wizard.review.start_move": "Начать перенос",
    "wizard.review.progress_done": "Готово {done} из {total}",
    "wizard.review.progress_eta": "Осталось примерно {eta}",
    "wizard.review.progress_now": "Сейчас: {track}",
    "wizard.review.pause": "Пауза",
    "wizard.review.resume": "Продолжить",
    "wizard.review.stop": "Остановить",
    "wizard.review.results_title": "Итог",
    "wizard.review.col_status": "Состояние",
    "wizard.review.col_yours": "Ваш трек",
    "wizard.review.col_found": "Нашлось у {service}",
    "wizard.review.col_action": "Действие",
    "wizard.review.status_added": "Добавлено",
    "wizard.review.status_checked": "Проверено",
    "wizard.review.status_review": "Нужно проверить",
    "wizard.review.status_not_found": "Не найдено",
    "wizard.review.status_skipped": "Пропущено",
    "wizard.review.status_failed": "Ошибка",
    "wizard.review.pick_other": "Выбрать другую",
    "wizard.review.pick_use": "Использовать выбранную",
    "wizard.review.pick_none": "Оставить без этой песни",
    "wizard.review.export_csv": "Экспорт отчёта CSV",
    "wizard.review.new_transfer": "Новый перенос",
    "wizard.review.done_check": "Проверка завершена. Ничего не изменено. Можете выключить проверку и перенести по-настоящему.",
    "wizard.review.done_move": "Перенос завершён: добавлено {added} треков, пропущено {skipped}",
    "file_mode.result": "Мы ничего не изменили в {service}. Подготовленные файлы: отчёт CSV и список для ручного импорта.",
    "file_mode.title": "Только файловый режим",
    "settings.title": "Настройки",
    "settings.language": "Язык интерфейса",
    "settings.language_ru": "Русский",
    "settings.language_en": "English",
    "settings.theme": "Тема оформления",
    "settings.theme_light": "Светлая",
    "settings.theme_dark": "Тёмная",
    "settings.theme_system": "Системная",
    "settings.update_check": "Проверка обновлений при запуске",
    "settings.update_check_note": "Один запрос к GitHub при старте. Без ваших данных.",
    "settings.signins": "Вход в сервисы",
    "settings.signout": "Выйти",
    "settings.done": "Готово",
    "settings.first_run_title": "Если Windows/macOS показывает предупреждение",
    "settings.first_run_note": "Tunecrossing версии 1 пока не подписан цифровой подписью — это нормально для бесплатного выпуска. Предупреждение не означает, что файл опасен; сверить загрузку можно по контрольной сумме (SHA-256) на странице релиза.",
    "settings.first_run_windows": "Windows (SmartScreen)",
    "settings.first_run_windows_1": "В синем окне Windows нажмите «Подробнее».",
    "settings.first_run_windows_2": "Появится кнопка «Выполнить в любом случае» — нажмите её.",
    "settings.first_run_windows_3": "Приложение запустится. В следующий раз предупреждение обычно не появляется.",
    "settings.first_run_macos": "macOS (Gatekeeper)",
    "settings.first_run_macos_1": "Найдите Tunecrossing в папке «Программы» (Applications).",
    "settings.first_run_macos_2": "Нажмите правой кнопкой (или с клавишей Control) по приложению и выберите «Открыть».",
    "settings.first_run_macos_3": "В появившемся окне нажмите «Открыть» ещё раз. Либо откройте «Системные настройки → Конфиденциальность и безопасность» и нажмите «Открыть всё равно» (Open Anyway).",
    "settings.danger_zone": "Опасная зона",
    "settings.delete_all": "Выйти и удалить все данные",
    "settings.delete_all_note": "Удаляет профили браузеров, входы, журнал и кэш с этого компьютера. Скачанные вами файлы не трогает.",
    "settings.delete_confirm_title": "Удалить все данные Tunecrossing с этого компьютера?",
    "settings.delete_confirm_body": "Будут удалены: выходы из Spotify, Яндекс Музыки и Apple Music; профили браузеров, где вы входили; журнал переносов, кэш и настройки. Скачанные ранее файлы (отчёты и списки) не удаляются. Это действие нельзя отменить.",
    "settings.delete_confirm": "Удалить все данные",
    "resume.banner": "У вас есть незавершённый перенос от {date}: {done} из {total}…",
    "resume.continue": "Продолжить перенос",
    "resume.restart": "Начать заново",
    "error.title_what": "Что случилось",
    "error.title_do": "Что можно сделать",
    "error.copy_diagnostics": "Скопировать диагностику",
    "error.details": "Подробнее",
    "error.understood": "Понятно",
    "error.retry": "Попробовать ещё раз",
    "error.geo_blocked": "Яндекс Музыка недоступна в вашем регионе. Попробуйте открыть сервис так, как вы обычно слушаете музыку из вашего региона.",
    "error.subscription": "Нужна подписка Apple Music. Без неё Apple не даёт записывать плейлисты.",
    "error.rate_limited": "Сервис просит подождать. Мы замедлились и продолжим сами.",
    "error.no_browser": "Нужен установленный браузер Edge или Chrome — мы открываем настоящий сайт там. Установите один из них и попробуйте ещё раз.",
    "error.private_link": "Похоже, этот плейлист закрыт или ссылка устарела. Проверьте, что ссылка публичная, и попробуйте ещё раз.",
    "error.file_unreadable": "Не получилось прочитать файл. Подходят файлы: текст (.txt), таблица (.csv), JSON (.json), список (.m3u/.m3u8), библиотека iTunes (.xml). Проверьте тип файла и попробуйте ещё раз.",
    "session_expired.title": "Снова нужен вход",
    "session_expired.body": "Ваш вход в {service} закончился. Это нормально: сервисы ограничивают срок входа. Перенос стоит на паузе, прогресс сохранён — продолжим с того же места.",
    "session_expired.login_again": "Войти снова",
    "first_run.windows_title": "Windows может предупредить при первом запуске",
    "first_run.windows_body": "Это потому, что приложение пока без подписи. Нажмите «Подробнее» в синем окне Windows, затем «Выполнить в любом случае». Сверить файл можно по контрольной сумме на странице загрузки.",
    "first_run.macos_title": "macOS может не дать открыть приложение в первый раз",
    "first_run.macos_body": "Найдите Tunecrossing в папке приложений, нажмите правой кнопкой → «Открыть» и подтвердите «Открыть». Дальше приложение будет запускаться как обычно.",
    "first_run.got_it": "Понятно",
    "first_run.copy_instructions": "Скопировать инструкцию",
    "review.pick_for": "Выбрать другую версию для «{title}»",
    "status.signing_in": "Входим… Завершите вход в окне браузера.",
    "status.reading": "Читаем…",
    "status.working": "Работаем…",
    "update.available": "Доступна версия {version}",
    "update.download": "Скачать",
  },
  en: {
    "app.name": "Tunecrossing",
    "app.tagline": "Move your music to the other shore",
    "app.settings": "Settings",
    "app.demo_banner": "Demo mode: fictional songs and playlists. Your real music is untouched.",
    "app.demo_exit": "Exit demo mode",
    "wizard.step.source": "From",
    "wizard.step.list": "List",
    "wizard.step.destination": "To",
    "wizard.step.contents": "What to move",
    "wizard.step.review": "Review",
    "common.back": "Back",
    "common.continue": "Continue",
    "common.cancel": "Cancel",
    "common.later": "Later",
    "common.details": "Details",
    "wizard.source.title": "Where is your music coming from?",
    "wizard.source.subtitle": "Choose a service or provide your own list.",
    "service.yandex": "Yandex Music",
    "service.apple": "Apple Music",
    "service.card_library": "Your playlists",
    "service.card_likes": "Liked songs",
    "service.status_logged_in": "✓ Already signed in",
    "service.status_logged_in_as": "✓ Signed in as {name}",
    "service.status_signed_out": "Not signed in",
    "service.own_list_title": "Your own list",
    "service.own_list_desc": "Text or file — no sign-in anywhere",
    "wizard.list.title": "Provide your list",
    "wizard.list.tab_likes": "Liked songs",
    "wizard.list.tab_library": "Playlists",
    "wizard.list.tab_link": "Link",
    "wizard.list.tab_text": "Text",
    "wizard.list.tab_file": "File",
    "wizard.list.read_likes": "Read liked songs",
    "wizard.list.read_library": "Read playlists",
    "wizard.list.link_placeholder": "Paste a link to a public playlist",
    "wizard.list.check_link": "Check link",
    "wizard.list.link_found": "✓ Found: playlist “{name}”, {count} tracks",
    "wizard.list.link_limited_embed": "This is the first 100 tracks only — exact matching data is unavailable",
    "wizard.list.text_placeholder": "Artist — Title",
    "wizard.list.text_separators": "Separators supported: — – - : |",
    "wizard.list.text_recognized": "Recognized tracks: {count}",
    "wizard.list.file_choose": "Choose a file…",
    "wizard.list.file_formats": "Supported files: text (.txt), spreadsheet (.csv), JSON (.json), playlist (.m3u/.m3u8), iTunes library (.xml)",
    "wizard.list.file_read": "✓ Read: “{file}” — {format}, {count} tracks",
    "wizard.destination.title": "Where to?",
    "wizard.destination.same_as_source": "You took music from there — choose the other shore",
    "wizard.destination.signin_button": "Sign in to {service} in the browser",
    "wizard.destination.subscription_warning": "Moving to Apple Music requires an active Apple Music subscription (or a trial). Without it, Apple won’t let you create a playlist. Reading and searching still work.",
    "wizard.destination.spotify_free_note": "Playlist writing may not work on a free Spotify account — we can’t know in advance. We’ll try and tell you honestly if it fails.",
    "wizard.destination.apple_file_notice": "You can’t transfer into Apple Music by file: Apple keeps only songs already in your library on import. We’ll prepare list files you can open in any player.",
    "consent.spotify.title": "Continue with an unofficial method?",
    "consent.spotify.body": "Tunecrossing will open the real Spotify website in your browser. You’ll sign in only there. The app can read and write playlists on your behalf while you’re signed in. We never see your password and never send it anywhere. This is an unofficial method: Spotify may change its rules or limit access at any time.",
    "consent.yandex.body": "Tunecrossing will open the real Yandex Music website in your browser. You’ll sign in only there. The app will store permission on your computer and can read and write playlists on your behalf while you’re signed in. We never see your password and never send it anywhere. This is an unofficial method: Yandex may change its rules or limit access at any time.",
    "consent.apple.body": "Tunecrossing will open the real Apple Music website in your browser. You’ll sign in there with your Apple ID. The app can read and write playlists on your behalf while you’re signed in. We never see your password and never send it anywhere. This is an unofficial method: Apple may change its rules or limit access at any time.",
    "consent.details_note": "Sign-in happens only in a real browser on the real service site. The browser profile stays on your computer; “Sign out and delete all data” in Settings erases it.",
    "consent.file_mode_only": "File mode only",
    "consent.continue": "Continue",
    "wizard.contents.title": "What are we moving?",
    "wizard.contents.your_list": "Your list — {count} tracks",
    "wizard.contents.likes_spotify": "Liked songs — add to library",
    "wizard.contents.likes_yandex": "Liked songs",
    "wizard.contents.likes_apple": "Add to favorites",
    "wizard.contents.likes_apple_note": "Add-only: Apple doesn’t allow removing favorites through our method",
    "wizard.contents.dest_new": "Create a new playlist",
    "wizard.contents.playlist_name": "Name of the new playlist",
    "wizard.contents.name_hint": "Hint: {name} is the original playlist’s name",
    "wizard.contents.summary": "Selected: {playlists} playlists and liked songs • {tracks} tracks total",
    "wizard.review.title": "Review and move",
    "wizard.review.summary": "{playlists} playlists and {tracks} tracks will be created; about {percent}% not found",
    "wizard.review.manual_needed": "Needs your check: {count} tracks",
    "wizard.review.dry_run": "Check first — change nothing yet",
    "wizard.review.dry_run_first": "Always on for the first run",
    "wizard.review.dry_run_confirm": "We’ll create playlists and add tracks to your {service}. You can only undo this manually inside the service.",
    "wizard.review.no_preview": "Wait for the review results on this screen first.",
    "wizard.review.preview_cancel": "Cancel check",
    "wizard.review.preview_cancelled": "Check cancelled. Go back and try again.",
    "wizard.review.dry_run_keep": "Stay in check mode",
    "wizard.review.start_check": "Start check",
    "wizard.review.start_move": "Start move",
    "wizard.review.progress_done": "{done} of {total} done",
    "wizard.review.progress_eta": "About {eta} left",
    "wizard.review.progress_now": "Now: {track}",
    "wizard.review.pause": "Pause",
    "wizard.review.resume": "Resume",
    "wizard.review.stop": "Stop",
    "wizard.review.results_title": "Results",
    "wizard.review.col_status": "Status",
    "wizard.review.col_yours": "Your track",
    "wizard.review.col_found": "Found in {service}",
    "wizard.review.col_action": "Action",
    "wizard.review.status_added": "Added",
    "wizard.review.status_checked": "Checked",
    "wizard.review.status_review": "Needs check",
    "wizard.review.status_not_found": "Not found",
    "wizard.review.status_skipped": "Skipped",
    "wizard.review.status_failed": "Error",
    "wizard.review.pick_other": "Pick another",
    "wizard.review.pick_use": "Use selected",
    "wizard.review.pick_none": "Leave this song out",
    "wizard.review.export_csv": "Export report CSV",
    "wizard.review.new_transfer": "New transfer",
    "wizard.review.done_check": "Check complete. Nothing was changed. You can turn the check off and really move your music.",
    "wizard.review.done_move": "Move complete: {added} tracks added, {skipped} skipped",
    "file_mode.result": "We changed nothing in {service}. Prepared files: a CSV report and a list for manual import.",
    "file_mode.title": "File mode only",
    "settings.title": "Settings",
    "settings.language": "Interface language",
    "settings.language_ru": "Русский",
    "settings.language_en": "English",
    "settings.theme": "Theme",
    "settings.theme_light": "Light",
    "settings.theme_dark": "Dark",
    "settings.theme_system": "System",
    "settings.update_check": "Check for updates on startup",
    "settings.update_check_note": "One request to GitHub on startup. No personal data.",
    "settings.signins": "Service sign-ins",
    "settings.signout": "Sign out",
    "settings.done": "Done",
    "settings.first_run_title": "If Windows/macOS shows a warning",
    "settings.first_run_note": "Tunecrossing v1 is not code-signed yet — that is normal for a free release. The warning does not mean the file is dangerous; you can verify your download with the SHA-256 checksum on the release page.",
    "settings.first_run_windows": "Windows (SmartScreen)",
    "settings.first_run_windows_1": "In the blue Windows prompt, click “More info”.",
    "settings.first_run_windows_2": "A “Run anyway” button will appear — click it.",
    "settings.first_run_windows_3": "The app will launch. Usually the warning does not appear again.",
    "settings.first_run_macos": "macOS (Gatekeeper)",
    "settings.first_run_macos_1": "Find Tunecrossing in your Applications folder.",
    "settings.first_run_macos_2": "Right-click (or Control-click) the app and choose “Open”.",
    "settings.first_run_macos_3": "Click “Open” again in the dialog. Alternatively open “System Settings → Privacy & Security” and click “Open Anyway”.",
    "settings.danger_zone": "Danger zone",
    "settings.delete_all": "Sign out and delete all data",
    "settings.delete_all_note": "Deletes browser profiles, sign-ins, the journal and cache on this computer. Files you downloaded are not touched.",
    "settings.delete_confirm_title": "Delete all Tunecrossing data from this computer?",
    "settings.delete_confirm_body": "This will delete: your Spotify, Yandex Music and Apple Music sign-ins; the browser profiles you signed in with; the move journal, cache and settings. Files you downloaded earlier (reports and lists) are kept. This cannot be undone.",
    "settings.delete_confirm": "Delete all data",
    "resume.banner": "You have an unfinished move from {date}: {done} of {total}…",
    "resume.continue": "Resume move",
    "resume.restart": "Start over",
    "error.title_what": "What happened",
    "error.title_do": "What you can do",
    "error.copy_diagnostics": "Copy diagnostics",
    "error.details": "Details",
    "error.understood": "Got it",
    "error.retry": "Try again",
    "error.geo_blocked": "Yandex Music is unavailable in your region. Try opening the service the way you usually listen from your region.",
    "error.subscription": "An Apple Music subscription is required. Without it, Apple won’t let you write playlists.",
    "error.rate_limited": "The service asks us to wait. We slowed down and will continue on our own.",
    "error.no_browser": "An installed Edge or Chrome browser is needed — we open the real website there. Install one and try again.",
    "error.private_link": "This playlist looks private or the link is outdated. Check that the link is public and try again.",
    "error.file_unreadable": "Couldn’t read that file. Supported: text (.txt), spreadsheet (.csv), JSON (.json), playlist (.m3u/.m3u8), iTunes library (.xml). Check the file type and try again.",
    "session_expired.title": "Sign-in needed again",
    "session_expired.body": "Your sign-in to {service} has expired. That’s normal: services limit sign-in lifetime. The move is paused and progress is saved — we’ll continue right where we stopped.",
    "session_expired.login_again": "Sign in again",
    "first_run.windows_title": "Windows may warn you on first launch",
    "first_run.windows_body": "That’s because the app isn’t signed yet. Click “More info” in the blue Windows prompt, then “Run anyway”. You can verify the file with the checksum on the download page.",
    "first_run.macos_title": "macOS may block the app on first launch",
    "first_run.macos_body": "Find Tunecrossing in your Applications folder, right-click → “Open”, and confirm “Open”. After that the app launches as usual.",
    "first_run.got_it": "Got it",
    "first_run.copy_instructions": "Copy instructions",
    "review.pick_for": "Pick another version for “{title}”",
    "status.signing_in": "Signing in… Finish sign-in in the browser window.",
    "status.reading": "Reading…",
    "status.working": "Working…",
    "update.available": "Version {version} is available",
    "update.download": "Download",
  },
};

/* ---------------- MockApi (browser-only fallback, fictional data) ---------------- */
class MockApi {
  constructor() {
    this._settings = {
      language: "ru", theme: "light", check_updates: true,
      update_repo: "devilnevecry/tunecrossing",
      consents: { yandex: false, spotify: false, apple: false },
      dry_run_first_run_done: false,
    };
    try {
      const raw = localStorage.getItem("tunecrossing-mock-settings");
      if (raw) this._settings = Object.assign(this._settings, JSON.parse(raw));
    } catch (e) { /* ignore */ }
    this._auth = { demo: { state: "signed_in", account_name: "Демо-пользователь" } };
    this._jobSeq = 0;
    this._runtime = {};
    this._preview = null;
  }
  _save() { try { localStorage.setItem("tunecrossing-mock-settings", JSON.stringify(this._settings)); } catch (e) {} }
  _caps(sub) {
    return { read_library: true, read_public_link: true, search: true, write_playlists: true,
      write_likes: true, write_needs_subscription: sub, file_import_hint: false };
  }
  _tracks() {
    return [
      { title: "Туманы над водой", artists: ["Лунный Хор"], album: "Северные берега", duration_ms: 204000, isrc: null, source_service: "demo", source_id: "mock-1", extra: {} },
      { title: "Каменный мост", artists: ["Эхо Вершин"], album: "Горные тропы", duration_ms: 187000, isrc: null, source_service: "demo", source_id: "mock-2", extra: {} },
      { title: "Песнь о дороге", artists: ["Ветры Степей"], album: "Долгий путь", duration_ms: 180000, isrc: null, source_service: "demo", source_id: "mock-3", extra: {} },
      { title: "Несуществующая мелодия", artists: ["Призрачный Оркестр"], album: "Тишина", duration_ms: 150000, isrc: null, source_service: "demo", source_id: "mock-4", extra: {} },
    ];
  }
  async get_bootstrap() {
    const mk = (id, sub) => ({
      id, name_ru: { yandex: "Яндекс Музыка", spotify: "Spotify", apple: "Apple Music", demo: "Демо-режим" }[id],
      name_en: { yandex: "Yandex Music", spotify: "Spotify", apple: "Apple Music", demo: "Demo" }[id],
      capabilities: this._caps(sub), needs_consent: id !== "demo",
      needs_subscription_for_write: sub, signed_in: !!(this._auth[id] && this._auth[id].state === "signed_in"),
      account_name: this._auth[id] ? this._auth[id].account_name : null,
    });
    return { ok: true, services: [mk("yandex", false), mk("spotify", false), mk("apple", true), mk("demo", false)],
      settings: this._settings, version: "0.1.0 (mock)", demo_available: true };
  }
  async set_consent(service, on) { this._settings.consents[service] = !!on; this._save(); return { ok: true, service, consent: !!on }; }
  async get_settings() { return { ok: true, settings: this._settings }; }
  async update_settings(patch) { Object.assign(this._settings, patch || {}); this._save(); return { ok: true, settings: this._settings }; }
  async auth_start(service) {
    if (service !== "demo" && !this._settings.consents[service]) {
      return { ok: false, consent_required: true, error: { code: "consent_required", message_ru: "Нужно согласие.", message_en: "Consent required.", hint_ru: "Нажмите «Продолжить»." } };
    }
    this._auth[service] = { state: "working", account_name: null };
    setTimeout(() => { this._auth[service] = { state: "signed_in", account_name: service === "demo" ? "Демо-пользователь" : "Мок-пользователь" }; }, 350);
    return { ok: true, started: true, state: "working" };
  }
  async auth_status(service) {
    const s = this._auth[service] || { state: "idle", account_name: null };
    return { ok: true, service, state: s.state, account_name: s.account_name || null, message_ru: "" };
  }
  async auth_cancel(service) { this._auth[service] = { state: "idle", account_name: null }; return { ok: true, cancelled: true, state: "idle" }; }
  async logout(service) { if (service !== "demo") delete this._auth[service]; else this._auth[service] = { state: "signed_in", account_name: "Демо-пользователь" }; return { ok: true, service, state: "idle" }; }
  async source_list(service) {
    return { ok: true, service, liked_available: true, signed_in: true, account_name: "Демо-пользователь",
      playlists: [
        { id: "demo-pl-evening", name: "Вечер у реки", track_count: 4, kind: "playlist" },
        { id: "demo-pl-road", name: "Дорога и туман", track_count: 3, kind: "playlist" },
        { id: "demo-liked", name: "Любимые треки", track_count: 2, kind: "likes" },
      ] };
  }
  async source_read_liked(service) { const t = this._tracks().slice(0, 2); return { ok: true, service, count: t.length, tracks: t }; }
  async source_read_playlist(service, refId) { const t = this._tracks(); return { ok: true, service, playlist: { id: refId, name: "Вечер у реки", track_count: t.length, kind: "playlist" }, count: t.length, tracks: t }; }
  async source_read_public_link(service, url) { const t = this._tracks(); return { ok: true, service, playlist: { id: "demo-pl-evening", name: "Вечер у реки", track_count: t.length, kind: "playlist" }, count: t.length, limited_embed: false, tracks: t }; }
  async source_parse_text(text) {
    const lines = String(text || "").split(/\r?\n/).map((s) => s.trim()).filter((s) => s && !s.startsWith("#"));
    const tracks = lines.map((line, i) => {
      const m = line.split(/\s+[—–-]\s+|\s*\|\s*/);
      return { title: (m[1] || m[0] || "").trim(), artists: m.length > 1 && m[0] ? [m[0].trim()] : [],
        album: null, duration_ms: null, isrc: null, source_service: "file", source_id: "mock-text-" + i, extra: {} };
    });
    return { ok: true, count: tracks.length, tracks };
  }
  async source_parse_file(name, contentText) {
    const lines = String(contentText || "").split(/\r?\n/).filter((s) => s.trim());
    const fmt = (name || "").split(".").pop().toLowerCase();
    return { ok: true, format: fmt || "txt", count: lines.length,
      tracks: lines.map((line, i) => ({ title: line.trim(), artists: [], album: null, duration_ms: null, isrc: null, source_service: "file", source_id: "mock-file-" + i, extra: {} })) };
  }
  async preview_and_match(jobSpec) {
    const tracks = this._tracks();
    const cand = { track: tracks[0], title: tracks[0].title, artist: tracks[0].artists.join(", "), artists: tracks[0].artists, album: tracks[0].album, duration_ms: tracks[0].duration_ms, score: 92 };
    const cand2 = { track: Object.assign({}, tracks[2], { source_id: "mock-cand-long", duration_ms: 300000 }), title: tracks[2].title, artist: tracks[2].artists.join(", "), artists: tracks[2].artists, album: "Долгий путь", duration_ms: 300000, score: 71 };
    const items = tracks.map((t, i) => ({
      idx: i, group: "Вечер у реки", title: t.title, artists: t.artists,
      status: i === 2 ? "review" : (i === 3 ? "not_found" : "matched"),
      score: i < 2 ? 95 : (i === 2 ? 71 : 12),
      chosen: i < 2 ? { track: t, title: t.title, artist: t.artists.join(", "), artists: t.artists } : null,
      candidates: i < 2 ? [] : [cand, cand2],
    }));
    this._preview = items;
    const jobId = ++this._jobSeq;
    return { ok: true, job_id: jobId, file_mode: (jobSpec && jobSpec.destination_service) === "file_mode",
      totals: { playlists: 1, tracks: items.length,
        auto: items.filter((x) => x.status === "matched").length,
        review: items.filter((x) => x.status === "review").length,
        not_found: items.filter((x) => x.status === "not_found").length },
      groups: [{ name: "Вечер у реки", kind: "playlist", track_count: items.length }], items };
  }
  async preview_start(jobSpec) {
    this._previewResult = await this.preview_and_match(jobSpec);
    this._previewState = "done";
    return { ok: true, preview_id: 1, started: true };
  }
  async preview_status(previewId) {
    const r = this._previewResult || {};
    return { ok: true, preview_id: previewId, state: this._previewState || "done",
      done: (r.items || []).length, total: (r.items || []).length, current_title: "",
      job_id: r.job_id || null, error: null, result: this._previewState === "done" ? r : null };
  }
  async preview_cancel() { this._previewState = "cancelled"; return { ok: true, cancelled: true }; }
  async transfer_start(jobId, dryRun, manualChoices) {
    const total = (this._preview || []).length || 4;
    clearInterval(this._runtime[jobId] && this._runtime[jobId]._timer);
    const rt = { state: "running", done: 0, total, current_title: "", paused: false, dry_run: !!dryRun, manual: manualChoices || {} };
    this._runtime[jobId] = rt;
    rt._timer = setInterval(() => {
      if (rt.paused) { rt.state = "paused"; return; }
      rt.state = "running";
      rt.done += 1;
      rt.current_title = this._preview && this._preview[rt.done - 1] ? this._preview[rt.done - 1].title : "";
      if (rt.done >= rt.total) { clearInterval(rt._timer); rt.state = "done"; rt.current_title = ""; }
    }, 250);
    return { ok: true, job_id: jobId, started: true, state: "running" };
  }
  async transfer_status(jobId) {
    const rt = this._runtime[jobId];
    if (!rt) return { ok: true, job_id: jobId, state: "idle", done: 0, total: 0, current_title: "", eta_seconds: null, counts: {}, report: null, error: null, paused: false };
    const items = this._preview || [];
    const manualCount = Object.keys(rt.manual || {}).length;
    return { ok: true, job_id: jobId, state: rt.paused ? "paused" : rt.state, done: rt.done, total: rt.total,
      current_title: rt.current_title, eta_seconds: rt.done > 0 && rt.done < rt.total ? Math.max(1, rt.total - rt.done) : null,
      counts: {}, paused: !!rt.paused,
      report: rt.state === "done" ? { written: rt.dry_run ? 0 : items.filter((x) => x.status === "matched").length + manualCount,
        would_write: rt.dry_run ? items.filter((x) => x.status === "matched").length + manualCount : 0,
        review: items.filter((x) => x.status === "review").length - manualCount,
        not_found: items.filter((x) => x.status === "not_found").length, failed: 0, skipped: 0, dry_run: rt.dry_run } : null,
      error: null };
  }
  async transfer_pause(jobId) { if (this._runtime[jobId]) this._runtime[jobId].paused = true; return { ok: true, job_id: jobId, state: "paused", paused: true }; }
  async transfer_resume(jobId) { if (this._runtime[jobId]) this._runtime[jobId].paused = false; return { ok: true, job_id: jobId, state: "running", paused: false }; }
  async transfer_report_csv(jobId) {
    const rows = (this._preview || []).map((i) => [i.title, (i.artists || []).join("; "), "", i.status, i.chosen ? i.chosen.title : "", "", i.score || ""].join(","));
    return "title,artists,album,status,matched_title,matched_artist,score\n" + rows.join("\n") + "\n";
  }
  async check_updates() { return { ok: true, disabled: false, available: false, latest_version: null, url: null, current_version: "0.1.0 (mock)" }; }
  async copy_diagnostics(text) {
    return String(text || "Tunecrossing mock diagnostics")
      .replace(/Bearer\s+\S+/gi, "Bearer ***")
      .replace(/(access_token|media-user-token|sp_dc)=[^\s"']+/gi, "$1=***");
  }
  async wipe_all_data() {
    try { localStorage.removeItem("tunecrossing-mock-settings"); } catch (e) {}
    this._settings.consents = { yandex: false, spotify: false, apple: false };
    return { ok: true, wiped: true, removed: [] };
  }
}

/* ---------------- App state & helpers ---------------- */
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const state = {
  step: 1,
  lang: "ru",
  settings: { language: "ru", theme: "light", check_updates: true, consents: {}, update_repo: "devilnevecry/tunecrossing", dry_run_first_run_done: false },
  services: [],
  sourceService: null, // yandex|spotify|apple|demo|own
  listTab: "login",
  listMode: "library", // library|link|text|file
  libraryRefs: [],
  libraryRead: false,
  linkChecked: null,
  textTracks: [],
  fileInfo: null, // {name, content_text, count, tracks, format}
  sourceAuth: { state: "idle", account_name: null },
  destService: null, // yandex|spotify|apple|demo|file_mode
  destAuth: { state: "idle", account_name: null },
  groups: [], // {name, kind, ref_id, track_count}
  selectedGroups: new Set(),
  jobId: null,
  previewItems: [],
  previewTotals: null,
  manualChoices: {},
  transferTimer: null,
  consentPending: null, // {context: "source"|"dest", service}
  lastErrorText: "",
  isMock: false,
};

let api = null;

function t(key, params) {
  const dict = I18N[state.lang] || I18N.ru;
  let text = dict[key] || I18N.ru[key] || key;
  if (params) {
    for (const [k, v] of Object.entries(params)) text = text.split("{" + k + "}").join(String(v));
  }
  return text;
}
function serviceMeta(id) { return state.services.find((s) => s.id === id) || null; }
function serviceName(id) {
  if (id === "own") return t("service.own_list_title");
  if (id === "file_mode") return t("file_mode.title");
  const m = serviceMeta(id);
  if (m) return state.lang === "en" ? m.name_en : m.name_ru;
  return t("service." + id) || id;
}
function needsConsent(id) { const m = serviceMeta(id); return m ? !!m.needs_consent : ["yandex", "spotify", "apple"].includes(id); }
function isDemo() { return state.sourceService === "demo" || state.destService === "demo" || state.isMock; }
function hasConsent(id) { return !!(state.settings.consents && state.settings.consents[id]); }
function signedFor(id) {
  if (!id) return { state: "idle", account_name: null };
  if (id === state.sourceService) return state.sourceAuth;
  if (id === state.destService) return state.destAuth;
  const m = serviceMeta(id);
  return { state: m && m.signed_in ? "signed_in" : "idle", account_name: m ? m.account_name : null };
}
function isSigned(id) {
  if (id === "demo") return true;
  const s = signedFor(id);
  if (s.state === "signed_in") return true;
  const m = serviceMeta(id);
  return !!(m && m.signed_in);
}
function applyLang() {
  document.documentElement.lang = state.lang;
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.getAttribute("data-i18n")); });
  $$("[data-i18n-placeholder]").forEach((el) => { el.placeholder = t(el.getAttribute("data-i18n-placeholder")); });
  $$("[data-i18n-aria]").forEach((el) => { el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria"))); });
  $("#lang-ru").setAttribute("aria-pressed", state.lang === "ru" ? "true" : "false");
  $("#lang-en").setAttribute("aria-pressed", state.lang === "en" ? "true" : "false");
}
function applyTheme() {
  document.documentElement.dataset.theme = state.settings.theme || "light";
}
function setStatus(text) {
  $("#global-status").textContent = text || "";
  $("#sr-status").textContent = text || "";
}
async function callApi(method, ...args) {
  const fn = api && api[method];
  if (typeof fn !== "function") throw new Error("API method missing: " + method);
  const result = await fn.apply(api, args);
  if (result && typeof result === "object" && result.ok === false) {
    if (result.consent_required) return result;
    if (result.error) showError(result.error);
    return result;
  }
  return result;
}
function showError(error) {
  if (!error) return;
  state.lastErrorText = [error.code || "", error.message_ru || error.message_en || "", error.detail || ""].join(" ");
  $("#error-message").textContent = error.message_ru || error.message_en || "";
  $("#error-hint").textContent = error.hint_ru || "";
  $("#error-detail").textContent = [error.code || "", error.detail || ""].filter(Boolean).join(" · ");
  $("#error-card").hidden = false;
  const ok = $("#btn-error-ok");
  if (ok) ok.focus();
}
function hideError() { $("#error-card").hidden = true; }
function noteIcon() {
  return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18V5l10-2v13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="6.5" cy="18" r="2.5" fill="currentColor"/><circle cx="16.5" cy="16" r="2.5" fill="currentColor"/></svg>';
}
function fmtEta(seconds) {
  if (seconds == null || !isFinite(seconds)) return "—";
  const m = Math.round(seconds / 60);
  if (m < 1) return Math.max(1, Math.round(seconds)) + (state.lang === "ru" ? " сек" : " sec");
  return m + (state.lang === "ru" ? " мин" : " min");
}
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

/* ---------------- Step navigation ---------------- */
function goToStep(n) {
  state.step = n;
  for (let i = 1; i <= 5; i++) $("#step-" + i).hidden = i !== n;
  $$("#steps-indicator button").forEach((btn) => {
    const s = Number(btn.dataset.goto);
    if (s === n) btn.setAttribute("aria-current", "step"); else btn.removeAttribute("aria-current");
    const num = btn.querySelector(".step-num");
    if (num) num.textContent = s < n ? "✓" : String(s);
  });
  if (n !== 5) clearInterval(state.previewTimer);
  $("#btn-back").hidden = n === 1;
  $("#btn-continue").hidden = n === 5;
  updateContinue();
  if (n === 4) renderGroups();
  if (n === 5) loadPreview();
}
function updateContinue() {
  $("#btn-continue").disabled = !canContinue(state.step);
}
function canContinue(step) {
  if (step === 1) return !!state.sourceService;
  if (step === 2) {
    if (state.listMode === "library") return state.libraryRead;
    if (state.listMode === "link") return !!state.linkChecked;
    if (state.listMode === "text") return countTextTracks() > 0;
    if (state.listMode === "file") return !!(state.fileInfo && state.fileInfo.count > 0);
    return false;
  }
  if (step === 3) {
    const d = state.destService;
    if (!d) return false;
    if (d === "file_mode" || d === "demo") return true;
    const needConsent = needsConsent(d) && !hasConsent(d);
    return isSigned(d) && !needConsent;
  }
  if (step === 4) return state.selectedGroups.size > 0;
  return false;
}
function countTextTracks() {
  const text = $("#text-input") ? $("#text-input").value : "";
  return text.split(/\r?\n/).map((s) => s.trim()).filter((s) => s && !s.startsWith("#")).length;
}

/* ---------------- Cards (steps 1 & 3) ---------------- */
function renderSourceCards() {
  const wrap = $("#source-cards");
  wrap.innerHTML = "";
  const add = (id, title, desc, statusText) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "card";
    btn.setAttribute("role", "radio");
    btn.setAttribute("aria-checked", state.sourceService === id ? "true" : "false");
    btn.dataset.service = id;
    btn.innerHTML = '<span class="card-title">' + noteIcon() + "<span></span></span>" +
      '<span class="sub"></span>' + (statusText ? '<span class="card-status"></span>' : "");
    btn.querySelector(".card-title span:last-child").textContent = title;
    btn.querySelector(".sub").textContent = desc;
    if (statusText) btn.querySelector(".card-status").textContent = statusText;
    btn.addEventListener("click", () => selectSource(id));
    wrap.appendChild(btn);
  };
  // Только Яндекс как источник
  const svc = state.services.find(s => s.id === "yandex");
  if (svc) {
    add(svc.id, serviceName(svc.id), t("service.card_library"),
      svc.signed_in ? (svc.account_name ? t("service.status_logged_in_as", { name: svc.account_name }) : t("service.status_logged_in")) : null);
  }
}
function renderDestCards() {
  const wrap = $("#dest-cards");
  wrap.innerHTML = "";
  const mk = (id, title, sub, disabled) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "card";
    btn.setAttribute("role", "radio");
    btn.setAttribute("aria-checked", state.destService === id ? "true" : "false");
    btn.dataset.service = id;
    btn.disabled = !!disabled;
    btn.innerHTML = '<span class="card-title">' + noteIcon() + "<span></span></span>" +
      '<span class="sub"></span><span class="card-status"></span>';
    btn.querySelector(".card-title span:last-child").textContent = title;
    btn.querySelector(".sub").textContent = sub || "";
    if (id === state.sourceService) btn.querySelector(".card-status").textContent = t("wizard.destination.same_as_source");
    else if (id !== "file_mode") {
      btn.querySelector(".card-status").textContent = isSigned(id)
        ? (signedFor(id).account_name ? t("service.status_logged_in_as", { name: signedFor(id).account_name }) : t("service.status_logged_in"))
        : t("service.status_signed_out");
    }
    btn.addEventListener("click", () => selectDest(id));
    wrap.appendChild(btn);
  };
  // Только Apple как назначение
  const appleSvc = state.services.find(s => s.id === "apple");
  if (appleSvc) {
    const sub = t("wizard.destination.subscription_warning").split(".")[0] + ".";
    mk(appleSvc.id, serviceName(appleSvc.id), sub, appleSvc.id === state.sourceService);
  }
  mk("file_mode", t("file_mode.title"), t("file_mode.result", { service: serviceName(state.sourceService || "own") }), false);
  $("#dest-same-note").hidden = !(state.sourceService && state.destService === state.sourceService);
  const appleSel = state.destService === "apple";
  $("#apple-sub-warning").hidden = !appleSel;
  $("#apple-file-notice").hidden = !(appleSel || (state.destService === "file_mode" && state.sourceService === "apple"));
  updateDestPanel();
}
function selectSource(id) {
  state.sourceService = "yandex";
  state.destService = "apple";
  state.libraryRefs = [];
  state.libraryRead = false;
  state.linkChecked = null;
  state.sourceAuth = { state: "idle", account_name: null };
  state.listTab = "likes";
  state.listMode = "likes";
  renderSourceCards();
  renderDestCards();
  updateDemoBanner();
  updateLoginPanel();
  updateContinue();
}
function selectDest(id) {
  state.destService = id;
  if (id && id !== "file_mode" && id !== "demo") {
    const m = serviceMeta(id);
    if (m && m.signed_in) state.destAuth = { state: "signed_in", account_name: m.account_name };
    else if (state.destAuth && signedFor(id).state) { /* keep */ }
  }
  renderDestCards();
  updateDemoBanner();
  updateContinue();
}
function updateDemoBanner() {
  $("#demo-banner").hidden = !(state.sourceService === "demo" || state.destService === "demo");
}
function updateDestPanel() {
  const d = state.destService;
  const block = $("#dest-consent-block");
  const loginBtn = $("#btn-login-dest");
  const statusEl = $("#dest-login-status");
  if (!d || d === "file_mode") {
    block.hidden = true;
    loginBtn.hidden = true;
    $("#btn-logout-dest").hidden = true;
    statusEl.textContent = d === "file_mode" ? t("file_mode.title") : "";
    $("#col-found").textContent = t("wizard.review.col_found", { service: serviceName(d || state.sourceService || "") });
    return;
  }
  const needConsent = needsConsent(d) && !hasConsent(d);
  block.hidden = !needConsent;
  if (needConsent) $("#dest-consent-body").textContent = t("consent." + d + ".body");
  loginBtn.hidden = d === "demo";
  $("#btn-logout-dest").hidden = d === "demo" || !isSigned(d);
  loginBtn.textContent = t("wizard.destination.signin_button", { service: serviceName(d) });
  if (d === "demo") statusEl.textContent = t("service.status_logged_in_as", { name: "Демо-пользователь" });
  else if (isSigned(d)) {
    const nm = signedFor(d).account_name;
    statusEl.textContent = nm ? t("service.status_logged_in_as", { name: nm }) : t("service.status_logged_in");
  } else statusEl.textContent = t("service.status_signed_out");
  $("#col-found").textContent = t("wizard.review.col_found", { service: serviceName(d) });
}

/* ---------------- Step 2 tabs & auth ---------------- */
function showTab(tab) {
  state.listTab = tab;
  const own = state.sourceService === "own";
  $("#tab-login").hidden = own;
  $("#tab-likes").hidden = own;
  $("#tab-library").hidden = own;
  $("#tab-link").hidden = own;
  $("#tab-text").hidden = own;
  $("#tab-file").hidden = own;
  $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === tab ? "true" : "false"));
  ["login", "likes", "library", "link", "text", "file"].forEach((name) => { $("#panel-" + name).hidden = name !== tab; });
  if (tab === "login") state.listMode = "library";
  if (tab === "likes") state.listMode = "likes";
  if (tab === "library") state.listMode = "library";
  if (tab === "link") state.listMode = "link";
  if (tab === "text") state.listMode = "text";
  if (tab === "file") state.listMode = "file";
  $("#step2-source-label").textContent = state.sourceService && state.sourceService !== "own"
    ? serviceName(state.sourceService) : t("service.own_list_title");
  updateLoginPanel();
  updateContinue();
}
function updateLoginPanel() {
  const svc = state.sourceService;
  const btn = $("#btn-login-source");
  const logoutBtn = $("#btn-logout-source");
  const statusEl = $("#login-status");
  const readBtn = $("#btn-read-library");
  if (!svc || svc === "own") { btn.hidden = true; logoutBtn.hidden = true; readBtn.hidden = true; readBtn.disabled = true; return; }
  readBtn.hidden = false;
  btn.hidden = svc === "demo";
  logoutBtn.hidden = svc === "demo" || !isSigned(svc);
  btn.textContent = t("wizard.list.login_button", { service: serviceName(svc) });
  if (state.listTab === "likes") {
    $("#login-hint").textContent = t("wizard.list.read_likes");
  } else {
    $("#login-hint").textContent = t("wizard.list.read_library");
  }
  const s = state.sourceAuth;
  if (svc === "demo") statusEl.textContent = t("service.status_logged_in_as", { name: "Демо-пользователь" });
  else if (s.state === "working") statusEl.textContent = t("status.signing_in");
  else if (isSigned(svc)) statusEl.textContent = s.account_name ? t("service.status_logged_in_as", { name: s.account_name }) : t("service.status_logged_in");
  else statusEl.textContent = t("service.status_signed_out");
  readBtn.disabled = !isSigned(svc);
}
async function pollAuth(service, slot) {
  for (let i = 0; i < 150; i++) {
    const res = await callApi("auth_status", service);
    if (!res || res.ok === false) break;
    if (res.state === "signed_in") {
      const val = { state: "signed_in", account_name: res.account_name };
      if (slot === "source") state.sourceAuth = val; else state.destAuth = val;
      break;
    }
    if (res.state === "error") break;
    await sleep(800);
  }
  renderSourceCards(); renderDestCards(); updateLoginPanel(); updateDestPanel(); updateContinue();
}
async function startAuth(service, slot) {
  if (needsConsent(service) && !hasConsent(service)) {
    openConsentModal(slot, service);
    return;
  }
  setStatus(t("status.signing_in"));
  const res = await callApi("auth_start", service);
  if (res && res.consent_required) { openConsentModal(slot, service); return; }
  if (res && res.ok === false) return;
  if (slot === "source") state.sourceAuth = { state: "working", account_name: null };
  else state.destAuth = { state: "working", account_name: null };
  updateLoginPanel(); updateDestPanel();
  await pollAuth(service, slot);
}
function openConsentModal(slot, service) {
  state.consentPending = { slot, service };
  $("#consent-modal-body").textContent = t("consent." + service + ".body");
  $("#consent-modal").hidden = false;
  $("#btn-consent-modal-ok").focus();
}
function closeConsentModal() { $("#consent-modal").hidden = true; state.consentPending = null; }
async function acceptConsentModal() {
  const pending = state.consentPending;
  if (!pending) return closeConsentModal();
  await callApi("set_consent", pending.service, true);
  state.settings.consents[pending.service] = true;
  closeConsentModal();
  renderDestCards(); updateLoginPanel(); updateDestPanel(); updateContinue();
  await startAuth(pending.service, pending.slot);
}

/* ---------------- Step 4 groups ---------------- */
function likesLabel() {
  const d = state.destService;
  if (d === "spotify") return t("wizard.contents.likes_spotify");
  if (d === "apple") return t("wizard.contents.likes_apple");
  return t("wizard.contents.likes_yandex");
}
function buildGroups() {
  const groups = [];
  if (state.listMode === "library") {
    for (const ref of state.libraryRefs) {
      groups.push({ name: ref.name, kind: ref.kind || "playlist", ref_id: ref.id, track_count: ref.track_count || 0 });
    }
  } else if (state.listMode === "link" && state.linkChecked) {
    groups.push({ name: state.linkChecked.name, kind: "playlist", ref_id: state.linkChecked.id, track_count: state.linkChecked.track_count || 0 });
  } else if (state.listMode === "text") {
    groups.push({ name: t("wizard.contents.your_list", { count: countTextTracks() }), kind: "playlist", ref_id: null, track_count: countTextTracks() });
  } else if (state.listMode === "file" && state.fileInfo) {
    groups.push({ name: t("wizard.contents.your_list", { count: state.fileInfo.count }), kind: "playlist", ref_id: null, track_count: state.fileInfo.count });
  }
  return groups;
}
function renderGroups() {
  state.groups = buildGroups();
  if (state.selectedGroups.size === 0) state.groups.forEach((g, i) => state.selectedGroups.add(i));
  // prune stale indices
  state.selectedGroups = new Set(Array.from(state.selectedGroups).filter((i) => i < state.groups.length));
  const wrap = $("#groups-list");
  wrap.innerHTML = "";
  state.groups.forEach((g, idx) => {
    const row = document.createElement("label");
    row.className = "group-row";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = state.selectedGroups.has(idx);
    cb.addEventListener("change", () => {
      if (cb.checked) state.selectedGroups.add(idx); else state.selectedGroups.delete(idx);
      updateContentsSummary(); updateContinue();
    });
    const label = document.createElement("span");
    label.textContent = g.kind === "likes" ? likesLabel() : g.name;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = g.track_count + "";
    row.append(cb, label, count);
    wrap.appendChild(row);
    if (g.kind === "likes" && state.destService === "apple") {
      const note = document.createElement("p");
      note.className = "hint";
      note.textContent = t("wizard.contents.likes_apple_note");
      wrap.appendChild(note);
    }
  });
  const newRow = document.createElement("p");
  newRow.className = "hint";
  newRow.textContent = t("wizard.contents.dest_new");
  wrap.appendChild(newRow);
  updateContentsSummary();
  updateContinue();
}
function updateContentsSummary() {
  let tracks = 0, playlists = 0;
  state.groups.forEach((g, i) => {
    if (state.selectedGroups.has(i)) { tracks += g.track_count || 0; if (g.kind !== "likes") playlists += 1; }
  });
  $("#contents-summary").textContent = t("wizard.contents.summary", { playlists, tracks })
    + (playlists === 0 ? "" : "");
  const template = $("#playlist-template").value.trim();
  const err = $("#template-error");
  if (!template) { err.textContent = t("wizard.contents.playlist_name"); err.hidden = false; }
  else err.hidden = true;
}

/* ---------------- Step 5 preview & transfer ---------------- */
function buildJobSpec() {
  const selected = state.groups.filter((g, i) => state.selectedGroups.has(i));
  const spec = {
    source_service: state.sourceService === "own" ? "file" : state.sourceService,
    destination_service: state.destService,
    playlist_name_template: $("#playlist-template").value || "{name} (Tunecrossing)",
    groups: selected.map((g) => ({ name: g.name, kind: g.kind, ref_id: g.ref_id || undefined })),
  };
  if (state.listMode === "library") {
    spec.source_kind = state.sourceService === "demo" ? "demo" : "library";
  } else if (state.listMode === "link") {
    spec.source_kind = "public_link";
    spec.url = $("#link-url").value.trim();
  } else if (state.listMode === "text") {
    spec.source_kind = "text";
    spec.text = $("#text-input").value;
  } else if (state.listMode === "file") {
    spec.source_kind = "file";
    if (state.fileInfo) { spec.file_name = state.fileInfo.name; spec.content_text = state.fileInfo.content_text; }
  }
  return spec;
}
function statusChip(item) {
  const map = {
    matched: state._lastDryRun === false ? ["wizard.review.status_added", "chip-auto"] : ["wizard.review.status_checked", "chip-auto"],
    review: ["wizard.review.status_review", "chip-review"],
    not_found: ["wizard.review.status_not_found", "chip-notfound"],
    skipped: ["wizard.review.status_skipped", ""],
    failed: ["wizard.review.status_failed", "chip-notfound"],
    pending: ["wizard.review.status_review", ""],
    written: ["wizard.review.status_added", "chip-auto"],
    would_write: ["wizard.review.status_checked", "chip-auto"],
  };
  const [key, cls] = map[item.status] || ["wizard.review.status_review", ""];
  return '<span class="chip ' + cls + '">' + escapeHtml(t(key)) + "</span>";
}
function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function renderPreview() {
  const totals = state.previewTotals || { playlists: 0, tracks: 0, auto: 0, review: 0, not_found: 0 };
  const percent = totals.tracks ? Math.round((totals.not_found / totals.tracks) * 100) : 0;
  $("#review-summary").textContent = t("wizard.review.summary", { playlists: totals.playlists, tracks: totals.tracks, percent });
  $("#review-manual-line").textContent = totals.review ? t("wizard.review.manual_needed", { count: totals.review }) : "";
  const body = $("#results-body");
  body.innerHTML = "";
  for (const item of state.previewItems) {
    const tr = document.createElement("tr");
    const foundText = item.chosen ? (item.chosen.title || "") + (item.chosen.artist ? " — " + item.chosen.artist : "") : "—";
    const needsPick = (item.status === "review" || item.status === "not_found") && (item.candidates || []).length > 0;
    let actionHtml = "";
    if (needsPick) {
      const opts = item.candidates.map((c, ci) => {
        const dur = c.duration_ms ? " (" + Math.round(c.duration_ms / 1000) + "s)" : "";
        const label = (c.title || "") + " — " + (c.artist || "") + (c.album ? " (" + c.album + dur + ")" : dur) + " • " + Math.round(c.score || 0) + "%";
        return '<option value="' + ci + '">' + escapeHtml(label) + "</option>";
      }).join("");
      actionHtml = '<label class="sr-only" for="pick-' + item.idx + '">' + escapeHtml(t("review.pick_for", { title: item.title })) +
        '</label><select id="pick-' + item.idx + '" data-idx="' + item.idx + '"><option value="">' +
        escapeHtml(t("wizard.review.pick_none")) + "</option>" + opts + "</select>";
    }
    tr.innerHTML = "<td>" + statusChip(item) + "</td>" +
      "<td>" + escapeHtml(item.title) + (item.artists && item.artists.length ? " — " + escapeHtml(item.artists.join(", ")) : "") + "</td>" +
      "<td>" + escapeHtml(foundText) + "</td><td>" + actionHtml + "</td>";
    body.appendChild(tr);
    if (needsPick) {
      const sel = tr.querySelector("select");
      sel.addEventListener("change", () => {
        if (sel.value === "") delete state.manualChoices[item.idx];
        else {
          const cand = item.candidates[Number(sel.value)];
          if (cand && cand.track) state.manualChoices[item.idx] = cand.track;
        }
      });
    }
  }
  renderCounts(state.previewItems);
}
function renderCounts(items) {
  const c = { added: 0, checked: 0, review: 0, notfound: 0, skipped: 0, failed: 0 };
  for (const i of items) {
    if (i.status === "matched" || i.status === "written" || i.status === "would_write") c.checked += 1;
    else if (i.status === "review") c.review += 1;
    else if (i.status === "not_found") c.notfound += 1;
    else if (i.status === "skipped") c.skipped += 1;
    else if (i.status === "failed") c.failed += 1;
  }
  $("#results-counts").textContent =
    "✓ " + t("wizard.review.status_added") + ": " + c.checked +
    "  ? " + t("wizard.review.status_review") + ": " + c.review +
    "  ✕ " + t("wizard.review.status_not_found") + ": " + c.notfound;
}
async function loadPreview() {
  setStatus(t("status.reading"));
  state.jobId = null;
  $("#btn-start").disabled = true;
  $("#progress-wrap").hidden = false;
  $("#btn-preview-cancel").hidden = false;
  $("#btn-pause").disabled = true;
  const res = await callApi("preview_start", buildJobSpec());
  if (!res || res.ok === false || res.preview_id == null) { $("#btn-preview-cancel").hidden = true; setStatus(""); return; }
  state._previewId = res.preview_id;
  await pollPreview(res.preview_id);
}
async function pollPreview(previewId) {
  clearInterval(state.previewTimer);
  state.previewTimer = setInterval(async () => {
    const st = await api.preview_status(previewId);
    if (!st || st.ok === false) return;
    const pct = st.total ? Math.round((st.done / st.total) * 100) : 0;
    const bar = $("#progress-bar");
    bar.max = 100; bar.value = pct;
    bar.setAttribute("aria-valuenow", String(pct));
    $("#progress-text").textContent = st.state === "reading" ? t("status.reading")
      : t("wizard.review.progress_done", { done: st.done, total: st.total });
    $("#progress-now").textContent = st.current_title ? t("wizard.review.progress_now", { track: st.current_title }) : "";
    $("#btn-preview-cancel").hidden = !(st.state === "reading" || st.state === "running");
    if (st.state === "done") {
      clearInterval(state.previewTimer);
      $("#btn-preview-cancel").hidden = true;
      const res = st.result || {};
      state.jobId = res.job_id;
      state.previewItems = res.items || [];
      state.previewTotals = res.totals || null;
      const dry = $("#dry-run");
      if (!state.settings.dry_run_first_run_done) dry.checked = true;
      state._lastDryRun = dry.checked;
      $("#btn-export-csv").disabled = !state.jobId;
      $("#btn-start").disabled = !state.jobId;
      renderPreview();
      setStatus("");
      updateStartLabel();
    } else if (st.state === "cancelled") {
      clearInterval(state.previewTimer);
      $("#btn-preview-cancel").hidden = true;
      $("#btn-start").disabled = true;
      setStatus(t("wizard.review.preview_cancelled"));
    } else if (st.state === "error") {
      clearInterval(state.previewTimer);
      $("#btn-preview-cancel").hidden = true;
      $("#btn-start").disabled = true;
      if (st.error) showError(st.error);
      setStatus("");
    }
  }, 500);
}
function updateStartLabel() {
  const dry = $("#dry-run").checked;
  $("#btn-start").textContent = t(dry ? "wizard.review.start_check" : "wizard.review.start_move");
}
function fmtDuration(totalMs) {
  if (!totalMs) return "";
  const s = Math.round(totalMs / 1000);
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}
async function pollTransfer(jobId) {
  clearInterval(state.transferTimer);
  state.transferTimer = setInterval(async () => {
    const st = await api.transfer_status(jobId);
    if (!st || st.ok === false) return;
    const pct = st.total ? Math.round((st.done / st.total) * 100) : 0;
    const bar = $("#progress-bar");
    bar.max = 100; bar.value = pct;
    bar.setAttribute("aria-valuenow", String(pct));
    $("#progress-text").textContent = t("wizard.review.progress_done", { done: st.done, total: st.total }) +
      (st.eta_seconds != null ? " • " + t("wizard.review.progress_eta", { eta: fmtEta(st.eta_seconds) }) : "");
    $("#progress-now").textContent = st.current_title ? t("wizard.review.progress_now", { track: st.current_title }) : "";
    const pauseBtn = $("#btn-pause");
    pauseBtn.textContent = st.paused ? t("wizard.review.resume") : t("wizard.review.pause");
    if (st.state === "done" || st.state === "error") {
      clearInterval(state.transferTimer);
      $("#progress-wrap").hidden = false;
      if (st.state === "error" && st.error) showError(st.error);
      const report = st.report || {};
      const skipped = (report.review || 0) + (report.not_found || 0) + (report.skipped || 0);
      if (state._lastDryRun) $("#done-message").textContent = t("wizard.review.done_check");
      else $("#done-message").textContent = t("wizard.review.done_move", {
        added: report.written != null ? report.written : (report.would_write || 0), skipped,
      });
      setStatus($("#done-message").textContent);
    }
  }, 600);
}
async function startTransfer() {
  const dry = $("#dry-run").checked;
  if (!dry && state.destService !== "file_mode") {
    const text = t("wizard.review.dry_run_confirm", { service: serviceName(state.destService) });
    $("#dryrun-confirm-text").textContent = text;
    $("#dryrun-confirm").hidden = false;
    return;
  }
  await doStartTransfer(dry);
}
async function doStartTransfer(dry) {
  if (state.jobId == null) { setStatus(t("wizard.review.no_preview")); loadPreview(); return; }
  $("#dryrun-confirm").hidden = true;
  state._lastDryRun = dry;
  if (!dry) {
    try { await api.update_settings({ dry_run_first_run_done: true }); state.settings.dry_run_first_run_done = true; } catch (e) {}
  }
  const res = await callApi("transfer_start", state.jobId, dry, state.manualChoices);
  if (!res || res.ok === false) return;
  $("#progress-wrap").hidden = false;
  $("#btn-pause").disabled = false;
  await pollTransfer(state.jobId);
}
async function exportCsv() {
  if (!state.jobId) return;
  const res = await api.transfer_report_csv(state.jobId);
  let csvText = "";
  if (typeof res === "string") csvText = res;
  else if (res && typeof res === "object" && res.ok === false) { if (res.error) showError(res.error); return; }
  else if (res && typeof res === "object") csvText = res.csv || "";
  const blob = new Blob([csvText], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "tunecrossing-report-" + state.jobId + ".csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------------- Settings ---------------- */
function renderSettingsSignins() {
  const ul = $("#settings-signins");
  ul.innerHTML = "";
  for (const svc of state.services) {
    const li = document.createElement("li");
    const label = document.createElement("span");
    const signed = isSigned(svc.id) && svc.id !== "demo";
    label.textContent = serviceName(svc.id) + " — " + (signed ? t("service.status_logged_in") : t("service.status_signed_out"));
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-secondary";
    btn.textContent = t("settings.signout");
    btn.disabled = svc.id === "demo" || !signed;
    btn.addEventListener("click", async () => {
      await callApi("logout", svc.id);
      svc.signed_in = false; svc.account_name = null;
      if (svc.id === state.sourceService) state.sourceAuth = { state: "idle", account_name: null };
      if (svc.id === state.destService) state.destAuth = { state: "idle", account_name: null };
      renderSourceCards(); renderDestCards(); renderSettingsSignins(); updateLoginPanel(); updateDestPanel(); updateContinue();
    });
    li.append(label, btn);
    ul.appendChild(li);
  }
}
function openSettings() {
  $$('input[name="set-lang"]').forEach((r) => { r.checked = r.value === state.settings.language; });
  $$('input[name="set-theme"]').forEach((r) => { r.checked = r.value === (state.settings.theme || "light"); });
  $("#set-check-updates").checked = !!state.settings.check_updates;
  renderSettingsSignins();
  $("#settings-panel").hidden = false;
  $("#settings-close").focus();
}
async function saveSettingsFromPanel() {
  const lang = (document.querySelector('input[name="set-lang"]:checked') || {}).value;
  const theme = (document.querySelector('input[name="set-theme"]:checked') || {}).value;
  const patch = {};
  if (lang) patch.language = lang;
  if (theme) patch.theme = theme;
  patch.check_updates = $("#set-check-updates").checked;
  const res = await api.update_settings(patch);
  if (res && res.settings) {
    state.settings = res.settings;
    state.lang = res.settings.language || state.lang;
    applyLang(); applyTheme(); refreshDynamic();
  }
}
function refreshDynamic() {
  renderSourceCards(); renderDestCards(); updateLoginPanel(); updateDestPanel();
  renderGroups(); renderPreview(); updateStartLabel(); updateContinue(); updateDemoBanner();
  showTab(state.listTab);
}

/* ---------------- Wiring ---------------- */
function wire() {
  $$("#steps-indicator button").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = Number(btn.dataset.goto);
      if (target < state.step) goToStep(target);
    });
  });
  $("#btn-back").addEventListener("click", () => { if (state.step > 1) goToStep(state.step - 1); });
  $("#btn-continue").addEventListener("click", async () => {
    if (state.step === 4) {
      const tpl = $("#playlist-template").value.trim();
      if (!tpl) { updateContentsSummary(); return; }
    }
    if (state.step === 5) return;
    goToStep(Math.min(state.step + 1, 5));
  });
  // Step 1/3 selection handled in card renderers.
  $$(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  $("#btn-login-source").addEventListener("click", () => { if (state.sourceService) startAuth(state.sourceService, "source"); });
  $("#btn-logout-source").addEventListener("click", async () => {
    await callApi("logout", state.sourceService);
    state.sourceAuth = { state: "idle", account_name: null };
    state.libraryRead = false;
    updateLoginPanel(); updateContinue();
  });
  $("#btn-read-library").addEventListener("click", async () => {
    setStatus(t("status.reading"));
    const svc = state.sourceService;
    const res = await callApi("source_list", svc);
    setStatus("");
    if (!res || res.ok === false) return;
    state.libraryRefs = res.playlists || [];
    state.libraryRead = true;
    const ul = $("#library-preview");
    ul.innerHTML = "";
    for (const ref of state.libraryRefs) {
      const li = document.createElement("li");
      li.textContent = ref.name + " — " + ref.track_count + " " + (state.lang === "ru" ? "треков" : "tracks");
      ul.appendChild(li);
    }
    updateContinue();
  });
  $("#btn-read-likes").addEventListener("click", async () => {
    setStatus(t("status.reading"));
    const svc = state.sourceService;
    const res = await callApi("source_read_liked", svc);
    setStatus("");
    if (!res || res.ok === false) return;
    state.likesRefs = res.tracks || [];
    state.likesRead = true;
    const ul = $("#likes-preview");
    ul.innerHTML = "";
    for (const t of state.likesRefs.slice(0, 50)) {
      const li = document.createElement("li");
      li.textContent = (t.artists || []).join(", ") + " — " + t.title;
      ul.appendChild(li);
    }
    if (state.likesRefs.length > 50) {
      const li = document.createElement("li");
      li.textContent = "... и ещё " + (state.likesRefs.length - 50) + " треков";
      li.style.fontStyle = "italic";
      ul.appendChild(li);
    }
    updateContinue();
  });
  $("#btn-read-library-full").addEventListener("click", async () => {
    setStatus(t("status.reading"));
    const svc = state.sourceService;
    const res = await callApi("source_list", svc);
    setStatus("");
    if (!res || res.ok === false) return;
    state.libraryRefs = res.playlists || [];
    state.libraryRead = true;
    const ul = $("#library-preview-full");
    ul.innerHTML = "";
    for (const ref of state.libraryRefs) {
      const li = document.createElement("li");
      li.textContent = ref.name + " — " + ref.track_count + " " + (state.lang === "ru" ? "треков" : "tracks");
      ul.appendChild(li);
    }
    updateContinue();
  });
  $("#btn-check-link").addEventListener("click", async () => {
    const url = $("#link-url").value.trim();
    if (!url) return;
    const res = await callApi("source_read_public_link", state.sourceService, url);
    if (!res || res.ok === false) return;
    state.linkChecked = { id: res.playlist.id, name: res.playlist.name, track_count: res.count };
    $("#link-result").textContent = t("wizard.list.link_found", { name: res.playlist.name, count: res.count });
    $("#link-limited").hidden = !res.limited_embed;
    updateContinue();
  });
  $("#text-input").addEventListener("input", () => {
    $("#text-count").textContent = t("wizard.list.text_recognized", { count: countTextTracks() });
    updateContinue();
    if (state.step >= 4) renderGroups();
  });
  const fileInput = $("#file-input");
  const dropZone = $("#drop-zone");
  async function handleFile(file) {
    if (!file) return;
    // FileReader.readAsText: UTF-8 with replacement of invalid bytes (documented).
    const contentText = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(reader.error);
      reader.readAsText(file, "UTF-8");
    });
    const res = await callApi("source_parse_file", file.name, contentText);
    if (!res || res.ok === false) return;
    state.fileInfo = { name: file.name, content_text: contentText, count: res.count, tracks: res.tracks, format: res.format };
    $("#file-result").textContent = t("wizard.list.file_read", { file: file.name, format: res.format, count: res.count });
    updateContinue();
  }
  fileInput.addEventListener("change", () => handleFile(fileInput.files && fileInput.files[0]));
  ["dragenter", "dragover"].forEach((ev) => dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.classList.add("drag-over"); }));
  ["dragleave", "drop"].forEach((ev) => dropZone.addEventListener(ev, (e) => { e.preventDefault(); dropZone.classList.remove("drag-over"); }));
  dropZone.addEventListener("drop", (e) => handleFile(e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]));
  // Step 3
  $("#btn-login-dest").addEventListener("click", () => { if (state.destService) startAuth(state.destService, "dest"); });
  $("#btn-logout-dest").addEventListener("click", async () => {
    await callApi("logout", state.destService);
    state.destAuth = { state: "idle", account_name: null };
    const m = serviceMeta(state.destService); if (m) { m.signed_in = false; m.account_name = null; }
    renderDestCards(); updateContinue();
  });
  $("#btn-consent-continue").addEventListener("click", async () => {
    const d = state.destService;
    if (!d) return;
    await callApi("set_consent", d, true);
    state.settings.consents[d] = true;
    renderDestCards(); updateContinue();
    await startAuth(d, "dest");
  });
  $("#btn-consent-filemode").addEventListener("click", () => selectDest("file_mode"));
  $("#btn-consent-modal-ok").addEventListener("click", acceptConsentModal);
  $("#btn-consent-modal-file").addEventListener("click", () => {
    const pending = state.consentPending;
    closeConsentModal();
    if (pending && pending.slot === "dest") selectDest("file_mode");
    else showTab("text");
  });
  // Step 4/5
  $("#playlist-template").addEventListener("input", updateContentsSummary);
  $("#dry-run").addEventListener("change", (e) => {
    const dry = e.target.checked;
    if (!dry && state.destService !== "file_mode") {
      $("#dryrun-confirm").hidden = false;
      $("#dryrun-confirm-text").textContent = t("wizard.review.dry_run_confirm", { service: serviceName(state.destService) });
    } else $("#dryrun-confirm").hidden = true;
    state._lastDryRun = dry;
    updateStartLabel();
  });
  $("#btn-dryrun-keep").addEventListener("click", () => {
    $("#dry-run").checked = true;
    $("#dryrun-confirm").hidden = true;
    state._lastDryRun = true;
    updateStartLabel();
  });
  $("#btn-dryrun-go").addEventListener("click", () => doStartTransfer(false));
  $("#btn-start").addEventListener("click", startTransfer);
$("#btn-preview-cancel").addEventListener("click", () => { if (state._previewId != null) api.preview_cancel(state._previewId); });
  $("#btn-pause").addEventListener("click", async () => {
    if (!state.jobId) return;
    const btn = $("#btn-pause");
    const isResume = btn.textContent === t("wizard.review.resume");
    if (isResume) await callApi("transfer_resume", state.jobId);
    else await callApi("transfer_pause", state.jobId);
  });
  $("#btn-export-csv").addEventListener("click", exportCsv);
  $("#btn-new-transfer").addEventListener("click", () => {
    state.jobId = null; state.previewItems = []; state.manualChoices = {};
    clearInterval(state.transferTimer);
    $("#progress-wrap").hidden = true; $("#done-message").textContent = "";
    goToStep(1);
  });
  // Header / settings / errors
  $("#lang-ru").addEventListener("click", async () => setLanguage("ru"));
  $("#lang-en").addEventListener("click", async () => setLanguage("en"));
  $("#theme-toggle").addEventListener("click", async () => {
    const next = state.settings.theme === "dark" ? "light" : "dark";
    const res = await api.update_settings({ theme: next });
    if (res && res.settings) state.settings.theme = res.settings.theme;
    else state.settings.theme = next;
    applyTheme();
  });
  $("#settings-open").addEventListener("click", openSettings);
  $("#settings-close").addEventListener("click", async () => {
    await saveSettingsFromPanel();
    $("#settings-panel").hidden = true;
    $("#settings-open").focus();
  });
  $$('input[name="set-lang"], input[name="set-theme"], #set-check-updates').forEach((el) => {
    el.addEventListener("change", saveSettingsFromPanel);
  });
  $("#btn-wipe").addEventListener("click", () => { $("#wipe-confirm").hidden = false; $("#btn-wipe-cancel").focus(); });
  $("#btn-wipe-cancel").addEventListener("click", () => { $("#wipe-confirm").hidden = true; });
  $("#btn-wipe-confirm").addEventListener("click", async () => {
    $("#wipe-confirm").hidden = true;
    $("#settings-panel").hidden = true;
    const res = await callApi("wipe_all_data");
    if (res && res.ok === false) return;
    state.settings = { language: state.lang, theme: state.settings.theme, check_updates: true, consents: {}, update_repo: "devilnevecry/tunecrossing", dry_run_first_run_done: false };
    state.sourceService = null; state.destService = null;
    state.jobId = null; state.previewItems = []; state.manualChoices = {};
    state.sourceAuth = { state: "idle", account_name: null };
    state.destAuth = { state: "idle", account_name: null };
    await bootstrap();
    goToStep(1);
    setStatus(t("settings.done"));
  });
  $("#btn-error-ok").addEventListener("click", hideError);
  $("#btn-copy-diagnostics").addEventListener("click", async () => {
    let text = "";
    const raw = await api.copy_diagnostics(state.lastErrorText || "");
    text = typeof raw === "string" ? raw : (raw && raw.text) || state.lastErrorText;
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text; document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); } catch (e2) { /* clipboard unavailable */ }
      ta.remove();
    }
    setStatus(t("error.copy_diagnostics"));
  });
  $("#demo-exit").addEventListener("click", () => {
    if (state.sourceService === "demo") state.sourceService = null;
    if (state.destService === "demo") state.destService = null;
    updateDemoBanner(); renderSourceCards(); renderDestCards(); updateContinue();
    goToStep(1);
  });
}
async function setLanguage(lang) {
  const res = await api.update_settings({ language: lang });
  if (res && res.settings) state.settings.language = res.settings.language;
  state.lang = lang;
  applyLang();
  refreshDynamic();
}
async function bootstrap() {
  const res = await callApi("get_bootstrap");
  if (!res || res.ok === false) return;
  state.services = res.services || [];
  if (res.settings) {
    state.settings = Object.assign(state.settings, res.settings);
    state.lang = state.settings.language || "ru";
  }
  applyLang(); applyTheme();
  renderSourceCards(); renderDestCards(); updateLoginPanel(); updateDestPanel(); updateContinue();
  if (state.settings.check_updates) {
    try {
      const up = await api.check_updates();
      if (up && up.available && up.latest_version) {
        const banner = $("#update-banner");
        banner.hidden = false;
        banner.innerHTML = "";
        const span = document.createElement("span");
        span.textContent = t("update.available", { version: up.latest_version }) + " ";
        banner.appendChild(span);
        if (up.url) {
          const a = document.createElement("a");
          a.href = up.url; a.target = "_blank"; a.rel = "noopener noreferrer";
          a.textContent = t("update.download");
          banner.appendChild(a);
        }
      }
    } catch (e) { /* updates are best-effort */ }
  }
}
function init() {
  state.isMock = api instanceof MockApi;
  wire();
  bootstrap().then(() => goToStep(1));
}
/* Bridge selection: desktop injects window.pywebview.api (pywebviewready);
   plain browser (?demo=1) falls back to MockApi so the page works offline. */
(function start() {
  const demoParam = new URLSearchParams(location.search).has("demo");
  const ready = () => !!(window.pywebview && window.pywebview.api);
  if (demoParam) { api = new MockApi(); init(); return; }
  if (ready()) { api = window.pywebview.api; init(); return; }
  let started = false;
  const launch = () => {
    if (started) return;
    started = true;
    api = ready() ? window.pywebview.api : new MockApi();
    init();
  };
  window.addEventListener("pywebviewready", launch);
  setTimeout(launch, 1200);
})();
