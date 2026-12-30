"""Private Telegram UI. Platform adapters are intentionally connected elsewhere."""

from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from aiogram import BaseMiddleware, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton,
    Message, ReplyKeyboardMarkup,
    ErrorEvent,
)

from .publishing import PLATFORMS, build_publishers
from .storage import DuplicatePostError

STATUSES = {
    "draft": "Черновик", "queued": "В очереди", "processing": "Обрабатывается",
    "blocked": "Ожидает подключения площадок", "published": "Опубликовано",
    "failed": "Ошибка", "unknown": "Нужна проверка результата", "cancelled": "Отменено",
    "pending": "Ожидает",
}
EDITABLE = {"draft", "queued", "blocked", "failed"}
CAPTION_LIMIT = 2200
PLATFORM_ICONS = {"instagram": "📸", "vk": "🔵", "facebook": "🌐", "youtube": "▶️", "telegram": "✈️", "max": "💬"}


def parse_schedule(text: str, tz_name: str, now: datetime | None = None) -> str:
    """Return a future UTC timestamp, rejecting nonexistent/ambiguous local times."""
    zone = ZoneInfo(tz_name)
    current = (now or datetime.now(timezone.utc)).astimezone(zone)
    value = text.strip().lower()
    try:
        if value.startswith("завтра "):
            clock = datetime.strptime(value[7:].strip(), "%H:%M").time()
            naive = datetime.combine(current.date() + timedelta(days=1), clock)
        else:
            naive = datetime.strptime(value, "%d.%m.%Y %H:%M")
    except ValueError as exc:
        raise ValueError("Напишите дату как 30.12.2026 12:00 или завтра 12:00.") from exc
    local = naive.replace(tzinfo=zone)
    if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != naive:
        raise ValueError("Такого местного времени нет из-за перевода часов. Выберите другое.")
    if local.utcoffset() != naive.replace(tzinfo=zone, fold=1).utcoffset():
        raise ValueError("Время неоднозначно из-за перевода часов. Выберите другое.")
    if local <= current:
        raise ValueError("Дата должна быть в будущем.")
    return local.astimezone(timezone.utc).isoformat()


def pretty_time(value: str | None, tz_name: str) -> str:
    if not value:
        return "ещё не выбрано"
    return datetime.fromisoformat(value).astimezone(ZoneInfo(tz_name)).strftime("%d.%m.%Y %H:%M")


def buttons(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
        for row in rows
    ])


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="➕ Новая публикация"), KeyboardButton(text="📅 Очередь")],
        [KeyboardButton(text="📚 История"), KeyboardButton(text="⚙️ Настройки")],
    ], resize_keyboard=True)


class OwnerOnly(BaseMiddleware):
    def __init__(self, allowed: frozenset[int]):
        self.allowed = allowed
        self.locks: dict[int, asyncio.Lock] = {}

    async def __call__(self, handler, event, data):
        user = event.from_user
        message = event.message if isinstance(event, CallbackQuery) else event
        if not user or user.id not in self.allowed or not message or message.chat.type != "private":
            if isinstance(event, CallbackQuery):
                await event.answer("Доступ запрещён.", show_alert=True)
            elif isinstance(event, Message) and event.chat.type == "private":
                await event.answer("Доступ закрыт. Попросите владельца добавить ваш Telegram ID в настройки.")
            return None
        async with self.locks.setdefault(user.id, asyncio.Lock()):
            return await handler(event, data)


