"""Read-only WeFlow MCP adapter. Each operation owns a temporary stdio session."""
from __future__ import annotations

import base64
from datetime import date, datetime, time, timedelta
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time as clock
import tomllib

from wechat_sync import SyncError, check_cancel, clean_message, match_groups

MAX_LINE = 16 * 1024 * 1024


def load_launch(settings):
    path = Path(settings["mcp_config"]).expanduser()
    try:
        text = path.read_text(encoding="utf-8-sig")
        config = tomllib.loads(text) if path.suffix.lower() == ".toml" else json.loads(text)
        servers = config.get("mcp_servers", {}) if path.suffix.lower() == ".toml" else config.get("mcpServers", {})
        server = servers[settings["mcp_server"]]
        command, args, env = server["command"], server.get("args", []), server.get("env", {})
        if (server.get("enabled") is False or server.get("disabled") is True or server.get("url")
                or not isinstance(command, str) or not command or "\0" in command
                or not isinstance(args, list) or any(not isinstance(x, str) or "\0" in x for x in args)
                or not isinstance(env, dict) or any(not isinstance(k, str) or not k or "=" in k or "\0" in k
                    or not isinstance(v, str) or "\0" in v for k, v in env.items())):
            raise ValueError()
        # Windows batch files invoke a shell even with shell=False. Use native runtimes.
        if os.name == "nt" and Path(command).suffix.lower() != ".exe":
            raise ValueError()
        return command, args, env
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise SyncError("无法读取 MCP 配置。请选择含 weflow 的 WorkBuddy mcp.json 或 Codex config.toml；启动程序须为原生 node.exe 等可执行文件。") from None


