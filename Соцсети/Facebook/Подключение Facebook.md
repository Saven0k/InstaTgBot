# Подключение Facebook

Бот публикует текст и видео на страницу Facebook через официальный Graph API. По умолчанию отправка выключена. Профили пользователей и Reels через отдельный API пока не поддерживаются.

1. Создайте приложение в [Meta for Developers](https://developers.facebook.com/) и получите токен страницы, которой вы управляете. Для публикации нужны права `pages_manage_posts` и `pages_read_engagement`. Для получения списка страниц обычно требуется `pages_show_list`. Для доступа к чужим страницам могут потребоваться App Review и дополнительные разрешения.
2. В локальном `Бот/.env` заполните `FACEBOOK_PAGE_ID`, `FACEBOOK_PAGE_ACCESS_TOKEN`, при необходимости измените `FACEBOOK_GRAPH_VERSION`. Установите `FACEBOOK_PUBLISH_ENABLED=true`. Токен не отправляйте в чат или Git.
3. Из папки `Бот` выполните ` .\.venv\Scripts\python.exe -m scripts.check_facebook --live` без начального пробела. Скрипт проверяет чтение страницы, публикаций не создаёт.
4. Перезапустите бота. При создании публикации выберите Facebook и подтвердите расписание. Для старых заблокированных задач подтвердите заново.

Токен имеет срок действия и может быть отозван. При ошибке обновите его локально. При неопределённом результате проверьте страницу вручную перед повторной отправкой.

Документация Meta: [Page Videos](https://developers.facebook.com/docs/graph-api/reference/page/videos/) и [Graph API](https://developers.facebook.com/docs/graph-api/).
