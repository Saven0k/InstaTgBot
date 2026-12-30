"""Публикация на стене VK через официальный API. По умолчанию выключена."""

import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp

from .publishing import PublishResult

API = "https://api.vk.com/method/"
API_VERSION = "5.199"
MAX_RESPONSE = 1024 * 1024


class VkError(Exception):
    """Безопасное сообщение без токена и ответа сервера."""


class VkRejected(VkError):
    def __init__(self, code):
        super().__init__("VK отклонил запрос")
        self.code = code


def allowed_upload_url(url):
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        return (parsed.scheme == "https" and not parsed.username and not parsed.password
                and parsed.port in (None, 443)
                and any(host == domain or host.endswith("." + domain)
                        for domain in ("vk.com", "vk.ru")))
    except (TypeError, ValueError):
        return False


async def read_json(response):
    if response.status != 200:
        raise VkError("Некорректный ответ VK")
    chunks = bytearray()
    async for chunk in response.content.iter_chunked(65536):
        chunks.extend(chunk)
        if len(chunks) > MAX_RESPONSE:
            raise VkError("Слишком большой ответ VK")
    import json
    result = json.loads(chunks)
    if not isinstance(result, dict):
        raise VkError("Некорректный ответ VK")
    return result


class VkWallPublisher:
    def __init__(self, token=None, group_id=None, community_token=None):
        self._token = token
        self._community_token = community_token
        self.group_id = group_id
        self.enabled = bool((token or community_token) and isinstance(group_id, int) and group_id > 0)
        self.supports_video = bool(token)

    @classmethod
    def from_environment(cls):
        if os.getenv("VK_PUBLISH_ENABLED", "").lower() != "true":
            return cls()
        token = os.getenv("VK_USER_TOKEN", "").strip()
        try:
            group_id = int(os.getenv("VK_GROUP_ID", ""))
        except ValueError:
            return cls()
        return cls(token, group_id, os.getenv("VK_COMMUNITY_TOKEN", "").strip())

    async def _api(self, session, method, params):
        body = {**params, "access_token": self._token, "v": API_VERSION}
        async with session.post(API + method, data=body, allow_redirects=False) as response:
            data = await read_json(response)
        if "error" in data:
            raise VkRejected(data["error"].get("error_code"))
        if "response" not in data:
            raise VkError("Некорректный ответ VK")
        return data["response"]

    async def _upload(self, session, url, path):
        if not allowed_upload_url(url):
            raise VkError("Неизвестный адрес загрузки VK")
        with path.open("rb") as video:
            form = aiohttp.FormData()
            form.add_field("video_file", video, filename=path.name, content_type="application/octet-stream")
            async with session.post(url, data=form, allow_redirects=False) as response:
                return await read_json(response)

    async def publish(self, post, platform):
        if platform != "vk" or not self.enabled:
            return PublishResult("blocked", error="VK не настроен.")
        caption = (post.get("caption") or "").strip()
        raw_path = post.get("media_path")
        path = Path(raw_path) if raw_path else None
        if path is not None and not self.supports_video:
            return PublishResult("blocked", error="Для видео на стене VK нужен пользовательский токен с video и wall. Токен сообщества настроен только для текста.")
        if path is None and self._community_token:
            from .vk_mcp import post_text
            return await post_text(self._community_token, self.group_id, post)
        if path is not None and (not path.is_file() or path.stat().st_size == 0):
            return PublishResult("failed", error="Видеофайл отсутствует или пуст.")
        if path is None and not caption:
            return PublishResult("failed", error="Добавьте текст или видео.")
        timeout = aiohttp.ClientTimeout(total=7200, connect=30, sock_read=300)
        started = False
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                attachment = None
                if path is not None:
                    title = next((line.strip() for line in caption.splitlines() if line.strip()), path.stem)[:100]
                    started = True
                    try:
                        saved = await self._api(session, "video.save", {
                            "group_id": str(self.group_id), "name": title,
                            "description": caption, "wallpost": "0",
                        })
                    except VkRejected as exc:
                        return PublishResult("failed", error=f"VK отклонил video.save (код {exc.code}). Проверьте права пользовательского токена.")
                    owner_id = int(saved["owner_id"])
                    video_id = int(saved["video_id"])
                    if owner_id != -self.group_id or video_id <= 0 or not allowed_upload_url(saved.get("upload_url")):
                        raise VkError("VK вернул неожиданные данные видео")
                    uploaded = await self._upload(session, saved["upload_url"], path)
                    uploaded = uploaded.get("response", uploaded)
                    if uploaded.get("error") or int(uploaded.get("video_id", 0)) != video_id:
                        raise VkError("Не удалось подтвердить загрузку видео")
                    attachment = f"video{owner_id}_{video_id}"
                params = {"owner_id": str(-self.group_id), "from_group": "1", "message": caption}
                if attachment:
                    params["attachments"] = attachment
                started = True
                response = await self._api(session, "wall.post", params)
                post_id = int(response["post_id"])
                if post_id <= 0:
                    raise VkError("VK не вернул ID поста")
                return PublishResult("published", url=f"https://vk.com/wall-{self.group_id}_{post_id}")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, TypeError, KeyError, VkError):
            if started:
                return PublishResult("unknown", error="Проверьте стену и видео сообщества VK перед повтором. Результат операции не подтверждён.")
            return PublishResult("blocked", error="Не удалось начать запрос к VK.")