def build_router(store, settings, bot=None) -> Router:
    router = Router(name="publication_ui")
    publishers = build_publishers(bot)
    middleware = OwnerOnly(settings.allowed_user_ids)
    router.message.outer_middleware(middleware)
    router.callback_query.outer_middleware(middleware)

    @router.errors()
    async def ui_error(event: ErrorEvent):
        logging.getLogger(__name__).error("Ошибка обработки команды Telegram. Данные и секреты в журнал не записаны.")
        message = event.update.message or (event.update.callback_query.message if event.update.callback_query else None)
        if message and message.chat.type == "private" and message.chat.id in settings.allowed_user_ids:
            try:
                await message.answer("Не удалось завершить действие. Откройте /queue, проверьте состояние и повторите команду.")
            except Exception:
                pass
        return True

    async def show_platforms(message: Message, post: dict):
        chosen = post.get("platforms", [])
        rows = [[(f"{'✅ ' if key in chosen else '▫️ '}{label}", f"p:toggle:{post['id']}:{key}")]
                for key, label in PLATFORMS.items() if post.get("media_path") or (
                    key in {"telegram", "vk", "facebook"} and getattr(publishers[key], "supports_text", True))]
        rows += [[("Продолжить →", f"p:platforms_done:{post['id']}")],
                 [("Отменить публикацию", f"p:cancel:{post['id']}")]]
        await message.answer("Выберите площадки. Можно несколько.", reply_markup=buttons(rows))

    async def show_preview(message: Message, post: dict, with_video: bool = True):
        tz_name = post.get("timezone") or settings.timezone
        if with_video and post.get("file_id"):
            try:
                await message.answer_video(video=post["file_id"])
            except TelegramBadRequest:
                await message.answer_document(document=post["file_id"])
        caption = post.get("caption") or ""
        if len(caption) > 2800:
            await message.answer(caption, parse_mode=None)
            caption = "см. сообщение выше"
        destinations = ", ".join(PLATFORMS.get(p, p) for p in post.get("platforms", [])) or "не выбраны"
        text = (
            f"Публикация №{post['id']} · {STATUSES.get(post['status'], post['status'])}\n"
            f"Площадки: {destinations}\n"
            f"Дата: {pretty_time(post.get('scheduled_at'), tz_name)} ({tz_name})\n\n"
            f"Описание:\n{caption or 'Без описания'}\n\n"
            "Бот отправит запись из очереди в выбранное время. "
            "Для YouTube первая строка описания станет заголовком."
        )
        unavailable = [PLATFORMS[p] for p in post.get("platforms", []) if not publishers[p].enabled]
        if unavailable:
            text += "\nНе подключены: " + ", ".join(unavailable) + ". На них публикации не будет."
        if post.get("media_path") and "telegram" in post.get("platforms", []) and len(post.get("caption") or "") > 1024:
            text += "\nПодпись к видео в Telegram превышает 1024 символа. Сократи её перед отправкой."
        vk = publishers["vk"]
        if post.get("media_path") and "vk" in post.get("platforms", []) and vk.enabled and not getattr(vk, "supports_video", True):
            text += "\nДля видео VK нужен пользовательский токен с правами wall и video."
        if "telegram" in post.get("platforms", []) and publishers["telegram"].enabled:
            text += f"\nКанал Telegram: {publishers['telegram'].channel_id}"
        if "vk" in post.get("platforms", []) and publishers["vk"].enabled:
            text += f"\nСообщество VK: {publishers['vk'].group_id}"
        if "facebook" in post.get("platforms", []) and publishers["facebook"].enabled:
            text += f"\nСтраница Facebook: {publishers['facebook'].name}"
        for target in post.get("targets", []):
            text += f"\n{PLATFORMS.get(target['platform'], target['platform'])}: {STATUSES.get(target['status'], target['status'])}"
            if target.get("url"):
                text += f"\n{target['url']}"
            if target.get("error"):
                text += f"\n{str(target['error'])[:200]}"
        rows = []
        if post["status"] in EDITABLE:
            rows = [[("Описание", f"p:caption:{post['id']}"), ("Дата", f"p:time:{post['id']}")],
                    [("Площадки", f"p:platforms:{post['id']}"), ("Отменить", f"p:cancel:{post['id']}")]]
        await message.answer(text[:4096], parse_mode=None, reply_markup=buttons(rows) if rows else None)

    def duplicate_signature(matches):
        return sorted([str(m["post_id"]) + ":" + m["platform"] + ":" + m["status"] for m in matches])

    async def warn_duplicates(message: Message, post: dict, matches: list[dict]):
        nonce = uuid4().hex[:12]
        store.set_state(post["owner_id"], "duplicate", post["id"],
                        data={"nonce": nonce, "matches": duplicate_signature(matches)})
        lines = ["⚠️ Найдено такое же видео. Запись пока остаётся черновиком."]
        for match in matches[:8]:
            label = STATUSES.get(match["status"], match["status"])
            lines.append(f"{PLATFORMS[match['platform']]} · №{match['post_id']} · {label}")
            if match.get("url"):
                lines.append(match["url"])
        if len(matches) > 8:
            lines.append(f"Ещё совпадений: {len(matches) - 8}.")
        lines.append("Можно пропустить совпавшие площадки или разрешить повтор.")
        await message.answer("\n".join(lines), parse_mode=None, reply_markup=buttons([
            [("Пропустить совпавшие площадки", f"p:dup_skip:{post['id']}:{nonce}")],
            [("Разрешить повтор", f"p:dup_allow:{post['id']}:{nonce}")],
            [("Отменить запись", f"p:cancel:{post['id']}")],
        ]))

    async def queue_post(message: Message, post: dict, allow_duplicates=()):
        owner_id = post["owner_id"]
        unavailable = [PLATFORMS[p] for p in post.get("platforms", []) if not publishers[p].enabled]
        if unavailable:
            await message.answer("Черновик сохранён. Не подключены: " + ", ".join(unavailable) +
                                 ". Подключите площадки или измените выбор в /queue.")
            return
        if post.get("media_path") and "vk" in post.get("platforms", []) and not getattr(publishers["vk"], "supports_video", True):
            store.clear_state(owner_id)
            await message.answer("Черновик сохранён. Для видео VK нужен пользовательский ключ с правами video и wall. "
                                 "Ключ сообщества подходит только для текстового сценария. "
                                 "Для текста используй /text, видео можно отправить на другие площадки через /queue.")
            return
        try:
            success = await asyncio.to_thread(store.schedule, post["id"], owner_id,
                                              post.get("platforms", []), allow_duplicates)
        except DuplicatePostError as exc:
            await warn_duplicates(message, post, exc.matches)
            return
        except ValueError as exc:
            await message.answer(str(exc) + ". Измените данные в /queue.")
            return
        if not success:
            await message.answer("Задание уже изменилось. Обновите /queue.")
            return
        store.clear_state(owner_id)
        await message.answer(f"Публикация №{post['id']} сразу добавлена в очередь на "
                             f"{pretty_time(post.get('scheduled_at'), post.get('timezone') or settings.timezone)}. "
                             "/queue — статус.")

    async def begin(message: Message):
        previous = store.get_state(message.from_user.id)
        if previous and previous.get("post_id"):
            await message.answer(f"Предыдущий черновик №{previous['post_id']} сохранён в очереди.")
        store.set_state(message.from_user.id, "media")
        await message.answer("Пришлите одно видео или видеофайл. Описание можно добавить подписью или следующим сообщением.", reply_markup=main_menu())

    async def listings(message: Message, history: bool, page: int = 0, owner_id: int | None = None):
        posts = store.list_posts(owner_id or message.from_user.id, history=history, limit=21, offset=page * 20)
        if not posts:
            await message.answer("История пока пустая." if history else "Очередь пустая. Пришлите видео или нажмите «Новая публикация».")
            return
        rows = []
        lines = ["Последние публикации:" if history else "Очередь и черновики:"]
        for post in posts[:20]:
            label = (post.get("caption") or post.get("file_name") or "Видео").replace("\n", " ")[:35]
            tz_name = post.get("timezone") or settings.timezone
            lines.append(f"№{post['id']} · {STATUSES.get(post['status'], post['status'])}\n{pretty_time(post.get('scheduled_at'), tz_name)} · {label}")
            rows.append([(f"Открыть №{post['id']}", f"p:view:{post['id']}")])
        kind = "history" if history else "queue"
        navigation = []
        if page:
            navigation.append(("← Назад", f"list:{kind}:{page - 1}"))
        if len(posts) > 20:
            navigation.append(("Далее →", f"list:{kind}:{page + 1}"))
        if navigation:
            rows.append(navigation)
        await message.answer("\n\n".join(lines)[:4096], parse_mode=None, reply_markup=buttons(rows))

    async def render_queue(message: Message, text: str, rows, edit: bool):
        markup = buttons(rows)
        if edit:
            try:
                await message.edit_text(text, parse_mode=None, reply_markup=markup)
                return
            except TelegramBadRequest as exc:
                if "message is not modified" in str(exc).lower():
                    return
        await message.answer(text, parse_mode=None, reply_markup=markup)

    async def queue_menu(message: Message, owner_id: int, edit: bool = False):
        counts = store.queue_counts(owner_id)
        rows = [[(f"{PLATFORM_ICONS[key]} {label} · {counts[key]}", f"q:open:{key}:0")]
                for key, label in PLATFORMS.items()]
        rows.append([(f"📚 Все записи · {counts['all']}", "q:open:all:0")])
        rows.append([(f"📁 Без площадки · {counts['unassigned']}", "q:open:unassigned:0")])
        await render_queue(message, "📅 Очередь публикаций\n\nВыбери соцсеть. Рядом с названием указано число записей в очереди.", rows, edit)

    async def queue_platform(message: Message, owner_id: int, platform: str, page: int, edit: bool = False):
        size = 8
        posts = store.list_posts(owner_id, limit=size + 1, offset=page * size, platform=platform)
        title = {"all": "Все записи", "unassigned": "Без площадки"}.get(platform, PLATFORMS.get(platform, platform))
        icon = PLATFORM_ICONS.get(platform, "📁" if platform == "unassigned" else "📚")
        lines = [f"{icon} Очередь · {title}  |  Страница {page + 1}"]
        rows = []
        for post in posts[:size]:
            target = next((t for t in post["targets"] if t["platform"] == platform), None)
            status = target["status"] if target and target["status"] != "pending" else post["status"]
            label = (post.get("caption") or post.get("file_name") or "Без названия").replace("\n", " ")[:80]
            when = pretty_time(post.get("scheduled_at"), post.get("timezone") or settings.timezone)
            lines.append(f"№{post['id']} · {STATUSES.get(status, status)}\n🕒 {when}\n{label}")
            rows.append([(f"Открыть №{post['id']}", f"p:view:{post['id']}")])
        if not posts:
            lines.append("Здесь пока нет записей.")
        nav = []
        if page:
            nav.append(("← Назад", f"q:open:{platform}:{page - 1}"))
        if len(posts) > size:
            nav.append(("Далее →", f"q:open:{platform}:{page + 1}"))
        if nav:
            rows.append(nav)
        rows.append([("↩ Выбрать соцсеть", "q:menu")])
        await render_queue(message, "\n\n".join(lines), rows, edit)

    @router.callback_query(F.data.startswith("q:"))
    async def queue_navigation(callback: CallbackQuery):
        parts = callback.data.split(":")
        if parts == ["q", "menu"]:
            await callback.answer()
            await queue_menu(callback.message, callback.from_user.id, edit=True)
            return
        if (len(parts) != 4 or parts[1] != "open" or parts[2] not in set(PLATFORMS) | {"all", "unassigned"}
                or not parts[3].isdigit() or len(parts[3]) > 6):
            await callback.answer("Некорректная страница.")
            return
        await callback.answer()
        await queue_platform(callback.message, callback.from_user.id, parts[2], int(parts[3]), edit=True)

    @router.callback_query(F.data.startswith("list:"))
    async def list_page(callback: CallbackQuery):
        parts = callback.data.split(":")
        if len(parts) != 3 or parts[1] not in {"queue", "history"} or not parts[2].isdigit():
            await callback.answer("Некорректная страница.")
            return
        await callback.answer()
        await listings(callback.message, parts[1] == "history", min(int(parts[2]), 100000), callback.from_user.id)

    @router.message(Command("start"))
    async def start(message: Message):
        await message.answer(
            "Я помогу подготовить публикации для Instagram, VK, MAX, YouTube, Telegram и Facebook.\n"
            "Пришлите видео → добавьте описание → выберите площадки и дату. Запись сразу попадёт в очередь.\n\n"
            "Для текстового поста в Telegram, VK или Facebook используй /text. Подключения видны в /settings.\n"
            f"Часовой пояс: {settings.timezone}.\n/help — помощь.", reply_markup=main_menu())
        state = store.get_state(message.from_user.id)
        if state and state.get("post_id"):
            post = store.get_post(state["post_id"], message.from_user.id)
            if post:
                await show_preview(message, post, with_video=False)

    @router.message(Command("new"))
    @router.message(F.text == "➕ Новая публикация")
    async def new(message: Message):
        await begin(message)

    @router.message(Command("text"))
    async def new_text(message: Message):
        store.set_state(message.from_user.id, "text_input")
        await message.answer("Пришли текст поста для Telegram, VK или Facebook.")

    @router.message(Command("queue"))
    @router.message(F.text == "📅 Очередь")
    async def queue(message: Message):
        await queue_menu(message, message.from_user.id)

    @router.message(Command("history"))
    @router.message(F.text == "📚 История")
    async def history(message: Message):
        await listings(message, history=True)

    @router.message(Command("settings"))
    @router.message(F.text == "⚙️ Настройки")
    async def configuration(message: Message):
        await message.answer(
            f"Часовой пояс: {settings.timezone}\n"
            f"Максимальный размер видео: {settings.max_video_mb} МБ\n"
            f"Приём больших файлов: {'локальный Bot API' if settings.local_bot_api_url else 'облачный Bot API, скачивание до 20 МБ'}\n"
            + "\n".join(f"{label}: {'настроен' if publishers[key].enabled else 'не подключён'}" for key, label in PLATFORMS.items()) + "\n\n"
            "Часовой пояс и размер меняются владельцем в локальных настройках приложения.")

    @router.message(Command("help"))
    async def help_message(message: Message):
        await message.answer(
            "/new — публикация с видео\n/text — текстовый пост в Telegram, VK или Facebook\n/queue — очередь и черновики\n/history — история\n"
            "/settings — настройки и подключения\n/cancel — выйти из текущего ввода\n\n"
            "Дата: 30.12.2026 12:00 или завтра 12:00. Время считается в часовом поясе из настроек.\n"
            "После ввода даты запись сразу добавляется в очередь. Можно поменять описание, дату и площадки.\n"
            "Без подключённых MCP публикация не произойдёт. При локальном запуске компьютер должен быть включён и подключён к интернету.")

    @router.message(Command("cancel"))
    async def exit_input(message: Message):
        store.clear_state(message.from_user.id)
        await message.answer("Ввод завершён. Черновики сохранены; отменить само задание можно в очереди.", reply_markup=main_menu())

    @router.message(F.video | F.document)
    async def receive_media(message: Message):
        media = message.video or message.document
        mime = media.mime_type or ""
        if not message.video and not mime.startswith("video/"):
            await message.answer("Пришлите видео или файл с типом video/*. Другие документы не принимаются.")
            return
        if message.media_group_id:
            await message.answer("Пока принимается одно видео на публикацию. Отправьте ролик отдельно от альбома.")
            return
        caption = message.caption or ""
        if len(caption) > CAPTION_LIMIT:
            await message.answer(f"Описание должно быть не длиннее {CAPTION_LIMIT} символов. Отправьте видео с более короткой подписью.")
            return
        size = media.file_size
        max_bytes = settings.max_video_mb * 1024 * 1024
        if not size or size > max_bytes:
            await message.answer(f"Не удалось определить размер или файл больше {settings.max_video_mb} МБ. Отправьте меньший ролик.")
            return
        if not settings.local_bot_api_url and size > 20 * 1024 * 1024:
            await message.answer("Облачный Telegram Bot API не позволяет скачать файл больше 20 МБ. Нужен локальный Bot API сервер; пока отправьте меньший ролик.")
            return
        directory = Path(settings.media_dir)
        directory.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(directory).free < size + 50 * 1024 * 1024:
            await message.answer("Недостаточно места на диске для видео. Освободите место и повторите отправку.")
            return
        suffix = {"video/quicktime": ".mov", "video/webm": ".webm", "video/x-matroska": ".mkv"}.get(mime, ".mp4")
        path = directory / f"{uuid4().hex}{suffix}"
        notice = await message.answer("Получаю видео…")
        try:
            await message.bot.download(media.file_id, destination=path)
            actual_size = path.stat().st_size
            if not actual_size or actual_size > max_bytes:
                raise ValueError("invalid media size")
        except asyncio.CancelledError:
            path.unlink(missing_ok=True)
            raise
        except Exception:
            path.unlink(missing_ok=True)
            await notice.edit_text("Не удалось получить видео. Проверьте соединение и настройки Bot API, затем отправьте файл ещё раз.")
            return
        post_id = store.create_post(
            message.from_user.id, message.chat.id, media.file_id, str(path.resolve()),
            getattr(media, "file_name", None) or f"Видео{suffix}", caption,
        )
        store.update_post(post_id, message.from_user.id, timezone=settings.timezone)
        store.set_state(message.from_user.id, "caption", post_id)
        rows = [[("Использовать подпись" if caption else "Без описания", f"p:caption_done:{post_id}")],
                [("Отменить", f"p:cancel:{post_id}")]]
        await notice.edit_text(f"Видео сохранено. Публикация №{post_id}.")
        await message.answer("Напишите описание отдельным сообщением или нажмите кнопку ниже.", reply_markup=buttons(rows))

    @router.callback_query(F.data.startswith("p:"))
    async def publication_action(callback: CallbackQuery):
        parts = callback.data.split(":")
        if len(parts) < 3 or not parts[2].isdigit():
            await callback.answer("Некорректная кнопка.")
            return
        action, post_id = parts[1], int(parts[2])
        post = store.get_post(post_id, callback.from_user.id)
        if not post:
            await callback.answer("Публикация не найдена.", show_alert=True)
            return
        message = callback.message
        if action == "view":
            await callback.answer()
            await show_preview(message, post)
            return
        if post["status"] not in EDITABLE:
            await callback.answer("Это задание уже нельзя изменить. Откройте его актуальный статус в очереди.", show_alert=True)
            return
        await callback.answer()
        owner_id = callback.from_user.id
        if action == "cancel":
            await message.answer(f"Отменить публикацию №{post_id}?", reply_markup=buttons([
                [("Да, отменить", f"p:cancel_yes:{post_id}"), ("Оставить", f"p:view:{post_id}")]
            ]))
        elif action == "cancel_yes":
            if store.cancel(post_id, owner_id):
                state = store.get_state(owner_id)
                if state and state.get("post_id") == post_id:
                    store.clear_state(owner_id)
                await message.answer(f"Публикация №{post_id} отменена.")
            else:
                await message.answer("Задание уже обрабатывается. Обновите очередь.")
        elif action == "caption":
            if not store.update_post(post_id, owner_id, caption=post.get("caption", "")):
                await message.answer("Не удалось начать изменение. Обновите очередь.")
                return
            store.set_state(owner_id, "edit_caption", post_id)
            await message.answer("Пришлите новое описание. Отправьте «-», чтобы оставить без описания. После ввода запись вернётся в очередь.")
        elif action in {"platforms", "toggle"}:
            selected = post.get("platforms", []).copy()
            if action == "toggle" and len(parts) == 4 and parts[3] in PLATFORMS:
                key = parts[3]
                selected.remove(key) if key in selected else selected.append(key)
            if not store.update_post(post_id, owner_id, platforms=selected):
                await message.answer("Не удалось изменить площадки. Обновите очередь.")
                return
            store.set_state(owner_id, "platforms", post_id)
            await show_platforms(message, store.get_post(post_id, owner_id))
        elif action in {"caption_done", "platforms_done"}:
            if action == "caption_done":
                store.set_state(owner_id, "platforms", post_id)
                await show_platforms(message, post)
                return
            if not post.get("platforms"):
                await message.answer("Выберите хотя бы одну площадку.")
                return
            if post.get("scheduled_at"):
                await queue_post(message, post)
            else:
                store.set_state(owner_id, "time", post_id)
                await message.answer(f"Когда публиковать? Например: завтра 12:00 или 30.12.2026 12:00. Часовой пояс: {post.get('timezone') or settings.timezone}.")
        elif action == "time":
            if not store.update_post(post_id, owner_id, timezone=post.get("timezone") or settings.timezone):
                await message.answer("Не удалось начать изменение. Обновите очередь.")
                return
            store.set_state(owner_id, "time", post_id)
            await message.answer(f"Введите новую дату: завтра 12:00 или 30.12.2026 12:00 ({post.get('timezone') or settings.timezone}). После ввода запись вернётся в очередь.")
        elif action in {"dup_skip", "dup_allow"}:
            state = store.get_state(owner_id)
            if (len(parts) != 4 or not state or state["step"] != "duplicate"
                    or state["post_id"] != post_id or state["data"].get("nonce") != parts[3]):
                await message.answer("Эта кнопка устарела. Откройте запись в /queue.")
                return
            try:
                matches = await asyncio.to_thread(store.find_duplicates, post_id, owner_id, post["platforms"])
            except (OSError, ValueError):
                await message.answer("Не удалось проверить видео. Проверьте файл и откройте /queue.")
                return
            if duplicate_signature(matches) != state["data"].get("matches"):
                if matches:
                    await warn_duplicates(message, post, matches)
                else:
                    store.clear_state(owner_id)
                    await message.answer("Совпадения изменились. Откройте запись в /queue.")
                return
            duplicates = {m["platform"] for m in matches}
            if action == "dup_skip":
                remaining = [p for p in post["platforms"] if p not in duplicates]
                if not remaining:
                    store.clear_state(owner_id)
                    await message.answer("Все выбранные площадки уже содержат это видео. Черновик сохранён.")
                    return
                if not store.update_post(post_id, owner_id, platforms=remaining):
                    await message.answer("Задание изменилось. Обновите /queue.")
                    return
                await queue_post(message, store.get_post(post_id, owner_id))
            else:
                await queue_post(message, post, allow_duplicates=duplicates)
        elif action == "confirm":
            await message.answer("Эта кнопка устарела. Откройте запись в /queue и укажите дату заново.")

    @router.message(F.text)
    async def receive_text(message: Message):
        owner_id = message.from_user.id
        state = store.get_state(owner_id)
        if state and state["step"] == "text_input":
            if not message.text.strip() or len(message.text) > 4096:
                await message.answer("Пришли текст длиной до 4096 символов.")
                return
            post_id = store.create_post(owner_id, message.chat.id, "", "", "", message.text)
            store.update_post(post_id, owner_id, platforms=["telegram"], timezone=settings.timezone)
            store.set_state(owner_id, "platforms", post_id)
            await show_platforms(message, store.get_post(post_id, owner_id))
            return
        if not state or not state.get("post_id"):
            await message.answer("Пришлите видео для новой публикации или откройте /queue.", reply_markup=main_menu())
            return
        post = store.get_post(state["post_id"], owner_id)
        if not post or post["status"] not in EDITABLE:
            store.clear_state(owner_id)
            await message.answer("Этот ввод больше не актуален. Откройте /queue.")
            return
        step = state["step"]
        if step in {"caption", "edit_caption"}:
            text = "" if message.text.strip() == "-" else message.text
            if len(text) > CAPTION_LIMIT:
                await message.answer(f"Сократите описание до {CAPTION_LIMIT} символов.")
                return
            if not store.update_post(post["id"], owner_id, caption=text):
                await message.answer("Задание уже изменилось. Обновите очередь.")
                return
            post = store.get_post(post["id"], owner_id)
            if step == "edit_caption":
                if post.get("scheduled_at") and post.get("platforms"):
                    await queue_post(message, post)
                else:
                    store.clear_state(owner_id)
                    await show_preview(message, post)
            else:
                store.set_state(owner_id, "platforms", post["id"])
                await show_platforms(message, post)
        elif step == "time":
            try:
                scheduled = parse_schedule(message.text, post.get("timezone") or settings.timezone)
            except ValueError as exc:
                await message.answer(str(exc))
                return
            if not store.update_post(post["id"], owner_id, scheduled_at=scheduled):
                await message.answer("Задание уже изменилось. Обновите очередь.")
                return
            await queue_post(message, store.get_post(post["id"], owner_id))
        else:
            await message.answer("Выберите площадки кнопками выше или откройте /queue.")

    @router.message()
    async def unsupported(message: Message):
        await message.answer("Поддерживаются видео, видеофайлы и текст описания. /help — инструкция.")

    return router
