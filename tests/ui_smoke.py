"""Qt integration regressions against isolated data; no real tasks are touched."""
from pathlib import Path
import sys
import tempfile
from datetime import date, timedelta

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop import create_application, Board, TaskEditor, task_time, resized_rect
from PySide6.QtCore import Qt, QRect, QPoint, QSize, QDate
from PySide6.QtWidgets import QSlider, QSpinBox, QPlainTextEdit, QLineEdit, QPushButton, QTableView, QSystemTrayIcon
from PySide6.QtTest import QTest
from store import Store


def main():
    application = create_application()
    application.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory)/"tasks.sqlite3")
        board = Board(store,{"port":18765,"token":"testing"})
        board.show()
        application.processEvents()
        board.quick_entry.setText("快速任务")
        QTest.keyClick(board.quick_entry,Qt.Key.Key_Return)
        application.processEvents()
        assert len(store.list())==1
        task = store.list()[0]
        # Trigger the same signal used by an actual row click.
        QTest.mouseClick(board.rows[0],Qt.MouseButton.LeftButton,pos=QPoint(80,18))
        application.processEvents()
        editor = next(d for d in board.dialogs if isinstance(d,TaskEditor))
        # A normal click opens the calendar; clicking a day commits and closes it.
        QTest.mouseClick(editor.date_edit,Qt.MouseButton.LeftButton)
        application.processEvents()
        assert editor.date_edit.popup.isVisible()
        calendar = editor.date_edit.calendar
        calendar.setCurrentPage(2026,12)
        application.processEvents()
        grid = calendar.findChild(QTableView,"qt_calendar_calendarview")
        target = next(grid.model().index(row,col) for row in range(1,grid.model().rowCount())
                      for col in range(grid.model().columnCount())
                      if str(grid.model().index(row,col).data())=="15")
        QTest.mouseClick(grid.viewport(),Qt.MouseButton.LeftButton,pos=grid.visualRect(target).center())
        application.processEvents()
        assert editor.date_edit.text()=="2026-12-15"
        assert not editor.date_edit.popup.isVisible()
        # Opening/dismissing must leave an existing date unchanged.
        QTest.keyClick(editor.date_edit,Qt.Key.Key_F4)
        application.processEvents()
        assert calendar.selectedDate()==QDate(2026,12,15)
        QTest.keyClick(calendar,Qt.Key.Key_Escape)
        application.processEvents()
        assert not editor.date_edit.popup.isVisible()
        assert editor.date_edit.text()=="2026-12-15"
        editor.start_edit.setText("09:00")
        editor.end_edit.setText("10:00")
        editor.date_edit.clear_date()
        assert editor.snapshot()["date"] is None
        assert not editor.start_edit.text() and not editor.end_edit.text()
        editor.date_edit.setFocus()
        QTest.keyClicks(editor.date_edit,"2026-11-03")
        assert editor.date_edit.text()=="2026-11-03"
        editor.date_edit.select_date(QDate.currentDate())
        editor.description.setPlainText("详细备注")
        editor.start_edit.setText("09:00")
        editor.end_edit.setText("10:00")
        editor.priority.setCurrentIndex(editor.priority.findData("important_urgent"))
        assert "checklist" not in editor.snapshot()
        assert not hasattr(editor,"add_item")
        assert editor.save()
        application.processEvents()
        task = store.get(task["id"])
        assert task["description"]=="详细备注"
        assert task_time(task)=="09:00–10:00"
        QTest.mouseClick(board.rows[0].checkbox,Qt.MouseButton.LeftButton)
        application.processEvents()
        assert store.get(task["id"])["completed"]
        board.remove(task["id"])
        assert store.get(task["id"]) is None
        board.undo()
        assert store.get(task["id"]) is not None
        overdue = store.create({"title":"逾期","date":(date.today()-timedelta(days=1)).isoformat()})
        no_date = store.create({"title":"待安排"})
        future = store.create({"title":"未来","date":(date.today()+timedelta(days=6)).isoformat()})
        board.set_view("今天")
        assert board.in_view(overdue) and not board.in_view(no_date)
        board.set_view("未来七天")
        assert board.in_view(future) and not board.in_view(overdue)
        board.set_view("所有")
        board.refresh(force=True)
        board.open_search()
        board.search_entry.setText("备注")
        assert len(board.rows)==1
        board.close_search()
        board.set_show_done(False)
        assert all(not row.task["completed"] for row in board.rows)
        board.set_show_done(True)
        # Slider + numeric input must change only the painted background.
        dialog = board.opacity_dialog()
        slider = dialog.findChild(QSlider)
        slider.setValue(35)
        assert board.background_opacity==0.35
        assert dialog.findChild(QSpinBox).value()==35
        assert board.windowOpacity()==1.0
        assert store.get_setting("background_opacity")==0.35
        application.processEvents()
        image = board.grab().toImage()
        pixel = image.pixelColor(image.width()//2,image.height()-12)
        assert pixel.red()==pixel.green()==pixel.blue()==0, pixel
        assert 85<=pixel.alpha()<=95, pixel
        dialog.close()
        # All eight handles cover their respective border and preserve minimum size.
        assert len(board.handles)==8
        initial = QRect(100,100,390,350)
        for handle in board.handles:
            resized = resized_rect(initial,handle.edges,QPoint(20,15),QSize(300,180))
            assert resized!=initial
            for delta in (QPoint(2000,2000),QPoint(-2000,-2000)):
                rect = resized_rect(initial,handle.edges,delta,QSize(300,180))
                assert rect.width()>=300 and rect.height()>=180
        board.resize(300,180)
        application.processEvents()
        assert board.quick_entry.isVisible()
        assert board.scroll.viewport().width()>250
        assert all(row.height()==36 for row in board.rows)
        for row in board.rows:
            assert row.width()<=board.scroll.viewport().width()
        # Agent update is visible while the compact board is running.
        store.upsert_many([{"source":"wechat","external_id":"smoke","title":"Agent 新任务"}])
        board.poll()
        assert any(row.task["title"]=="Agent 新任务" for row in board.rows)
        board.resize(390,350)
        board.set_background_opacity(82)
        note = board.daily_note()
        note.findChild(QPlainTextEdit).setPlainText("每日便签")
        note.close()
        assert store.note(date.today().isoformat())=="每日便签"
        board.api_info().close()
        QTest.mouseClick(board.header.minimize_button,Qt.MouseButton.LeftButton)
        application.processEvents()
        assert not board.isVisible() if QSystemTrayIcon.isSystemTrayAvailable() else board.isMinimized()
        board.restore_window()
        application.processEvents()
        assert not board.isMinimized()
        board.set_pinned(False)
        board.set_pinned(True)
        # All repetition modes round-trip through the actual editor widgets.
        repeat_editor = TaskEditor(board, title="学英语")
        repeat_editor.repeat_combo.setCurrentIndex(repeat_editor.repeat_combo.findData("interval"))
        repeat_editor.repeat_days.setValue(3)
        assert repeat_editor.snapshot()["repeat"] == {"frequency":"interval", "days":3}
        repeat_editor.repeat_combo.setCurrentIndex(repeat_editor.repeat_combo.findData("weekly"))
        for index, box in enumerate(repeat_editor.weekday_boxes):
            box.setChecked(index in (0, 4))
        assert repeat_editor.snapshot()["repeat"] == {"frequency":"weekly", "weekdays":[0,4]}
        repeat_editor.repeat_combo.setCurrentIndex(repeat_editor.repeat_combo.findData("daily"))
        repeat_editor.show()
        application.processEvents()
        output = Path(__file__).resolve().parents[1]/".test-data"
        output.mkdir(exist_ok=True)
        repeat_editor.grab().save(str(output/"repeat-editor.png"))
        assert repeat_editor.save()
        repeated = next(t for t in store.list() if t["title"] == "学英语")
        assert repeated["repeat"] == {"frequency":"daily"}
        reopened = TaskEditor(board, repeated)
        assert reopened.snapshot()["repeat"] == repeated["repeat"]
        reopened.accept()
        # Hiding and restoring also preserves an unsaved modal editor.
        draft = board.edit(repeated)
        draft.description.setPlainText("尚未保存的备注")
        if QSystemTrayIcon.isSystemTrayAvailable():
            board.minimize_to_tray()
            assert not board.isVisible() and not draft.isVisible()
            board.restore_window()
            application.processEvents()
            assert board.isVisible() and draft.isVisible()
            assert draft.description.toPlainText() == "尚未保存的备注"
        draft.accept()
        board.quitting = True
        board.close()
        application.processEvents()
        # Check settings round-trip and database/API schema compatibility.
        board2 = Board(Store(store.path),board.config)
        assert board2.background_opacity==0.82
        assert board2.size()==QSize(390,350)
        board2.quitting = True
        board2.close()
        application.processEvents()
    print("Qt smoke passed: calendar click/select/dismiss/manual input/clear, direct minimize/restore, editing and existing regressions")


if __name__=="__main__":
    main()
