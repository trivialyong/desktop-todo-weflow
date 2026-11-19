import base64
from copy import deepcopy
from datetime import date, datetime, time
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

from store import Store, ValidationError
from wechat_sync import Cancelled, SyncError, collect_messages, scan, validate_settings
from weflow_source import StdioMCP, WeFlowSource, load_launch


def pack(kind, **extra):
    raw = json.dumps(dict(v=1, scope="fixture-account", kind=kind, **extra)).encode()
    return "wf1_" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


CHAT = pack("chat", raw="fixture@chatroom")


def message(identifier="1", **extra):
    return {"id": pack("message", session="fixture@chatroom", locator={"serverId": identifier}),
        "chat_id": CHAT, "sender_id": "sender", "sent_at": "2026-11-19T10:00:00+08:00",
        "text": "明天开会", "type": "text", "text_complete": True, "is_self": False, **extra}


def response(data, cursor=None, **coverage):
    return {"success": True, "data": data, "coverage": {"has_more": bool(cursor), "next_cursor": cursor,
        "scan_complete": not cursor, "truncated": False, "omissions": [], **coverage},
        "warnings": [], "freshness": {"mode": "live"}}


class FakeSession:
    def __init__(self, pages=None, chat_pages=None):
        self.pages = pages if pages is not None else [response({"messages": [message()]})]
        self.chat_pages = chat_pages if chat_pages is not None else [response({"chats": [
            {"id": CHAT, "kind": "group", "display_name": "测试群"}]})]
        self.calls, self.closed = [], False

    def __enter__(self): return self
    def __exit__(self, *_): self.closed = True
    def tool(self, name, args):
        self.calls.append((name, deepcopy(args)))
        if name == "get_status": return response({"state": "ready"})
        if name == "find_chats": return deepcopy(self.chat_pages.pop(0))
        if name == "read_messages": return deepcopy(self.pages.pop(0))
        raise AssertionError(name)


