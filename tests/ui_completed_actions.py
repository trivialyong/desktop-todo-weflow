"""Completed-task deletion, animated row feedback and resilient tray handling."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import Board, create_application, TaskEditor
from store import Store
from PySide6.QtCore import Qt, QPoint, QPointF, QAbstractAnimation
from PySide6.QtGui import QEnterEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon


def enter_row(row):
    position = QPointF(80, 18)
    QApplication.sendEvent(row, QEnterEvent(position, position, QPointF(200, 200)))


def main():
    app = create_application()
    app.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory) / "tasks.sqlite3")
        store.set_setting("completed_collapsed", False)
        pending = store.create({"title": "待完成事项", "priority": "important_urgent"})
        done = store.create({"title": "已经完成的事项", "completed": True})
        other_done = store.create({"title": "另一项已完成", "completed": True})
        board = Board(store, {"port": 18765, "token": "test"})
        board.show()
        app.processEvents()
        assert len(board.rows) == 3
        completed_row = next(row for row in board.rows if row.task["id"] == done["id"])
        # Completed rows expose a direct delete control, with undo.
        QTest.mouseClick(completed_row.delete_button, Qt.MouseButton.LeftButton)
        app.processEvents()
        assert store.get(done["id"]) is None
        assert board.last_deleted_ids == [done["id"]]
        board.undo()
        app.processEvents()
        assert store.get(done["id"]) is not None
        assert board.last_deleted_ids == []
        # Bulk cleanup only affects visible completed tasks and can be undone.
        with patch("desktop.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes) as question:
            board.clear_completed()
        app.processEvents()
        assert question.call_count == 1
        assert store.get(done["id"]) is None and store.get(other_done["id"]) is None
        assert store.get(pending["id"]) is not None
        assert board.completed_toggle is None
        assert len(board.rows) == 1
        board.undo()
        app.processEvents()
        assert store.get(done["id"]) is not None and store.get(other_done["id"]) is not None
        assert board.completed_toggle is not None
        # No means no.
        with patch("desktop.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            board.clear_completed()
        assert store.get(done["id"]) is not None
        # Row hover animates and reveals the pending row's delete button.
        pending_row = next(row for row in board.rows if row.task["id"] == pending["id"])
        assert pending_row.delete_opacity.opacity() == 0.0
        enter_row(pending_row)
        QTest.qWait(220)
        assert pending_row._hover > 0.9
        assert pending_row.delete_opacity.opacity() > 0.9
        # Clicking the row itself still opens the editor.
        QTest.mouseClick(pending_row, Qt.MouseButton.LeftButton, pos=QPoint(80, 18))
        app.processEvents()
        editor = next(d for d in board.dialogs if isinstance(d, TaskEditor))
        editor.accept()
        app.processEvents()
        # A completion refresh highlights the moved row briefly.
        pending_row.checkbox.click()
        app.processEvents()
        moved = next(row for row in board.rows if row.task["id"] == pending["id"])
        assert moved.task["completed"]
        assert moved.flash_animation.state() == QAbstractAnimation.State.Running
        assert moved.flash_animation.endValue() == 0.0
        board.toggle_task(moved.task)
        app.processEvents()
        assert not store.get(pending["id"])["completed"]
        # Toast fades in and then fades out cleanly to hidden.
        board.toast("操作提示")
        QTest.qWait(200)
        assert board.toast_label.isVisible() and board.toast_effect.opacity() > 0.9
        board.fade_toast()
        QTest.qWait(280)
        assert not board.toast_label.isVisible() and board.toast_effect.opacity() <= 0.01
        # Ctrl+Z inside quick_entry with typed text undoes text, not task deletion.
        board.remove(done["id"])
        assert store.get(done["id"]) is None
        board.quick_entry.setFocus()
        QTest.keyClicks(board.quick_entry, "draft")
        app.processEvents()
        board._shortcut_undo()
        assert board.quick_entry.text() == ""
        assert store.get(done["id"]) is None
        board._shortcut_undo()
        assert store.get(done["id"]) is not None
        # Closing never strands a headless process when the tray is unavailable.
        board.restore_window()
        app.processEvents()
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
            board.close()
            QTest.qWait(80)
            assert board.isVisible() and board.isMinimized()
            assert not board.hidden_to_tray and board.user_minimized
        board.restore_window()
        app.processEvents()
        assert board.isVisible() and not board.isMinimized()
        # A tray that disappears while hidden brings the board back after a
        # short grace period instead of leaving it unreachable.
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            board.minimize_to_tray()
            QTest.qWait(80)
            assert board.hidden_to_tray and not board.isVisible()
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
            board.maintain_tray()
            assert board.hidden_to_tray
            board.maintain_tray()
            assert not board.hidden_to_tray and board.isVisible()
        # Quitting from tray with an unsaved dialog restores board + dialog if cancelled,
        # and exits cleanly when discarded.
        draft = board.edit(pending)
        draft.description.setPlainText("未保存草稿")
        app.processEvents()
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            board.minimize_to_tray()
            QTest.qWait(60)
            assert board.hidden_to_tray and not board.isVisible() and not draft.isVisible()
        with patch("desktop.QMessageBox.question", return_value=QMessageBox.StandardButton.Cancel):
            board.quit_app()
            app.processEvents()
            assert not board.quitting
            assert not board.hidden_to_tray and board.isVisible() and draft.isVisible()
        output = ROOT / ".test-data"
        output.mkdir(exist_ok=True)
        draft.accept()
        app.processEvents()
        board.show()
        app.processEvents()
        board.grab().save(str(output / "completed-actions.png"))
        # Quitting directly while hidden to tray cleanly hides tray and exits.
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            board.minimize_to_tray()
            QTest.qWait(60)
            assert board.hidden_to_tray and not board.isVisible()
        with patch.object(app, "quit") as app_quit:
            board.quit_app()
            app.processEvents()
            app_quit.assert_called_once_with()
            assert board.quitting and not board.tray.isVisible()
    print("Completed-task actions passed: per-row delete, bulk delete with undo, hover/press/toast feedback, completion flash, tray fallback, recovery and quit")


if __name__ == "__main__":
    main()
