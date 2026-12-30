import argparse
import asyncio
from contextlib import contextmanager, suppress
import logging
from pathlib import Path
import sys

from .config import load_settings
from .publishing import build_publishers, PLATFORMS
from .storage import Store


@contextmanager
def instance_lock(path: Path):
    """Один процесс владеет очередью; lock освобождается ОС даже после сбоя."""
    handle = path.open("a+b")
    try:
        handle.seek(0)
        handle.write(b"0")
        handle.flush()
        handle.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("Бот с этой базой уже запущен. Сначала остановите другой экземпляр.") from None
        yield
    finally:
        handle.close()


async def serve(settings, store):
    from aiogram import Bot, Dispatcher
    from aiogram.client.session.aiohttp import AiohttpSession
    from aiogram.client.telegram import TelegramAPIServer
    from aiogram.types import BotCommand
    from .handlers import build_router
    from .worker import run_worker

    session = None
    if settings.local_bot_api_url:
        session = AiohttpSession(api=TelegramAPIServer.from_base(settings.local_bot_api_url, is_local=True))
    bot = Bot(settings.bot_token, session=session)
    dispatcher = Dispatcher()
    dispatcher.include_router(build_router(store, settings, bot))
    recovered = store.recover_interrupted()
    if recovered:
        logging.warning("Прерванные задания требуют ручной проверки в истории.")
    worker = None
    try:
        # Не сбрасываем накопившиеся команды при обычном перезапуске.
        await bot.delete_webhook(drop_pending_updates=False)
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in [
            ("start", "Главное меню"), ("new", "Новая публикация"), ("text", "Текстовый пост Telegram"), ("queue", "Очередь и черновики"),
            ("history", "Результаты публикаций"), ("settings", "Время и подключения"),
            ("cancel", "Выйти из редактирования"), ("help", "Помощь"),
        ]])
        worker = asyncio.create_task(run_worker(store, build_publishers(bot), bot.send_message), name="publishing-worker")
        print("Бот запущен. Остановка: Ctrl+C. Подключения доступны в /settings.", flush=True)
        await dispatcher.start_polling(bot, close_bot_session=False, handle_signals=True)
    finally:
        if worker:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
        await bot.session.close()


def main():
    parser = argparse.ArgumentParser(description="Локальный Telegram-бот публикаций MediaPult")
    parser.add_argument("--check", action="store_true", help="Проверить настройки и базу без подключения к Telegram")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # Не выводим HTTP URL: в Bot API они содержат секретный токен.
    logging.getLogger("aiohttp").setLevel(logging.CRITICAL)
    logging.getLogger("aiogram").setLevel(logging.CRITICAL)
    try:
        settings = load_settings()
        if not args.check:
            settings.validate_live()
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        store = Store(settings.database_path)
        store.init()
        if args.check:
            print("Локальная проверка пройдена: настройки, часовой пояс, SQLite, папка видео.")
            print(f"Часовой пояс: {settings.timezone}. Доступ разрешён для {len(settings.allowed_user_ids)} ID.")
            publishers = build_publishers()
            print("Площадки: " + ", ".join(f"{label} ({'настроено' if publishers[key].enabled else 'не подключено'})" for key, label in PLATFORMS.items()))
            print("Telegram и площадки не вызывались. Для запуска заполните .env и уберите --check.")
            return
        with instance_lock(settings.data_dir / "bot.lock"):
            asyncio.run(serve(settings, store))
    except (ValueError, OSError) as exc:
        # Сообщения ValueError создаём сами; сетевые исключения сюда не печатаем.
        if isinstance(exc, ValueError):
            print(f"Ошибка настройки: {exc}", file=sys.stderr)
        else:
            print("Не удалось открыть локальные файлы. Проверьте доступ и свободное место.", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print("Бот остановлен. Очередь сохранена.")
    except Exception:
        print("Запуск прерван. Проверьте соединение, BOT_TOKEN и доступность Bot API. Секреты в журнал не выводятся.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
