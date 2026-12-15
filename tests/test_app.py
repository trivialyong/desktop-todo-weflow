import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import windows_app
from api import make_server, start_server
from app import load_config, acquire_lock
from agent_client import upsert_tasks
from store import Store, ValidationError


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "tasks.sqlite3"
        self.store = Store(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_persistence_and_completion(self):
        task = self.store.create({"title": "中文任务", "date": "2026-11-18", "start_time": "09:00",
                                  "end_time": "10:00"})
        self.store.update(task["id"], {"completed": True})
        loaded = Store(self.path).get(task["id"])
        self.assertNotIn("checklist", loaded)
        self.assertTrue(loaded["completed"])
        self.assertEqual(loaded["start_time"], "09:00")

    def test_validation_rejects_invalid_values(self):
        for fields in ({"title": " "}, {"priority": []}, {"priority": "wrong"},
                       {"date": "2026-02-30"}, {"date": "20261118"},
                       {"start_time": "12:00"}, {"date": "2026-11-18", "start_time": "9:00"},
                       {"date": "2026-11-18", "start_time": "10:00", "end_time": "09:00"},
                       {"completed": 1}, {"checklist": [{"text": ""}]},
                       {"checklist": [{"id": "a", "text": "1"}, {"id": "a", "text": "2"}]},
                       {"surprise": True}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                self.store.create({"title": "任务", **fields})
        self.assertEqual(self.store.list(), [])

    def test_upsert_preserves_manual_progress_and_deduplicates(self):
        payload = {"source": "wechat", "external_id": "chat:message:1", "title": "任务"}
        created = self.store.upsert_many([payload])[0]["task"]
        self.store.update(created["id"], {"completed": True})
        result = self.store.upsert_many([{"source": "wechat", "external_id": "chat:message:1", "title": "新标题"}])[0]
        self.assertEqual(result["action"], "updated")
        self.assertTrue(result["task"]["completed"])
        self.assertNotIn("checklist", result["task"])
        self.assertEqual(len(self.store.list()), 1)

    def test_batch_rolls_back_on_later_invalid_item(self):
        existing = self.store.upsert_many([{"external_id": "a", "title": "原始"}])[0]["task"]
        with self.assertRaises(ValidationError):
            self.store.upsert_many([{"external_id": "a", "title": "不应保存"},
                                    {"external_id": "b", "title": "新增"},
                                    {"external_id": "c", "title": ""}])
        self.assertEqual(self.store.get(existing["id"])["title"], "原始")
        self.assertEqual(len(self.store.list()), 1)

    def test_legacy_data_survives_without_reenabling_checklists(self):
        task = self.store.create({"title": "旧任务", "description": "原有内容"})
        legacy = '[{"id":"a","text":"旧步骤","completed":true}]'
        with self.store.connect() as db:
            db.execute("UPDATE tasks SET checklist=? WHERE id=?", (legacy, task["id"]))
        loaded = Store(self.path).get(task["id"])
        self.assertNotIn("checklist", loaded)
        self.store.update(task["id"], {"title": "新标题"})
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT checklist FROM tasks WHERE id=?", (task["id"],)).fetchone()[0], legacy)
        with self.assertRaises(ValidationError):
            self.store.update(task["id"], {"checklist": []})

    def test_delete_is_not_resurrected_and_can_undo(self):
        payload = {"external_id": "a", "title": "任务"}
        task = self.store.upsert_many([payload])[0]["task"]
        self.store.delete(task["id"])
        self.assertIsNone(self.store.get(task["id"]))
        self.assertEqual(self.store.upsert_many([payload])[0]["action"], "skipped_deleted")
        self.store.restore(task["id"])
        self.assertEqual(len(self.store.list()), 1)

    def test_bulk_soft_delete_and_restore_preserve_the_completion_state(self):
        first = self.store.create({"title": "已完成一", "completed": True})
        second = self.store.create({"title": "已完成二", "completed": True})
        active = self.store.create({"title": "仍活跃的任务", "completed": False})
        already_deleted = self.store.create({"title": "早已删除", "completed": True})
        self.store.delete(already_deleted["id"])
        deleted = self.store.delete_many([first["id"], second["id"], first["id"],
                                          already_deleted["id"], "missing"])
        self.assertEqual(deleted, [first["id"], second["id"]])
        self.assertEqual([task["id"] for task in self.store.list()], [active["id"]])
        self.assertEqual(self.store.delete_many([first["id"]]), [])
        restored = self.store.restore_many([first["id"], second["id"], first["id"], active["id"], "missing"])
        self.assertEqual(restored, [first["id"], second["id"]])
        tasks = {task["id"]: task for task in self.store.list()}
        self.assertTrue(tasks[first["id"]]["completed"])
        self.assertTrue(tasks[second["id"]]["completed"])
        self.assertEqual(tasks[active["id"]]["updated_at"], active["updated_at"])
        self.assertIsNone(self.store.get(already_deleted["id"]))
        self.assertEqual(self.store.restore_many([]), [])

    def test_stale_editor_cannot_overwrite_agent(self):
        task = self.store.create({"title": "原始"})
        self.store.update(task["id"], {"title": "Agent 更新"})
        with self.assertRaises(ValidationError):
            self.store.update(task["id"], {"title": "过期窗口"}, task["updated_at"])
        self.assertEqual(self.store.get(task["id"])["title"], "Agent 更新")

    def test_notes_settings_config_and_lock(self):
        self.store.note("2026-11-18", "今天\n记事")
        self.store.note("2026-11-19", "明天")
        self.store.set_setting("geometry", "420x700+10+20")
        self.assertEqual(Store(self.path).note("2026-11-18"), "今天\n记事")
        self.assertEqual(Store(self.path).get_setting("geometry"), "420x700+10+20")
        config = load_config(Path(self.temp.name))
        self.assertEqual(config, load_config(Path(self.temp.name)))
        self.assertGreaterEqual(len(config["token"]), 24)
        lock = acquire_lock(Path(self.temp.name))
        self.assertIsNotNone(lock)
        self.assertIsNone(acquire_lock(Path(self.temp.name)))
        lock.close()
        lock2 = acquire_lock(Path(self.temp.name))
        self.assertIsNotNone(lock2)
        lock2.close()


class OpenPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name).resolve()

    def tearDown(self):
        self.temp.cleanup()

    def test_folder_goes_through_the_shell_folder_verb_first(self):
        with patch.object(windows_app.sys, "platform", "win32"), \
                patch("windows_app.ctypes.WinDLL") as windll, \
                patch.object(windows_app, "_com_sta") as com_sta, \
                patch.object(windows_app, "_shell_execute", return_value=42) as execute:
            windows_app.open_local_path(self.folder)
        windll.assert_called_once_with("shell32", use_last_error=True)
        com_sta.assert_called_once_with()
        execute.assert_called_once_with(windll.return_value, str(self.folder))

    def test_file_uses_parent_directory_as_working_directory(self):
        target = self.folder / "note.txt"
        target.write_text("ok", encoding="utf-8")
        with patch.object(windows_app.sys, "platform", "win32"), \
                patch("windows_app.ctypes.WinDLL") as windll, \
                patch.object(windows_app, "_com_sta"), \
                patch.object(windows_app, "_shell_execute", return_value=42) as execute:
            windows_app.open_local_path(target)
        execute.assert_called_once_with(windll.return_value, str(target), None, str(self.folder))

    def test_fallback_explorer_starts_from_the_windows_directory(self):
        with patch.object(windows_app.sys, "platform", "win32"), \
                patch("windows_app.ctypes.WinDLL") as windll, \
                patch.object(windows_app, "_com_sta"), \
                patch.object(windows_app, "_shell_execute", side_effect=[5, 42]) as execute:
            windows_app.open_local_path(self.folder)
        self.assertEqual(execute.call_count, 2)
        first, second = execute.call_args_list
        self.assertEqual(first, call(windll.return_value, str(self.folder)))
        self.assertTrue(second.args[1].lower().endswith("explorer.exe"))
        self.assertEqual(second.args[2], f'"{self.folder}"')
        self.assertTrue(second.args[3])

    def test_failure_is_reported_with_shell_error_code(self):
        with patch.object(windows_app.sys, "platform", "win32"), \
                patch("windows_app.ctypes.WinDLL"), \
                patch.object(windows_app, "_com_sta"), \
                patch("windows_app.ctypes.get_last_error", return_value=0), \
                patch.object(windows_app, "_shell_execute", return_value=5):
            with self.assertRaises(OSError) as ctx:
                windows_app.open_local_path(self.folder)
        self.assertIn("错误 5", str(ctx.exception))

    def test_com_sta_balances_initialization_and_ignores_changed_mode(self):
        with patch("windows_app.ctypes.WinDLL") as windll:
            windll.return_value.CoInitializeEx.return_value = 0
            with windows_app._com_sta():
                pass
            windll.return_value.CoUninitialize.assert_called_once_with()
        with patch("windows_app.ctypes.WinDLL") as windll:
            windll.return_value.CoInitializeEx.return_value = -2147417850  # RPC_E_CHANGED_MODE
            with windows_app._com_sta():
                pass
            windll.return_value.CoUninitialize.assert_not_called()

    def test_missing_path_is_rejected(self):
        with self.assertRaises(OSError):
            windows_app.open_local_path(self.folder / "missing")


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.store = Store(Path(cls.temp.name) / "tasks.sqlite3")
        cls.token = "test-token-not-a-production-key"
        cls.server = make_server(cls.store, cls.token, 0)
        cls.thread = start_server(cls.server)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.temp.cleanup()

    def call(self, method, path, data=None, auth=True, extra=None, raw=None):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        headers.update(extra or {})
        body = raw if raw is not None else json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        request = Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            return exc.code, json.load(exc)

    def test_authentication_and_origin(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.call("GET", "/health", auth=False)[0], 401)
        self.assertEqual(self.call("GET", "/health", extra={"Authorization": "Bearer 错误".encode().hex()})[0], 401)
        self.assertEqual(self.call("GET", "/health", extra={"Origin": "http://example.com"})[0], 403)
        self.assertEqual(self.call("GET", "/health")[1]["status"], "ok")

    def test_crud_query_and_conflict(self):
        code, body = self.call("POST", "/api/tasks", {"title": "接口中文测试", "date": "2026-11-18", "source": "api-test"})
        self.assertEqual(code, 201)
        task = body["task"]
        path = "/api/tasks/" + task["id"]
        self.assertEqual(self.call("GET", path)[1]["task"]["title"], "接口中文测试")
        self.assertEqual(self.call("PATCH", path, {"completed": True})[0], 200)
        self.assertEqual(self.call("PATCH", path, {"title": "过期"}, extra={"If-Match": task["updated_at"]})[0], 400)
        filtered = self.call("GET", "/api/tasks?date=2026-11-18&completed=true&source=api-test")[1]
        self.assertEqual(filtered["count"], 1)
        self.assertEqual(self.call("DELETE", path)[0], 200)
        self.assertEqual(self.call("GET", path)[0], 404)

    def test_malformed_and_atomic_batch(self):
        self.assertEqual(self.call("POST", "/api/tasks", raw=b"{bad}")[0], 400)
        self.assertEqual(self.call("POST", "/api/tasks", {"title": "x"}, extra={"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.call("POST", "/api/tasks/batch", {"tasks": []})[0], 400)
        self.assertEqual(self.call("POST", "/api/tasks/batch", {"tasks": [
            {"external_id": "rollback-http", "title": "x"}, {"external_id": "invalid", "title": ""}]})[0], 400)
        self.assertFalse(any(t["external_id"] == "rollback-http" for t in self.store.list()))
        self.assertEqual(self.call("POST", "/api/tasks", {"title": "x", "priority": {}})[0], 400)

    def test_concurrent_scans_and_real_agent_client(self):
        payload = {"tasks": [{"external_id": "concurrent", "source": "test", "title": "同一任务"}]}
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
            results = list(executor.map(lambda _: self.call("POST", "/api/tasks/batch", payload), range(12)))
        self.assertTrue(all(code == 200 for code, _ in results))
        self.assertEqual(sum(t["external_id"] == "concurrent" for t in self.store.list()), 1)
        config_path = Path(self.temp.name) / "client.json"
        config_path.write_text(json.dumps({"port": self.server.server_port, "token": self.token}), encoding="utf-8")
        result = upsert_tasks([{"source": "test", "external_id": "client", "title": "客户端任务"}], config_path)
        self.assertEqual(result["results"][0]["action"], "created")
        result = upsert_tasks([{"source": "test", "external_id": "client", "description": "再次同步"}], config_path)
        self.assertEqual(result["results"][0]["action"], "updated")

    def test_image_bytes_require_auth_and_survive_agent_updates(self):
        from test_images import PNG
        task = self.store.save_with_images({"title":"带图片任务"},[
            {"id":"api-poster","name":"poster.png","data":PNG}])
        self.assertEqual(self.call("GET","/api/images/api-poster",auth=False)[0],401)
        request = Request(self.base+"/api/images/api-poster",headers={"Authorization":"Bearer "+self.token})
        with urlopen(request,timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(),"image/png")
            self.assertEqual(response.read(),PNG)
        path = "/api/tasks/"+task["id"]
        code,result = self.call("PATCH",path,{"description":"新的备注"})
        self.assertEqual(code,200)
        self.assertEqual(result["task"]["images"],task["images"])
        self.call("DELETE",path)
        self.assertEqual(self.call("GET","/api/images/api-poster")[0],404)


if __name__ == "__main__":
    unittest.main()
