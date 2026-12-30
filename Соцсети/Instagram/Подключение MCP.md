# Подключение Instagram MCP

Проверено 29 декабря 2026 года. Telegram-бот запущен отдельно. Instagram пока не подключён и публикации не выполняются.

## Рекомендуемый путь

Используем сторонний бесплатный MIT-проект [jlbadano/ig-mcp](https://github.com/jlbadano/ig-mcp), работающий с официальным API Meta. Режим `instagram_login` позволяет обойтись без Facebook Page, но нужны профессиональный Instagram Business/Creator и приложение Meta.

## Что сделать владельцу

1. Проверьте тип Instagram-аккаунта. Для API нужен Business или Creator, обычный личный аккаунт не подходит. Подключать следует свой аккаунт или аккаунт, которым вы управляете.
2. Откройте [Meta for Developers](https://developers.facebook.com/apps/), войдите и завершите регистрацию разработчика, если её ещё нет.
3. Нажмите **Create App / Создать приложение**. В текущей инструкции Meta для Instagram указан сценарий **Other / Другое**, затем тип **Business**. Название можно задать **МедиаПульт**. Пункты интерфейса могут отличаться при обновлении кабинета.
4. Добавьте продукт **Instagram → Set up**. Откройте **API setup with Instagram login** (также может называться **API setup with Instagram business login**).
5. В **Generate access tokens** нажмите **Add account**, войдите в нужный Instagram и подтвердите доступ. Если кабинет просит принять приглашение тестировщика/роль, сначала завершите этот шаг для того же аккаунта.
6. Нажмите **Generate token** рядом с добавленным аккаунтом. Для чтения своего профиля и публикации нужны `instagram_business_basic` и `instagram_business_content_publish`. Доступ к сообщениям и комментариям для нашей первой задачи не нужен.
7. В папке этой инструкции уже подготовлен локальный `.env`. Вставьте токен после `INSTAGRAM_ACCESS_TOKEN=` и сохраните файл. `INSTAGRAM_USER_ID` можно пока оставить пустым. Это ID Instagram, не Telegram.

Токен, пароль, код подтверждения и cookies не отправляйте в чат. Сам `.env` исключён из Git. Генерация токена не публикует контент. Для собственных/управляемых аккаунтов Business Login описывает Standard Access; если кабинет потребует дополнительную проверку, её требования нужно разобрать по фактическому экрану, а не обходить.

## Подключение программы — следующий этап

Наличие токена ещё не включает публикации. Далее нужно установить MCP, передать ему переменные из локального `.env` и проверить `validate_access_token` / профиль без публикаций. Документированный запуск — `npx -y @jlbadano/ig-mcp` (нужен Node.js; запускает Python-сервер через uv). Перед рабочей установкой следует закрепить проверенную версию пакета. Один запуск `npx` без загрузки переменных из этой папки токен не подхватит автоматически.

Пример MCP-конфигурации без секретов, если клиент умеет передавать переменные окружения:

```json
{
  "mcpServers": {
    "instagram": {
      "command": "npx",
      "args": ["-y", "@jlbadano/ig-mcp"],
      "env": {
        "INSTAGRAM_AUTH_MODE": "instagram_login",
        "INSTAGRAM_ACCESS_TOKEN": "SET_LOCALLY_NOT_IN_CHAT",
        "INSTAGRAM_API_VERSION": "v27.0"
      }
    }
  }
}
```

Реальную конфигурацию подготовим локально при установке, без помещения токена в отслеживаемый JSON. Затем добавим вызовы MCP в адаптер Telegram-бота. Сейчас `publishing.py` намеренно возвращает ожидание подключения. Публичный HTTPS-доступ к видео для Meta и ограничения Reels проверяются при реализации адаптера. Ни установка, ни тестовая публикация этой инструкцией не выполнены.

Токены из App Dashboard по текущей документации действуют 60 дней. Для долгой работы потребуется продление: MCP содержит `refresh_access_token`, новое значение должно сохраняться в локальных настройках.

## Почему уточнена прежняя рекомендация

У ранее найденного [instagram-lyr](https://github.com/ishan-parihar/instagram-lyr) текущий код отличается от README: `--login` импортирует сессию уже авторизованного браузера, а не открывает окно входа. На проверке адрес пакета PyPI не найден, Windows-импорт браузера требует отдельной проверки. Поэтому старую команду `uvx instagram-lyr` нельзя считать проверенной рабочей инструкцией. Этот неофициальный вариант не установлен; его можно исследовать отдельно, если вход без приложения Meta остаётся обязательным.

## Источники

- [Создание Instagram-приложения Meta](https://developers.facebook.com/documentation/instagram-platform/create-an-instagram-app).
- [Получение токена из кабинета](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/get-started/).
- [Business Login и уровни доступа](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/business-login/).
- [Режимы авторизации выбранного MCP](https://github.com/jlbadano/ig-mcp/blob/main/AUTHENTICATION_GUIDE.md).
- [Фактическая реализация login в instagram-lyr](https://github.com/ishan-parihar/instagram-lyr/blob/main/instagram_mcp_server/setup.py).