class StdioMCP:
    """Small JSON-RPC MCP client, using the protocol's newline stdio framing."""
    def __init__(self, settings, cancel=None, timeout=90):
        self.settings, self.cancel, self.timeout = settings, cancel, timeout
        self.process = None
        self.serial = 0
        self.inbox = queue.Queue(maxsize=16)
        self.closed = threading.Event()

    def __enter__(self):
        check_cancel(self.cancel)
        command, args, overrides = load_launch(self.settings)
        env = dict(os.environ)
        for key in ("PYTHONHOME", "PYTHONPATH", "NODE_OPTIONS", "NODE_PATH"):
            env.pop(key, None)
        env.update(overrides)
        try:
            self.process = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, env=env, shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.reader = threading.Thread(target=self._read, name="weflow-stdio", daemon=True)
            self.reader.start()
            result = self.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "desktop-todo", "version": "1.0"}})
            if not isinstance(result.get("capabilities"), dict) or "tools" not in result["capabilities"]:
                raise SyncError("MCP 服务未声明工具能力")
            self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            return self
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            while not self.closed.is_set():
                line = self.process.stdout.readline(MAX_LINE + 1)
                if not line or len(line) > MAX_LINE or not line.endswith(b"\n"):
                    break
                value = json.loads(line)
                while not self.closed.is_set():
                    try:
                        self.inbox.put(value, timeout=.1)
                        break
                    except queue.Full:
                        pass
        except (OSError, ValueError):
            pass
        finally:
            while not self.closed.is_set():
                try:
                    self.inbox.put(None, timeout=.1)
                    break
                except queue.Full:
                    pass

    def send(self, value):
        try:
            self.process.stdin.write((json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise SyncError("MCP 连接已中断，请检查 weflow 的启动配置和本机数据准备状态") from None

    def request(self, method, params):
        check_cancel(self.cancel)
        self.serial += 1
        identifier = self.serial
        self.send({"jsonrpc": "2.0", "id": identifier, "method": method, "params": params})
        deadline = clock.monotonic() + self.timeout
        while True:
            check_cancel(self.cancel)
            if clock.monotonic() >= deadline:
                raise SyncError("MCP 响应超时，请检查 weflow 的本机连接后重试")
            try:
                response = self.inbox.get(timeout=.1)
            except queue.Empty:
                continue
            if response is None or not isinstance(response, dict):
                raise SyncError("MCP 已退出或返回无效协议数据，请检查服务配置")
            if "method" in response:
                if "id" in response:
                    self.send({"jsonrpc": "2.0", "id": response["id"],
                        "error": {"code": -32601, "message": "Client method not supported"}})
                continue
            if response.get("id") != identifier:
                continue
            if "error" in response or not isinstance(response.get("result"), dict):
                raise SyncError("MCP 调用失败，请检查服务版本与工具兼容性")
            return response["result"]

    def tool(self, name, arguments):
        if name not in ("get_status", "find_chats", "read_messages"):
            raise SyncError("不允许的 MCP 操作")
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        data = result.get("structuredContent")
        if data is None:
            try:
                data = json.loads(next(x["text"] for x in result.get("content", []) if x.get("type") == "text"))
            except (ValueError, StopIteration, KeyError, TypeError):
                raise SyncError("MCP 未返回有效的 WeFlow JSON 数据") from None
        if not isinstance(data, dict):
            raise SyncError("MCP 返回结构无效")
        if result.get("isError") or data.get("success") is not True:
            code = (data.get("error") or {}).get("code", "UNKNOWN")
            code = code if isinstance(code, str) and re.fullmatch(r"[A-Z0-9_]{1,80}", code) else "UNKNOWN"
            raise SyncError(f"weflow 读取失败（{code}）。请在原 MCP 项目运行 weflow-mcp.cmd --ensure 检查本机账号、数据库与密钥，修复后重试。")
        if not isinstance(data.get("data"), dict):
            raise SyncError("MCP 数据字段无效")
        return data

    def close(self):
        self.closed.set()
        process = self.process
        if not process:
            return
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            # Stop this operation's Node/Python tree if graceful EOF did not work.
            if os.name == "nt":
                subprocess.run([str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/taskkill.exe"),
                    "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        if hasattr(self, "reader"):
            self.reader.join(timeout=1)

    def __exit__(self, *_):
        self.close()


def unpack_id(value, kind):
    try:
        if not isinstance(value, str) or not value.startswith("wf1_") or len(value) > 10000:
            raise ValueError()
        encoded = value[4:]
        result = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        if result["v"] != 1 or result["kind"] != kind:
            raise ValueError()
        return result
    except (ValueError, KeyError, TypeError):
        raise SyncError("weflow 返回的稳定 ID 无效，请检查 MCP 版本") from None


def next_page(result):
    coverage = result.get("coverage")
    if not isinstance(coverage, dict) or type(coverage.get("has_more")) is not bool:
        raise SyncError("MCP 缺少读取覆盖范围，无法确认分页完整性")
    cursor = coverage.get("next_cursor")
    if coverage["has_more"] and (not isinstance(cursor, str) or not cursor or len(cursor) > 1000):
        raise SyncError("MCP 分页游标无效")
    return cursor if coverage["has_more"] else None


def coverage_notes(result):
    notes = []
    if result.get("freshness", {}).get("mode") == "snapshot":
        notes.append("MCP 当前读取本机快照，可能不包含快照生成后的新消息")
    coverage = result.get("coverage") or {}
    if coverage.get("omissions"):
        notes.append("MCP 报告有省略内容，消息覆盖范围可能不完整")
    unresolved = coverage.get("unresolved_content") or {}
    if unresolved.get("by_type"):
        notes.append("MCP 报告有未解析内容或引用，相关事项需人工核对")
    if result.get("warnings"):
        notes.append("MCP 报告数据局限，请结合本机微信核对读取范围与内容")
    return notes


class WeFlowSource:
    def __init__(self, settings, session_factory=StdioMCP):
        self.settings, self.session_factory = settings, session_factory

    def status(self, cancel=None):
        with self.session_factory(self.settings, cancel) as session:
            return session.tool("get_status", {})

    def _chats(self, session, cancel):
        session.tool("get_status", {})
        args, chats, cursors = {"kind": "group", "limit": 50}, {}, set()
        for _ in range(200):
            check_cancel(cancel)
            result = session.tool("find_chats", args)
            items = result["data"].get("chats")
            if not isinstance(items, list):
                raise SyncError("MCP 群聊列表格式无效")
            for chat in items:
                if not isinstance(chat, dict) or chat.get("kind") != "group":
                    raise SyncError("MCP 群聊结构无效")
                raw = unpack_id(chat.get("id"), "chat").get("raw")
                if not isinstance(raw, str) or not raw.endswith("@chatroom") or len(raw) > 300:
                    raise SyncError("MCP 群 ID 格式无效")
                chats[raw] = {"id": raw, "displayName": str(chat.get("display_name") or raw),
                    "isGroup": True, "_mcp_id": chat["id"]}
            cursor = next_page(result)
            if not cursor:
                if result["coverage"].get("scan_complete") is not True or result["coverage"].get("omissions"):
                    raise SyncError("MCP 群聊列表读取不完整，请检查本机数据后重试")
                return list(chats.values())
            if cursor in cursors:
                raise SyncError("MCP 群聊分页未前进")
            cursors.add(cursor)
            args = {"cursor": cursor}
        raise SyncError("MCP 群聊列表超过读取上限，请检查服务配置")

    def chats(self, cancel=None):
        with self.session_factory(self.settings, cancel) as session:
            return self._chats(session, cancel)

    def collect(self, first_day, last_day, cancel=None, progress=lambda _: None):
        first, last = date.fromisoformat(first_day), date.fromisoformat(last_day)
        if last < first or (last-first).days > 6:
            raise SyncError("扫描范围须为连续 1–7 天")
        start = datetime.combine(first, time.min).astimezone()
        end = datetime.combine(last + timedelta(days=1), time.min).astimezone()
        messages, groups, warnings = [], [], []
        with self.session_factory(self.settings, cancel) as session:
            progress("正在连接 weflow MCP 并匹配群聊…")
            targets = match_groups(self._chats(session, cancel), self.settings["groups"])
            for index, chat in enumerate(targets):
                progress(f"MCP 读取群聊 {index+1}/{len(targets)}：{chat['displayName']}")
                args = {"chat_ids": [chat["_mcp_id"]], "range": {"start": start.isoformat(), "end": end.isoformat()},
                    "direction": "asc", "format": "normalized", "limit": min(100, self.settings["max_messages"]),
                    "max_chars": 2_000_000}
                picked, parts, cursors, seen = {}, {}, set(), set()
                complete = False
                for _ in range(self.settings["max_messages"] + 10):
                    check_cancel(cancel)
                    result = session.tool("read_messages", args)
                    warnings.extend(coverage_notes(result))
                    items = result["data"].get("messages")
                    people = result["data"].get("people", {})
                    if not isinstance(items, list) or not isinstance(people, dict):
                        raise SyncError("MCP 消息列表格式无效")
                    for item in items:
                        if not isinstance(item, dict) or item.get("chat_id") != chat["_mcp_id"]:
                            raise SyncError("MCP 消息不属于所选群聊")
                        source_id = item.get("id")
                        locator = unpack_id(source_id, "message")
                        if locator.get("session") != chat["id"]:
                            raise SyncError("MCP 消息 ID 与所选群聊不一致")
                        if source_id not in seen and len(seen) >= self.settings["max_messages"]:
                            break
                        seen.add(source_id)
                        text = item.get("text")
                        if not isinstance(text, str):
                            raise SyncError("MCP 消息正文格式无效")
                        part = item.get("text_part")
                        if part:
                            previous = parts.get(source_id, "")
                            if (not isinstance(part, dict) or type(part.get("offset")) is not int
                                    or part["offset"] != len(previous) or part.get("end") != len(previous) + len(text)
                                    or type(part.get("total")) is not int or part["total"] < part["end"]):
                                raise SyncError("MCP 长消息分片不连续，请缩小范围重试")
                            text = previous + text
                            if len(text) > 100000:
                                raise SyncError("遇到超长消息，请缩小读取范围")
                            parts[source_id] = text
                            if part["end"] < part["total"]:
                                continue
                            parts.pop(source_id)
                        elif item.get("text_complete") is False:
                            raise SyncError("MCP 消息正文被截断且无法续读")
                        if source_id in picked:
                            continue
                        try:
                            stamp = datetime.fromisoformat(item["sent_at"].replace("Z", "+00:00"))
                            if stamp.utcoffset() is None:
                                raise ValueError()
                        except (ValueError, KeyError, TypeError, AttributeError):
                            raise SyncError("MCP 消息时间无效") from None
                        if not start <= stamp < end:
                            raise SyncError("MCP 返回了日期范围外的消息，请检查服务时区")
                        body, _ = clean_message(text)
                        quote = item.get("quote") or {}
                        quoted, _ = clean_message(quote.get("text") or "")
                        sender = people.get(item.get("sender_id")) or {}
                        stable = (locator.get("locator") or {}).get("serverId")
                        identifier = str(stable) if stable else "mcp:" + hashlib.sha256(source_id.encode()).hexdigest()
                        if len(identifier) > 100:
                            raise SyncError("MCP 消息 ID 超出允许长度")
                        kind = item.get("type") or "text"
                        if kind in ("image", "voice", "video", "file"):
                            warnings.append(f"{chat['displayName']}：有{kind}消息未做图片/语音识别，仅处理可读文字")
                        if item.get("content_status") in ("partial", "unparsed"):
                            warnings.append(f"{chat['displayName']}：部分消息内容尚未完整解析，需人工核对")
                        attachment = item.get("attachment") or {}
                        url = attachment.get("url")
                        if isinstance(url, str) and re.match(r"^https?://", url) and url not in body:
                            body += " | " + url
                        picked[source_id] = {"group_id": chat["id"], "group_name": chat["displayName"],
                            "msg_id": identifier, "timestamp": stamp.timestamp(), "sent_at": stamp.astimezone().isoformat(timespec="seconds"),
                            "sender": str(sender.get("display_name") or "未知发送人")[:200],
                            "is_self": bool(item.get("is_self")), "kind": kind, "text": body, "quoted_text": quoted}
                    cursor = next_page(result)
                    if not cursor:
                        complete = (result["coverage"].get("scan_complete") is True
                            and not result["coverage"].get("omissions") and not parts)
                        break
                    if (len(seen) >= self.settings["max_messages"] and not parts) or cursor in cursors:
                        break
                    cursors.add(cursor)
                    args = {"cursor": cursor}
                messages.extend(sorted(picked.values(), key=lambda x: (x["timestamp"], x["msg_id"])))
                groups.append({"id": chat["id"], "name": chat["displayName"], "count": len(picked),
                    "fetched": len(seen), "possibly_truncated": not complete})
                if not complete:
                    warnings.append(f"{chat['displayName']}：MCP 读取范围可能不完整（达到每群上限、分页未完成或有未读完的长消息）；请缩小日期范围或提高每群读取上限")
        check_cancel(cancel)
        return {"first_day": first_day, "last_day": last_day, "groups": groups,
            "messages": messages, "warnings": list(dict.fromkeys(warnings))}
