# Запуск Telegram-бота и подготовка Instagram MCP

Дата: 29 декабря 2026 года.

## Результат

Запущен локальный Telegram-бот `@MediaPultBot` в скрытом фоновом процессе. PID запуска 33248, рабочая папка `Бот`. Токен загружен из локального `.env` внутри Python; его значение и Telegram ID владельца не выводились и в отчёт не записаны. Настроен один разрешённый пользователь.

Проверено через Telegram API без отправки сообщений владельцу: getMe успешен; getWebhookInfo показывает отсутствие webhook; getMyCommands возвращает start, new, queue, history, settings, cancel, help. Процесс после запуска остаётся живым, журнал содержит сообщение запуска, stderr на момент проверки пустой. Полный диалог живого Telegram владелец проверяет отправкой /start — это не имитировалось агентом от его имени. Параллельный getUpdates не вызывался.

PID сохранён в `Бот/data/bot.pid`, stdout/stderr в `Бот/data/logs`. Данные исключены из Git. После выключения/перезапуска компьютера бот не стартует автоматически; для продолжения нужен новый запуск.

Подготовлены `Соцсети/Instagram/Подключение MCP.md`, `.env.example` и пустой локальный `.env` для Instagram. Последний исключён из Git. Instagram MCP не установлен, токен Meta не получен, подключения и публикации не выполнялись.

## Проверки и решение по Instagram

Три независимые проверки: актуальная авторизация instagram-lyr; официальный путь ig-mcp; проверка безопасного запуска Telegram без чтения секретов.

У прежнего кандидата instagram-lyr обнаружены расхождения: README обещает окно входа, текущий setup.py импортирует существующие browser cookies. Пакет по проверенному адресу PyPI не найден, поддержка обнаружения браузера на Windows требует дополнительной проверки. Поэтому инструкция предлагает официальный Meta API через бесплатный MIT-проект jlbadano/ig-mcp, режим instagram_login. Он требует профессиональный Instagram и приложение Meta; Facebook Page для этого режима не нужна. Если требование «без приложения Meta» обязательно, сессионный вариант нужно отдельно исследовать, а не считать уже готовым.

## Источники

- https://github.com/jlbadano/ig-mcp/blob/main/AUTHENTICATION_GUIDE.md
- https://developers.facebook.com/documentation/instagram-platform/create-an-instagram-app
- https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/get-started/
- https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/business-login/
- https://github.com/ishan-parihar/instagram-lyr/blob/main/instagram_mcp_server/setup.py
- https://github.com/ishan-parihar/instagram-lyr/blob/main/instagram_mcp_server/drivers/browser.py
- Telegram getMe/getWebhookInfo/getMyCommands (авторизованные проверки локальной конфигурации, без включения секретных URL в отчёт).

## Оставшиеся шаги

1. Владелец открывает @MediaPultBot и отправляет /start.
2. По инструкции создаёт приложение Meta, подключает управляемый Instagram и получает токен; сохраняет его только в `Соцсети/Instagram/.env`.
3. Установить и проверить ig-mcp, затем связать его с адаптером бота. Наличие токена само по себе публикации не включает.
4. Отдельно согласовать тестовую публикацию. Проверить доступ Meta к видео, формат Reels, продление токена и расписание.

Платных действий не было. SKILLS.md не менялся: согласованные пресеты/офсеты не появлялись.
