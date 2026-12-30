import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Awaitable, Callable

from .publishing import PLATFORMS, Publisher

log = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def process_one(store, publishers: dict[str, Publisher], notify: Callable[[int, str], Awaitable[None]]) -> bool:
    post = store.claim_due(utc_now())
    if not post:
        return False
    scheduled = datetime.fromisoformat(post["scheduled_at"])
    missed = (datetime.fromisoformat(utc_now()) - scheduled).total_seconds() > 900
    text_only = not post["media_path"] and bool(post.get("caption", "").strip())
    missing = not text_only and (not post["media_path"] or not Path(post["media_path"]).is_file())
    matches = []
    check_failed = False
    if not text_only and not missing:
        try:
            matches = await asyncio.to_thread(store.find_duplicates, post["id"], post["owner_id"],
                                              [t["platform"] for t in post["targets"]])
        except Exception:
            check_failed = True
    outcomes = []
    for target in post["targets"]:
        platform = target["platform"]
        if target["status"] == "published":
            outcomes.append("published")
            continue
        publisher = publishers.get(platform)
        if text_only and platform not in {"telegram", "vk", "facebook"}:
            status, url, error = "blocked", None, "Текстовый пост доступен только для Telegram, VK и Facebook."
        elif text_only and publisher and not getattr(publisher, "supports_text", True):
            status, url, error = "blocked", None, "VK Клипы требуют видео."
        elif missing:
            status, url, error = "failed", None, "Видеофайл отсутствует. Отправьте видео заново."
        elif missed:
            status, url, error = "blocked", None, "Время пропущено более чем на 15 минут. Выберите новое время и подтвердите."
        elif not publisher or not publisher.enabled:
            status, url, error = "blocked", None, "MCP ещё не подключён. Публикация не выполнялась."
        elif not target.get("approved"):
            status, url, error = "blocked", None, "Площадка не была подключена при подтверждении. Выберите новое время и подтвердите заново."
        elif check_failed:
            status, url, error = "blocked", None, "Не удалось проверить видео на дубли. Проверьте файл перед повтором."
        elif not target.get("duplicate_allowed") and any(
            m["platform"] == platform and (
                m["status"] in {"published", "unknown"} or
                (m["status"] in {"queued", "processing"} and
                 (m.get("scheduled_at") or "", m["post_id"]) < (post["scheduled_at"], post["id"]))
            ) for m in matches
        ):
            status, url, error = "blocked", None, "Найден дубль на этой площадке. Проверьте запись в /queue."
        else:
            try:
                result = await publisher.publish(post, platform)
                status, url, error = result.status, result.url, result.error
                if status not in {"published", "failed", "blocked", "unknown"}:
                    status, error = "unknown", "Адаптер вернул неизвестный результат. Проверьте площадку вручную."
            except Exception:
                # После начала внешнего вызова нельзя безопасно предполагать, что публикации не было.
                status, url, error = "unknown", None, "Не удалось подтвердить результат. Проверьте площадку вручную перед повтором."
                log.error("Неопределённый результат публикации: post=%s platform=%s", post["id"], platform)
        store.finish_target(post["id"], platform, status, error=error, url=url)
        outcomes.append(status)
    if outcomes and all(x == "published" for x in outcomes):
        status = "published"
    elif "unknown" in outcomes:
        status = "unknown"
    elif "failed" in outcomes:
        status = "failed"
    else:
        status = "blocked"
    store.finish_post(post["id"], status)
    lines = [f"Публикация №{post['id']}"]
    fresh = store.get_post(post["id"], post["owner_id"])
    labels = {"published": "Опубликовано", "blocked": "Заблокировано", "failed": "Ошибка", "unknown": "Нужна ручная проверка"}
    for target in fresh["targets"]:
        lines.append(f"{PLATFORMS.get(target['platform'], target['platform'])}: {labels.get(target['status'], target['status'])}")
        if target.get("url"):
            lines.append(target["url"])
        if target.get("error"):
            lines.append(target["error"])
    if status == "blocked":
        lines.append("Контент сохранён. Откройте /queue, проверьте причину и при необходимости измените запись.")
    if status == "unknown":
        lines.append("Автоматический повтор отключён, чтобы не создать дубликаты.")
    try:
        await notify(post["chat_id"], "\n".join(lines))
    except Exception:
        log.warning("Не удалось доставить уведомление для post=%s; результат сохранён в истории.", post["id"])
    return True


async def run_worker(store, publishers, notify, interval: float = 5) -> None:
    while True:
        try:
            while await process_one(store, publishers, notify):
                await asyncio.sleep(0)
        except Exception:
            log.error("Сбой обработки очереди. Состояние сохранено; обработчик продолжит проверку.")
        await asyncio.sleep(interval)
