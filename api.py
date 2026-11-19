"""Loopback-only HTTP interface. No third-party packages or network services."""
from __future__ import annotations

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

from store import ValidationError


def make_server(store, token, port=18765):
    class Handler(BaseHTTPRequestHandler):
        server_version = "FloatingNotes/1"

        def log_message(self, *_):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def reply(self, code, body):
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def reply_image(self, image):
            data = image["data"]
            self.send_response(200)
            self.send_header("Content-Type",image["mime"])
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            # No browser origins: this API is intended for local Agent clients.
            if self.headers.get("Origin"):
                self.reply(403, {"error": "不接受浏览器跨域请求"})
                return False
            candidate = self.headers.get("Authorization", "")
            if not hmac.compare_digest(candidate.encode(), ("Bearer " + token).encode()):
                self.reply(401, {"error": "请提供有效的 Bearer Token"})
                return False
            return True

        def body(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValidationError("无效的 Content-Length") from None
            if length <= 0 or length > 1024 * 1024:
                raise ValidationError("请求体须为 1 B 至 1 MB")
            if self.headers.get_content_type() != "application/json":
                raise ValidationError("Content-Type 必须为 application/json")
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8-sig"))
            except (ValueError, UnicodeDecodeError):
                raise ValidationError("请求体不是有效的 UTF-8 JSON") from None
            if not isinstance(body, dict):
                raise ValidationError("请求体必须是 JSON 对象")
            return body

        def dispatch(self):
            if not self.authorized():
                return
            url = urlsplit(self.path)
            path = url.path.rstrip("/")
            query = parse_qs(url.query)
            if self.command == "GET" and path == "/health":
                return self.reply(200, {"status": "ok", "version": 1})
            if self.command == "GET" and path.startswith("/api/images/"):
                image_id = path[len("/api/images/"):]
                if not image_id or "/" in image_id:
                    raise KeyError(image_id)
                return self.reply_image(store.get_image(image_id))
            if path == "/api/tasks":
                if self.command == "GET":
                    tasks = store.list()
                    for key in ("date", "source", "priority"):
                        if key in query:
                            tasks = [t for t in tasks if t[key] == query[key][0]]
                    if "completed" in query:
                        value = query["completed"][0]
                        if value not in ("true", "false"):
                            raise ValidationError("completed 查询参数应为 true 或 false")
                        tasks = [t for t in tasks if t["completed"] == (value == "true")]
                    return self.reply(200, {"tasks": tasks, "count": len(tasks)})
                if self.command == "POST":
                    return self.reply(201, {"task": store.create(self.body())})
            if path == "/api/tasks/batch" and self.command == "POST":
                body = self.body()
                if set(body) != {"tasks"}:
                    raise ValidationError("批量请求仅支持 tasks 字段")
                return self.reply(200, {"results": store.upsert_many(body["tasks"])})
            if path.startswith("/api/tasks/"):
                task_id = path[len("/api/tasks/"):]
                if not task_id or "/" in task_id:
                    return self.reply(404, {"error": "路径不存在"})
                if self.command == "GET":
                    task = store.get(task_id)
                    if not task:
                        raise KeyError(task_id)
                    return self.reply(200, {"task": task})
                if self.command == "PATCH":
                    return self.reply(200, {"task": store.update(task_id, self.body(), self.headers.get("If-Match"))})
                if self.command == "DELETE":
                    store.delete(task_id)
                    return self.reply(200, {"deleted": task_id})
            self.reply(404, {"error": "路径不存在或方法不支持"})

        def handle_request(self):
            try:
                self.dispatch()
            except ValidationError as exc:
                self.reply(400, {"error": str(exc)})
            except KeyError:
                self.reply(404, {"error": "任务不存在"})
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except Exception:
                self.reply(500, {"error": "内部错误，请查看程序日志"})
                import logging
                logging.exception("API request failed")

        do_GET = do_POST = do_PATCH = do_DELETE = handle_request

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def start_server(server):
    thread = threading.Thread(target=server.serve_forever, name="agent-api", daemon=True)
    thread.start()
    return thread
