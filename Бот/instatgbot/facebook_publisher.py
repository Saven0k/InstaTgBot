"""Публикация на Facebook Page через официальный Graph API."""
import json
import os
import re
from pathlib import Path

import aiohttp

from .publishing import PublishResult

MAX_RESPONSE = 1024 * 1024


class FacebookPublisher:
    def __init__(self, page_id="", token="", version="v27.0", requested=False):
        self.page_id = page_id
        self._token = token
        self.version = version
        self.enabled = bool(requested and re.fullmatch(r"[0-9]+", page_id)
                            and token and re.fullmatch(r"v[0-9]+\.[0-9]+", version))

    @classmethod
    def from_environment(cls):
        return cls(os.getenv("FACEBOOK_PAGE_ID", "").strip(),
                   os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip(),
                   os.getenv("FACEBOOK_GRAPH_VERSION", "v27.0").strip(),
                   os.getenv("FACEBOOK_PUBLISH_ENABLED", "").lower() == "true")

    async def publish(self, post: dict, platform: str) -> PublishResult:
        if not self.enabled or platform != "facebook":
            return PublishResult("blocked", error="Facebook не подключён.")
        caption = post.get("caption") or ""
        path = Path(post["media_path"]) if post.get("media_path") else None
        if path and not path.is_file():
            return PublishResult("failed", error="Видеофайл отсутствует.")
        if not path and not caption.strip():
            return PublishResult("failed", error="Пустая публикация.")
        host = "graph-video.facebook.com" if path else "graph.facebook.com"
        endpoint = "videos" if path else "feed"
        url = f"https://{host}/{self.version}/{self.page_id}/{endpoint}"
        try:
            timeout = aiohttp.ClientTimeout(total=1800, connect=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                headers = {"Authorization": f"Bearer {self._token}"}
                if path:
                    with path.open("rb") as media:
                        data = aiohttp.FormData()
                        data.add_field("description", caption)
                        data.add_field("source", media, filename=path.name, content_type="video/mp4")
                        return await self._send(session, url, headers, data)
                return await self._send(session, url, headers, {"message": caption})
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
            return PublishResult("unknown", error="Не удалось подтвердить результат Facebook. Проверьте страницу перед повтором.")

    async def _send(self, session, url, headers, data):
        async with session.post(url, headers=headers, data=data, allow_redirects=False) as response:
            if 400 <= response.status < 500 and response.status != 429:
                return PublishResult("failed", error=f"Facebook отклонил запрос (HTTP {response.status}). Проверьте права и настройки.")
            if response.status >= 300:
                return PublishResult("unknown", error="Facebook не подтвердил публикацию. Проверьте страницу перед повтором.")
            body = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                body.extend(chunk)
                if len(body) > MAX_RESPONSE:
                    return PublishResult("unknown", error="Некорректный ответ Facebook. Проверьте страницу.")
            try:
                result = json.loads(body)
                item_id = str(result.get("id", ""))
            except (ValueError, AttributeError):
                item_id = ""
            if not re.fullmatch(r"[0-9]+(?:_[0-9]+)?", item_id):
                return PublishResult("unknown", error="Facebook не вернул ID. Проверьте страницу перед повтором.")
            return PublishResult("published", url=f"https://www.facebook.com/{item_id}")
