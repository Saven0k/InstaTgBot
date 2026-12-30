# Подключение Facebook через Playwright

Бот открывает отдельный профиль Chrome и публикует текст или видео от имени страницы. Вход выполняется вручную. API-токен не нужен.

1. В локальном \`.env\` папки \`Бот\` заполните \`FB_PAGE_SLUG\` (часть адреса страницы после facebook.com/), \`FB_PAGE_NAME\` (точное название страницы), \`FB_PLAYWRIGHT_PROFILE=./data/facebook-profile\`. Для начала оставьте \`FB_PLAYWRIGHT_ENABLED=false\`.
2. В PowerShell из папки \`Бот\` выполните

   \`\`\`powershell
   ..\.venv\Scripts\python.exe -m pip install -r requirements-playwright.txt
   ..\.venv\Scripts\python.exe -m instatgbot.facebook_publisher login
   \`\`\`

3. В открытом Chrome войдите в Facebook и переключитесь на страницу клиники. Вернитесь в PowerShell и нажмите Enter. Скрипт проверит редактор и закроет Chrome без публикации.
4. После успешной проверки установите \`FB_PLAYWRIGHT_ENABLED=true\` и перезапустите бота. Выберите Facebook при создании публикации.

Профиль содержит сессию входа. Храните его только локально. При запросе 2FA или CAPTCHA пройдите проверку вручную. При изменении интерфейса Facebook сценарий может остановиться до отправки. Проверка реальной публикации требует аккаунта владельца. При неопределённом результате проверьте страницу перед повтором.
