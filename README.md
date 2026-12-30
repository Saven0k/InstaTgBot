# InstaTgBot

[English](README.md) · [Русский](README.ru.md)

**A self-hosted publishing workspace, controlled from Telegram.**

Send a video, write a caption, select destinations and set a time. InstaTgBot keeps the job in a durable local queue, publishes through configured adapters and reports the result back to you.

## What it does

- **Telegram workspace** — create, edit and cancel jobs from a private chat.
- **Scheduled delivery** — persist jobs in SQLite and process them at the selected time in your configured time zone.
- **Per-platform results** — track delivery status and links independently for each destination.
- **Duplicate detection** — compare exact video files using SHA-256 against the local queue and publication history for each destination.
- **Failure handling** — pause missed or uncertain deliveries for review to avoid accidental repeats.
- **Self-hosting** — keep the database, media and credentials on infrastructure you control.

## Supported destinations

| Destination | Status | Connection |
| --- | --- | --- |
| Telegram | Video and text | Bot with channel publishing rights |
| YouTube | Video | External YouTube MCP server with Google OAuth |
| VK | Video and text | VK API credentials with appropriate permissions |
| Instagram | Extension point | Adapter not yet implemented |
| MAX | Extension point | Adapter not yet implemented |

Connections are disabled until configured. Platform permissions and account policies still apply. YouTube uploads are public; configure the correct channel and audience setting before enabling the adapter.

## Quick start

Requires Python 3.11 or newer. Run the following commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit the local `.env` file. Set `BOT_TOKEN` to the token from BotFather and `ALLOWED_USER_IDS` to the numeric Telegram IDs permitted to control the bot. Set `BOT_TIMEZONE` to an IANA time zone such as `Europe/Moscow`. Leave unused destinations disabled.

```powershell
.\.venv\Scripts\python.exe -m instatgbot --check
.\.venv\Scripts\python.exe -m instatgbot
```

Open the bot in Telegram and send `/start`. The process must remain running with internet access to deliver scheduled jobs. On Linux or macOS, use `.venv/bin/python` in place of the Windows executable.

## Connect destinations

### Telegram

Add your bot as an administrator of the destination channel with permission to post. Set `TELEGRAM_CHANNEL_ID` in `.env` to the channel's numeric ID or public `@username`.

### YouTube

Install and authorize a compatible YouTube MCP server separately. It must expose `get_my_channel`, `upload_video` and `upload_video_status` over stdio. Set `YOUTUBE_MCP_ENTRY` to the absolute path of its Node.js entry file and `YOUTUBE_MCP_HOME` to the absolute path of its private token directory. Choose the appropriate `YOUTUBE_MADE_FOR_KIDS` value, optionally set `YOUTUBE_ACCOUNT`, then enable `YOUTUBE_MCP_ENABLED=true`. Keep OAuth credentials outside the repository.

### VK

Set `VK_GROUP_ID` to the positive community ID. For video, provide a user token with access to the community and the required `wall` and `video` permissions in `VK_USER_TOKEN`. For text posts using `VK_COMMUNITY_TOKEN`, install a compatible VK MCP separately and set `VK_MCP_ENTRY` to its absolute Node.js entry path. `VK_NODE` defaults to `node`. Set `VK_PUBLISH_ENABLED=true` only after verifying access.

## Daily workflow

1. Send `/new` and upload one video with an optional caption.
2. Select the destinations and enter a future time, for example `завтра 12:00` or `30.12.2030 12:00`. The bot currently accepts Russian date input.
3. The job enters the queue automatically. Use `/queue` to inspect or edit pending jobs and `/history` for completed results.
4. If an exact duplicate is found, choose whether to skip matching destinations, explicitly allow a repeat or cancel.

Other commands include `/text` for Telegram or VK text posts, `/settings` for connection status, `/help` for guidance and `/cancel` to leave the current input flow. The interface currently uses Russian messages.

## Operational notes

- Duplicate detection covers locally recorded video bytes. Re-encoded or edited videos and posts made outside the bot are not detected.
- Jobs more than 15 minutes overdue are blocked for review. An uncertain external result must be checked on the destination before retrying.
- The standard Telegram Bot API limits bot downloads to 20 MB. Larger files require a separately configured [Local Bot API Server](https://core.telegram.org/bots/api#using-a-local-bot-api-server).
- Platform-specific format, size, permission and rate limits apply. Keep adequate disk space for stored media.
- Never commit `.env`, tokens, OAuth files, the SQLite database or uploaded media. Protect and back up the data directory using SQLite's online backup API.

## Docker

After creating and configuring `.env`, run `docker compose up --build -d`. The default image contains Python and supports Telegram. YouTube and VK MCP integrations additionally need Node.js, their separately installed MCP servers and private OAuth or token files available inside the container. Extend the image and configure secure mounts before enabling them. Stop the container with `docker compose down`.

## Project layout

```text
instatgbot/
  handlers.py       Telegram conversation and commands
  storage.py        SQLite jobs, states and delivery records
  worker.py         Scheduled delivery and recovery checks
  duplicates.py     Streaming video fingerprints
  publishing.py     Destination adapter interface
  *_publisher.py    Platform-specific integration
tests/              Offline automated tests
```

## Development

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

Tests use local fixtures and mocked transports. They do not publish to external services.

## License

This project is distributed under the custom [InstaTgBot Source License](LICENSE). Personal and non-commercial use, modification and redistribution are permitted under its terms. Commercial use requires written permission from the copyright holder.
