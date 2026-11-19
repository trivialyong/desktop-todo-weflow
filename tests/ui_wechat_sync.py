"""End-to-end Qt review and configuration test with local fixture messages/AI."""
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import Board, create_application
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QTableWidgetItem
from store import Store
from wechat_sync import scan


class Vault:
    key = ""
    def exists(self): return bool(self.key)
    def save(self, value): self.key = value
    def load(self): return self.key
    def clear(self): self.key = ""


class CLI:
    def chats(self, cancel=None):
        return [{"id": "fixture@chatroom", "displayName": "测试群聊", "isGroup": True}]
    def call(self, args, cancel=None, raw=False):
        if raw: return "--limit 1..100"
        return {"items": [{"id": "message1", "timestamp": time.time(), "senderName": "测试发送人",
                           "content": "明天上午10点到11点开会，张三务必参加。地点A201。"}]}


class Model:
    def request(self, data, cancel=None):
        return {"tasks": [{"group_id": "fixture@chatroom", "msg_id": "message1", "item_key": "1",
                           "title": "小组会议", "description": "地点：A201", "reason": "正文明确点名本人",
                           "priority": "important_urgent", "date": "2030-11-20", "start_time": "10:00", "end_time": "11:00"}],
                "warnings": ["这是界面测试数据，未连接微信或 DeepSeek"]}, {"total_tokens": 50}


def main():
    application = create_application()
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory)/"tasks.sqlite3")
        board = Board(store, {"port": 18765, "token": "test"})
        board.sync_controller.vault = Vault()
        board.show()
        dialog = board.wechat_sync()
        application.processEvents()
        assert dialog.model.text() == "deepseek-flash"
        assert dialog.effort.currentData() == "medium"
        assert dialog.source.currentData() == "cli"
        dialog.source.setCurrentIndex(dialog.source.findData("mcp"))
        assert dialog.mcp_config.isEnabled()
        assert not dialog.cli_path.isEnabled()
        dialog.tabs.setCurrentIndex(1)
        dialog.add_group({"mode": "id", "value": "fixture@chatroom", "name": "测试群聊", "enabled": True})
        dialog.aliases.setText("张三，小张")
        dialog.roles.setText("项目组成员")
        dialog.api_key.setText("sk-ui-fixture")
        assert dialog.save_settings()
        saved = store.get_setting("wechat_sync")
        assert saved["aliases"] == ["张三", "小张"]
        assert saved["source"] == "mcp"
        assert saved["mcp_server"] == "weflow"
        assert "api_key" not in saved
        assert not dialog.api_key.text()
        assert "sk-ui-fixture" not in str(saved)
        output = ROOT/".test-data"
        output.mkdir(exist_ok=True)
        dialog.grab().save(str(output/"wechat-groups.png"))
        dialog.tabs.setCurrentIndex(2)
        application.processEvents()
        dialog.grab().save(str(output/"wechat-connection.png"))
        raw = {"first_day": "2026-11-19", "last_day": "2026-11-19", "groups": [{"name": "测试群聊"}],
               "warnings": ["这是界面测试消息"], "messages": [{"timestamp": time.time(),
                   "sent_at": "2026-11-19T10:00:00+08:00", "group_name": "测试群聊", "sender": "测试发送人",
                   "kind": "text", "text": "明天开会 <b>原文</b>", "quoted_text": "旧通知：张三"}]}
        with patch("sync_ui.collect_messages", return_value=raw) as read:
            dialog.read_button.click()
            assert board.sync_controller.busy
            deadline = time.monotonic()+5
            while board.sync_controller.busy and time.monotonic() < deadline:
                application.processEvents()
                time.sleep(.01)
            assert read.called
        assert dialog.message_table.rowCount() == 1
        assert dialog.tabs.currentWidget() is dialog.messages_page
        assert "<b>原文</b>" in dialog.message_detail.toPlainText()
        assert "旧通知：张三" in dialog.message_detail.toPlainText()
        assert not store.list()
        dialog.grab().save(str(output/"wechat-mcp-messages.png"))
        result = scan(store, saved, "", dialog.first_day.date().toString("yyyy-MM-dd"),
                      dialog.last_day.date().toString("yyyy-MM-dd"), cli=CLI(), client=Model())
        dialog.tabs.setCurrentIndex(0)
        dialog.load_history(result["id"])
        application.processEvents()
        assert dialog.preview.rowCount() == 1
        assert not store.list()
        assert "测试群聊" in dialog.detail.toPlainText()
        dialog.grab().save(str(output/"wechat-preview.png"))
        dialog.check_all(False)
        assert dialog.preview.item(0, 0).checkState() == Qt.CheckState.Unchecked
        dialog.check_all(True)
        dialog.import_selected()
        assert len(store.list()) == 1
        task = store.list()[0]
        assert task["external_id"] == "wechat:fixture@chatroom:message1:1"
        store.update(task["id"], {"completed": True})
        dialog.import_selected()
        assert store.get(task["id"])["completed"]
        assert len(store.list()) == 1
        # All I/O runs off the UI thread and blocks overlapping operations.
        gate = threading.Event()
        assert board.sync_controller.run("status", lambda cancel, progress: (gate.wait(2), {"connected": True})[1])
        assert not board.sync_controller.run("status", lambda *_: {})
        application.processEvents()
        assert not dialog.scan_button.isEnabled()
        gate.set()
        deadline = time.monotonic()+5
        while board.sync_controller.busy and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(.01)
        assert dialog.scan_button.isEnabled()
        dialog.close()
        application.processEvents()
        reopened = board.wechat_sync()
        assert reopened.groups.rowCount() == 1
        assert reopened.aliases.text() == "张三，小张"
        assert reopened.history.count() == 1
        assert reopened.source.currentData() == "mcp"
        assert reopened.message_table.rowCount() == 0
        reopened.close()
        board.quitting = True
        board.close()
        application.processEvents()
    print("WeChat UI passed: defaults, groups/rules, key isolation, previews/history, selective import, completion preservation, background jobs and persistence")


if __name__ == "__main__":
    main()
