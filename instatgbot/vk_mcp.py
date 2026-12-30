"""Вызов установленного VK MCP с токеном сообщества для текстовой стены."""

import hashlib
import os
from pathlib import Path
import shutil

from .publishing import PublishResult
from .youtube_mcp import open_mcp




async def post_text(token, group_id, post):
    node = shutil.which(os.getenv("VK_NODE", "node"))
    raw_entry = os.getenv("VK_MCP_ENTRY", "").strip()
    entry = Path(raw_entry) if raw_entry else None
    if not node or not entry or not entry.is_absolute() or not entry.is_file():
        return PublishResult("blocked", error="VK MCP или Node.js не установлен.")
    caption = (post.get("caption") or "").strip()
    if not caption:
        return PublishResult("failed", error="Добавь текст поста VK.")
    # MCP получает только нужный токен и системные переменные.
    env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "TEMP", "TMP", "USERPROFILE") if key in os.environ}
    env["VK_ACCESS_TOKEN"] = token
    guid = hashlib.sha256(f"{group_id}:{post.get('id')}:{post.get('scheduled_at')}:{caption}".encode()).hexdigest()[:32]
    started = False
    try:
        async with open_mcp(node, entry, env=env) as client:
            tools = await client.request("tools/list", {})
            if not any(t.get("name") == "vk_wall_post" for t in tools.get("tools", [])):
                return PublishResult("blocked", error="В VK MCP отсутствует vk_wall_post.")
            started = True
            result = await client.call("vk_wall_post", {"owner_id": -group_id, "from_group": True, "message": caption, "guid": guid})
            post_id = int(result["post_id"])
            if post_id <= 0:
                raise ValueError("invalid post id")
            return PublishResult("published", url=f"https://vk.com/wall-{group_id}_{post_id}")
    except Exception:
        if started:
            return PublishResult("unknown", error="Проверь стену VK перед повтором. Результат отправки MCP не подтверждён.")
        return PublishResult("blocked", error="Не удалось запустить VK MCP.")
