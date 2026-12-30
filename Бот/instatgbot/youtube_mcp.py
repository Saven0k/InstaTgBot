"""Локальный stdio MCP-клиент для закреплённой версии youtube-mcp-cli."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import shutil

from .publishing import PublishResult


class McpError(Exception):
    """Ошибка без вывода ответов сервера и секретов в журнал."""


class StdioMcp:
    def __init__(self, process):
        self.process = process
        self.next_id = 0

    async def send(self, payload):
        self.process.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
        await self.process.stdin.drain()

    async def request(self, method, params):
        self.next_id += 1
        request_id = self.next_id
        await self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        async with asyncio.timeout(90):
            while True:
                line = await self.process.stdout.readline()
                if not line:
                    raise McpError("MCP завершился")
                message = json.loads(line)
                if message.get("id") != request_id:
                    continue
                if "error" in message or "result" not in message:
                    raise McpError("Ошибка MCP")
                return message["result"]

    async def initialize(self):
        await self.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "MediaPultBot", "version": "1.0"},
        })
        await self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    async def call(self, name, arguments):
        result = await self.request("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise McpError("Инструмент MCP вернул ошибку")
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        for item in result.get("content", []):
            if item.get("type") == "text":
                value = json.loads(item["text"])
                if isinstance(value, dict):
                    return value
        raise McpError("Неизвестный ответ MCP")


@asynccontextmanager
async def open_mcp(node, entry, env=None):
    process = await asyncio.create_subprocess_exec(
        node, str(entry), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=8 * 1024 * 1024, env=env,
    )
    try:
        client = StdioMcp(process)
        await client.initialize()
        yield client
    finally:
        if process.stdin:
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 3)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()


class YouTubePublisher:
    def __init__(self, node=None, entry=None, made_for_kids=None, account=None):
        self.node = node
        self.entry = Path(entry).resolve() if entry else None
        self.made_for_kids = made_for_kids
        self.account = account
        self.enabled = bool(node and self.entry and self.entry.is_file() and made_for_kids is not None)

    @classmethod
    def from_environment(cls):
        if os.getenv("YOUTUBE_MCP_ENABLED", "").lower() != "true":
            return cls()
        kids = os.getenv("YOUTUBE_MADE_FOR_KIDS", "").strip().lower()
        if kids not in {"true", "false"}:
            return cls()
        node = shutil.which(os.getenv("YOUTUBE_NODE", "node"))
        entry = os.getenv("YOUTUBE_MCP_ENTRY", "").strip()
        home = Path(os.getenv("YOUTUBE_MCP_HOME", ""))
        if not entry or not Path(entry).is_absolute() or not home.is_absolute() or not home.is_dir():
            return cls()
        return cls(node, entry, kids == "true", os.getenv("YOUTUBE_ACCOUNT", "").strip() or None)

    async def publish(self, post, platform):
        if not self.enabled or platform != "youtube":
            return PublishResult("blocked", error="YouTube MCP не настроен.")
        path = Path(post["media_path"]).resolve()
        if not path.is_file():
            return PublishResult("failed", error="Видеофайл отсутствует.")
        caption = post.get("caption", "").strip()
        title = next((line.strip() for line in caption.splitlines() if line.strip()), "")
        title = re.sub(r"[<>]", "", title)[:100].strip()
        if not title:
            return PublishResult("failed", error="Укажите заголовок видео в первой строке описания.")
        description = re.sub(r"[<>]", "", caption)
        if len(description.encode("utf-8")) > 5000:
            return PublishResult("failed", error="Описание YouTube превышает 5000 байт.")
        args = {
            "video_path": str(path), "title": title, "description": description,
            "made_for_kids": self.made_for_kids, "privacy_status": "public",
            "confirm": True, "wait_seconds": 0,
        }
        if self.account:
            args["account"] = self.account
        started = False
        try:
            async with open_mcp(self.node, self.entry) as client:
                tools = await client.request("tools/list", {})
                names = {tool["name"] for tool in tools.get("tools", [])}
                if not {"upload_video", "upload_video_status", "get_my_channel"} <= names:
                    return PublishResult("blocked", error="В установленном MCP отсутствует загрузка видео.")
                channel = await client.request("tools/call", {
                    "name": "get_my_channel",
                    "arguments": {"account": self.account} if self.account else {},
                })
                if channel.get("isError") or not channel.get("content"):
                    return PublishResult("blocked", error="Авторизация канала YouTube не подтверждена.")
                started = True
                response = await client.call("upload_video", args)
                # Job существует только в процессе MCP. Не закрываем его до окончания загрузки.
                deadline = asyncio.get_running_loop().time() + 6 * 3600
                while "job_id" in response and not response.get("done"):
                    if asyncio.get_running_loop().time() >= deadline:
                        raise McpError("Истекло время ожидания")
                    await asyncio.sleep(5)
                    response = await client.call("upload_video_status", {
                        "job_id": response["job_id"], "wait_seconds": 20,
                    })
                result = response.get("result", response)
                url = result.get("url")
                if not isinstance(url, str) or not re.fullmatch(r"https://youtu\.be/[A-Za-z0-9_-]+", url):
                    raise McpError("Не получен ID видео")
                if result.get("privacy_status") not in {None, "public"}:
                    return PublishResult("unknown", url=url, error="Проверьте видимость видео в YouTube Studio.")
                return PublishResult("published", url=url)
        except Exception:
            if started:
                return PublishResult("unknown", error="Проверьте YouTube Studio перед повтором: результат загрузки не подтверждён.")
            return PublishResult("blocked", error="Не удалось запустить YouTube MCP. Проверьте настройку.")