class WeFlowTests(unittest.TestCase):
    def settings(self, **extra):
        return validate_settings({"source": "mcp", "groups": [{"mode": "name", "value": "测试群"}], **extra})

    def read(self, session, **extra):
        source = WeFlowSource(self.settings(**extra), lambda *_: session)
        return source.collect("2026-11-19", "2026-11-19")

    def test_settings_preserve_legacy_cli_default_and_validate_new_fields(self):
        self.assertEqual(validate_settings({})["source"], "cli")
        for changes in ({"source": "http"}, {"source": "mcp", "mcp_config": ""}, {"mcp_server": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                validate_settings(changes)

    def test_reads_workbuddy_and_codex_launch_without_losing_empty_env(self):
        command = sys.executable.replace("\\", "/")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"mcp.json"
            launch = {"command": command, "args": ["-u"], "env": {"NODE_OPTIONS": "", "PYTHONHOME": ""}}
            path.write_text(json.dumps({"mcpServers": {"weflow": launch}}), encoding="utf-8")
            settings = self.settings(mcp_config=str(path))
            self.assertEqual(load_launch(settings), (command, ["-u"], launch["env"]))
            path = Path(directory)/"config.toml"
            path.write_text(f'[mcp_servers.weflow]\ncommand = "{command}"\nargs = ["-u"]\n[mcp_servers.weflow.env]\nNODE_OPTIONS = ""\nPYTHONHOME = ""\n', encoding="utf-8")
            self.assertEqual(load_launch(self.settings(mcp_config=str(path))), (command, ["-u"], launch["env"]))
            path.write_text('[mcp_servers.weflow]\nurl="https://example.test"', encoding="utf-8")
            with self.assertRaises(SyncError): load_launch(self.settings(mcp_config=str(path)))

    def test_chat_and_message_cursor_continuations_only_send_cursor(self):
        session = FakeSession(pages=[response({"messages": []}, "msg-page"), response({"messages": [message()]})],
            chat_pages=[response({"chats": []}, "chat-page"), response({"chats": [
                {"id": CHAT, "kind": "group", "display_name": "测试群"}]})])
        result = self.read(session)
        self.assertTrue(session.closed)
        self.assertEqual(result["messages"][0]["group_id"], "fixture@chatroom")
        self.assertEqual(result["messages"][0]["msg_id"], "1")
        self.assertFalse(result["groups"][0]["possibly_truncated"])
        self.assertIn(("find_chats", {"cursor": "chat-page"}), session.calls)
        self.assertIn(("read_messages", {"cursor": "msg-page"}), session.calls)
        query = next(args for name, args in session.calls if name == "read_messages" and "range" in args)
        self.assertEqual(query["range"], {
            "start": datetime.combine(date(2026, 11, 19), time.min).astimezone().isoformat(),
            "end": datetime.combine(date(2026, 11, 20), time.min).astimezone().isoformat(),
        })

    def test_reads_saved_raw_group_id_and_mcp_group_id(self):
        for value in (CHAT, "fixture@chatroom"):
            with self.subTest(value=value):
                result = self.read(FakeSession(), groups=[{"mode": "id", "value": value}])
                self.assertEqual(len(result["messages"]), 1)

    def test_quotes_sender_names_links_and_nontext_limits_are_preserved(self):
        msg = message(type="link", text="报名", quote={"text": "旧通知 @张三"},
            attachment={"url": "https://example.test/sign-up"}, content_status="partial")
        session = FakeSession([response({"messages": [msg], "people": {"sender": {"display_name": "测试发送人"}}})])
        result = self.read(session)
        picked = result["messages"][0]
        self.assertEqual(picked["sender"], "测试发送人")
        self.assertIn("https://example.test/sign-up", picked["text"])
        self.assertNotIn("张三", picked["text"])
        self.assertIn("张三", picked["quoted_text"])
        self.assertTrue(result["warnings"])

    def test_unicode_long_message_fragments_are_reassembled(self):
        session = FakeSession([
            response({"messages": [message(text="开会😀", text_complete=False, text_part={"offset": 0, "end": 3, "total": 5})]}, "next"),
            response({"messages": [message(text="明天", text_complete=False, text_part={"offset": 3, "end": 5, "total": 5})]})])
        result = self.read(session)
        self.assertEqual(result["messages"][0]["text"], "开会😀明天")
        self.assertFalse(result["groups"][0]["possibly_truncated"])

    def test_limits_omissions_and_snapshot_never_claim_full_coverage(self):
        first = response({"messages": [message(str(i)) for i in range(100)]}, "next")
        result = self.read(FakeSession([first]), max_messages=100)
        self.assertEqual(len(result["messages"]), 100)
        self.assertTrue(result["groups"][0]["possibly_truncated"])
        self.assertTrue(result["warnings"])
        incomplete = response({"messages": []}, scan_complete=False, omissions=[{"reason": "fixture"}])
        incomplete["freshness"]["mode"] = "snapshot"
        result = self.read(FakeSession([incomplete]))
        self.assertTrue(result["groups"][0]["possibly_truncated"])
        self.assertTrue(any("快照" in text for text in result["warnings"]))

    def test_repeated_cursor_and_unfinished_fragments_report_incomplete(self):
        pages = [response({"messages": []}, "repeat"), response({"messages": []}, "repeat")]
        self.assertTrue(self.read(FakeSession(pages))["groups"][0]["possibly_truncated"])
        part = response({"messages": [message(text="a", text_complete=False, text_part={"offset": 0, "end": 1, "total": 5})]})
        result = self.read(FakeSession([part]))
        self.assertEqual(result["messages"], [])
        self.assertTrue(result["warnings"])

    def test_out_of_scope_messages_and_bad_fragments_fail_closed(self):
        for msg in (message(chat_id="another"), message(sent_at="2026-11-18T10:00:00+08:00"),
                    message(text_part={"offset": 1, "end": 5, "total": 5}), message(text_complete=False)):
            with self.subTest(msg=msg), self.assertRaises(SyncError):
                self.read(FakeSession([response({"messages": [msg]})]))

    def test_collect_dispatches_mcp_and_scan_preserves_existing_import_contract(self):
        session = FakeSession()
        source = WeFlowSource(self.settings(), lambda *_: session)
        class Model:
            def request(self, data, cancel=None):
                msg = data["messages"][0]
                return {"tasks": [{"group_id": msg["group_id"], "msg_id": msg["msg_id"], "item_key": "1",
                    "title": "测试开会", "date": "2026-11-20", "priority": "neither"}], "warnings": []}, {}
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory, patch("wechat_sync.message_source", return_value=source):
            store = Store(Path(directory)/"tasks.sqlite3")
            run = scan(store, self.settings(), "", "2026-11-19", "2026-11-19", client=Model())
            self.assertEqual(store.list(), [])
            self.assertEqual(run["result"]["tasks"][0]["external_id"], "wechat:fixture@chatroom:1:1")

    def test_cancellation_is_respected_before_launch(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            with StdioMCP(self.settings(), cancel): pass

    def test_real_stdio_handshake_notifications_errors_timeout_and_cleanup(self):
        # A local protocol fixture verifies the actual subprocess transport.
        script = '''import json, sys, time
for line in sys.stdin:
 r=json.loads(line)
 if 'id' not in r: continue
 method=r['method']
 if method=='initialize': result={'capabilities':{'tools':{}}}
 else:
  name=r['params']['name']
  if name=='read_messages': time.sleep(5)
  data={'success':name!='find_chats','data':{},'error':{'code':'NOT_CONNECTED','message':'secret-fixture-key'}}
  result={'content':[{'type':'text','text':json.dumps(data)}]}
 print(json.dumps({'jsonrpc':'2.0','method':'notifications/progress','params':{}}),flush=True)
 print(json.dumps({'jsonrpc':'2.0','id':r['id'],'result':result}),flush=True)
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"fixture.py"
            path.write_text(script, encoding="utf-8")
            config = Path(directory)/"mcp.json"
            config.write_text(json.dumps({"mcpServers": {"weflow": {"command": sys.executable,
                "args": ["-E", "-s", "-u", str(path)]}}}), encoding="utf-8")
            settings = self.settings(mcp_config=str(config))
            with StdioMCP(settings, timeout=2) as session:
                self.assertTrue(session.tool("get_status", {})["success"])
                with self.assertRaises(SyncError) as error: session.tool("find_chats", {})
                self.assertIn("NOT_CONNECTED", str(error.exception))
                self.assertNotIn("secret-fixture-key", str(error.exception))
                session.timeout = .15
                with self.assertRaisesRegex(SyncError, "超时"): session.tool("read_messages", {})
                process = session.process
            self.assertIsNotNone(process.poll())


if __name__ == "__main__":
    unittest.main()
