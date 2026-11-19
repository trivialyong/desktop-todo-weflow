"""Regressions for menu signals, desktop residency, collapse and priority colors."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import Board, create_application
from store import Store, PRIORITIES
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from sync_ui import WechatSyncDialog


def main():
    app = create_application()
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory)/"tasks.sqlite3")
        titles = ["红色 · 重要且紧急", "橙色 · 重要不紧急", "蓝色 · 紧急不重要", "白色 · 非重要非紧急"]
        for (priority, _), title in zip(PRIORITIES.items(), titles):
            store.create({"title": title, "priority": priority})
        completed = store.create({"title": "已完成的测试事项", "completed": True})
        board = Board(store, {"port": 18765, "token": "test"})
        board.show()
        QTest.qWait(150)
        assert len(board.rows) == 4
        assert board.completed_toggle is not None
        assert "(1)" in board.completed_toggle.text()
        QTest.mouseClick(board.completed_toggle, Qt.MouseButton.LeftButton)
        assert len(board.rows) == 5
        assert store.get_setting("completed_collapsed") is False
        QTest.mouseClick(board.completed_toggle, Qt.MouseButton.LeftButton)
        assert len(board.rows) == 4
        board.open_search()
        board.search_entry.setText("已完成的测试事项")
        assert len(board.rows) == 1  # search reveals matches without changing preference
        assert board.completed_collapsed is True
        board.close_search()
        assert len(board.rows) == 4
        board.set_show_done(False)
        assert board.completed_toggle is None
        board.set_show_done(True)
        assert board.completed_toggle is not None
        # Exercise QAction.triggered, the deferred dispatch and real dialog creation.
        menu = board.create_menu()
        action = next(a for a in menu.actions() if a.text() == "微信群扫描…")
        action.trigger()
        QTest.qWait(100)
        dialogs = [d for d in board.dialogs if isinstance(d, WechatSyncDialog)]
        assert len(dialogs) == 1 and dialogs[0].isVisible()
        dialogs[0].close()
        app.processEvents()
        with patch("windows_app.open_local_path") as opened:
            next(a for a in menu.actions() if a.text() == "打开数据目录").trigger()
            QTest.qWait(50)
            opened.assert_called_once_with(store.path.parent)
        # A system minimize must not be converted into an explicit tray hide.
        board.showMinimized()
        QTest.qWait(100)
        assert board.isVisible() and not board.isMinimized()
        assert not board.hidden_to_tray
        board.minimize_to_tray()
        QTest.qWait(150)
        from PySide6.QtWidgets import QSystemTrayIcon
        if QSystemTrayIcon.isSystemTrayAvailable():
            assert not board.isVisible() and board.hidden_to_tray
        board.restore_window()
        board.set_pinned(False)
        QTest.qWait(50)
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            user = ctypes.WinDLL("user32", use_last_error=True)
            user.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            user.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            style = user.GetWindowLongPtrW(int(board.winId()), -20)
            assert style & 0x00040000 and not style & 0x80
        output = ROOT/".test-data"
        output.mkdir(exist_ok=True)
        board.grab().save(str(output/"desktop-fixes.png"))
        icon = QImage(str(ROOT/"assets/app-256.png"))
        assert not icon.isNull()
        assert icon.pixelColor(0, 0).alpha() == 0
        assert icon.pixelColor(128, 128).alpha() == 255
        board.quitting = True
        board.close()
        app.processEvents()
        reopened = Board(store, board.config)
        assert reopened.completed_collapsed is True
        assert len(reopened.rows) == 4
        reopened.quitting = True
        reopened.close()
        app.processEvents()
    print("Desktop regressions passed: menu dispatch, visible dialog, folder launch, desktop minimize, tray, completion collapse, search, persistence and rounded icon")


if __name__ == "__main__":
    main()
