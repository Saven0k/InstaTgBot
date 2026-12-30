# Подключение YouTube для Shorts

## 1. Создать проект Google Cloud

1. Откройте [Google Cloud Console](https://console.cloud.google.com/).
2. Вверху нажмите выбор проекта → «Создать проект». Назовите его, например, MediaPult YouTube.
3. Выберите созданный проект. Откройте [библиотеку YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) и нажмите «Включить». Для обычной загрузки платный тариф не требуется. Не подключайте биллинг ради этой настройки.

## 2. Настроить вход

1. Откройте [Google Auth platform](https://console.cloud.google.com/auth/overview) в том же проекте. Нажмите «Начать», если предлагается.
2. Укажите название приложения и контактный email. Для личного Gmail выберите External («Внешняя»).
3. В разделе Audience («Аудитория») добавьте Google-аккаунт владельца нужного канала в Test users («Тестовые пользователи»), если приложение в режиме Testing.
4. В Clients («Клиенты») нажмите Create client → Desktop app («Компьютер»). Сохраните Client ID и Client secret в приватном локальном месте. Не отправляйте их в чат.
5. Если приложение остаётся в Testing, refresh token для YouTube обычно истекает через 7 дней. Для длительной работы рассмотрите перевод приложения в Production в Audience. Это может вызвать предупреждение о непроверенном приложении. Проверьте доступность публичной публикации на своём проекте в YouTube Studio.

## 3. Авторизация MCP

Установлен [youtube-mcp-cli](https://github.com/thenavidm/youtube-mcp-cli) из исходников версии 3.1.0 (коммит 4eabcbf). Требуется Node.js 22 или новее. Для загрузки нужен OAuth владельца канала. API key для этого недостаточно.

Из корня проекта запустите в PowerShell

```powershell
& '.\Соцсети\YouTube\Подключить YouTube.ps1'
```

Введите Client ID и Client secret локально в запросах скрипта. Ввод секрета скрыт. Откроется браузер Google. Выберите нужный канал и подтвердите доступ. MCP запрашивает также управление YouTube и чтение аналитики. Если браузер не открылся, скопируйте адрес входа из терминала в браузер. Не отправляйте этот адрес или коды в чат.

MCP хранит подключённый канал в `Соцсети/YouTube/.private/channels.json`. Файл зашифрован средствами MCP с привязкой к учётной записи Windows и компьютеру. Это не защищает от программ, работающих под той же учётной записью. Папка исключена из Git. Бот должен использовать тот же YOUTUBE_MCP_HOME. Повторный запуск требует того же OAuth-клиента.

Локальная поправка для Windows в src/auth.ts запускает браузер через rundll32 и обрабатывает ошибки запуска. После обновления исходников поправку нужно проверить и пересобрать TypeScript. Секреты в скрипте не записываются вручную. CLI сохраняет данные после согласия Google в приватное хранилище.

После входа скрипт спросит, предназначены ли все будущие ролики через бота для детей, и запишет выбранный ответ вместе с путями MCP в Бот/.env. Это настройка для каждого загружаемого видео. Если аудитория различается, измените значение YOUTUBE_MADE_FOR_KIDS перед публикацией соответствующего ролика. После настройки перезапустите бота, чтобы он прочитал новые переменные.

## 4. Что учесть

- Shorts определяет сам YouTube по файлу. Для обычного канала подходят вертикальные или квадратные ролики до 3 минут. Практический вариант — MP4 1080×1920.
- Расписание требует будущего времени с часовым поясом. Проверяйте канал и время до подтверждения.
- Публичность загрузки зависит от доступов проекта и канала. Проверьте статус в YouTube Studio.
- Публикация и тестовая загрузка выполняются только по отдельному указанию владельца.

## Источники

- [Настройка MCP](https://github.com/thenavidm/youtube-mcp-cli/blob/main/INSTALL.md)
- [Google OAuth для desktop](https://developers.google.com/identity/protocols/oauth2/native-app)
- [Загрузка YouTube Data API](https://developers.google.com/youtube/data/guides/uploading_a_video)
- [Метод videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert)
- [Требования к Shorts](https://support.google.com/youtube/answer/15424877)

## Восстановление MCP на другом компьютере

Из корня проекта установите Node.js 22+ и Git, затем выполните в PowerShell

```powershell
git clone https://github.com/thenavidm/youtube-mcp-cli.git 'Инструменты/MCP/youtube-source'
git -C 'Инструменты/MCP/youtube-source' checkout 4eabcbf8ad9d7a4a100ce1c6d1d00c982ce32e5e
git -C 'Инструменты/MCP/youtube-source' apply '../youtube-windows.patch'
npm ci --prefix 'Инструменты/MCP/youtube-source' --ignore-scripts
npm run build --prefix 'Инструменты/MCP/youtube-source'
```

Затем повторите OAuth. Приватное хранилище привязано к компьютеру и учётной записи Windows.
