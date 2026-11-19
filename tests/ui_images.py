"""Exercise icon loading, file/clipboard/drop imports and image editing in Qt."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from desktop import create_application, Board, TaskEditor, ImageViewer, decode_image
from PySide6.QtCore import Qt, QMimeData, QUrl, QPointF, QTimer
from PySide6.QtGui import QImage, QColor, QDropEvent
from PySide6.QtWidgets import QApplication, QMessageBox
from store import Store


def main():
    application = create_application()
    application.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        source = folder/"会议海报.png"
        poster = QImage(600,900,QImage.Format.Format_RGB32)
        poster.fill(QColor("#20817d"))
        assert poster.save(str(source))
        store = Store(folder/"tasks.sqlite3")
        board = Board(store,{"port":18765,"token":"test"})
        board.show()
        application.processEvents()
        assert not board.windowIcon().isNull()
        assert len(board.windowIcon().availableSizes())>=7
        editor = TaskEditor(board,title="讨论会")
        editor.show()
        application.processEvents()
        editor.add_image_files([str(source)])
        assert len(editor.images)==1
        assert not store.list()  # Staging must not write tasks or attachments.
        assert editor.image_strip.isVisible()
        assert editor.image_layout.count()==1
        assert not editor.windowIcon().isNull()
        mime = QMimeData()
        mime.setImageData(poster)
        application.clipboard().setMimeData(mime)
        editor.paste_image()
        assert len(editor.images)==2
        # Text pastes still edit the note normally.
        text_mime = QMimeData()
        text_mime.setText("会议备注")
        editor.description.insertFromMimeData(text_mime)
        assert editor.description.toPlainText()=="会议备注"
        # Image-file drops in the note import attachments, not local path text.
        file_mime = QMimeData()
        file_mime.setUrls([QUrl.fromLocalFile(str(source))])
        event = QDropEvent(QPointF(10,10),Qt.DropAction.CopyAction,file_mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
        editor.description.dropEvent(event)
        assert event.isAccepted() and len(editor.images)==3
        assert editor.description.toPlainText()=="会议备注"
        # Corrupt files are rejected before reaching the staging list.
        with patch.object(QMessageBox,"warning") as warning:
            broken = folder/"broken.png"
            broken.write_bytes(b"not a PNG")
            editor.add_image_files([str(broken)])
            assert warning.called and len(editor.images)==3
        assert editor.save()
        task = store.list()[0]
        assert len(task["images"])==3
        application.processEvents()
        # Losing the original does not affect saved images.
        source.unlink()
        reopened = TaskEditor(board,store.get(task["id"]))
        reopened.show()
        application.processEvents()
        decoded = decode_image(reopened.image_bytes(reopened.images[0]))
        assert decoded.width()==600 and decoded.height()==900
        viewer = ImageViewer(reopened,decoded,"会议海报.png")
        viewer.show()
        application.processEvents()
        viewer.fit()
        fit_scale = viewer.scale
        viewer.zoom(1.25)
        assert viewer.scale>fit_scale
        viewer.set_scale(1)
        assert viewer.picture.size()==decoded.size()
        viewer.close()
        # Cancelling a remove + addition leaves the saved images untouched.
        reopened.remove_image(reopened.images[0]["id"])
        reopened.add_image_bytes(bytes(editor.images[0]["data"]),"新增.png")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Discard):
            reopened.reject()
        assert len(store.get(task["id"])["images"])==3
        final = TaskEditor(board,store.get(task["id"]))
        final.remove_image(final.images[0]["id"])
        assert final.save()
        assert len(store.get(task["id"])["images"])==2
        # New image edits cancelled without ever creating a task or blob.
        draft = TaskEditor(board,title="不应保存")
        draft.add_image_bytes(store.get_image(store.get(task["id"])["images"][0]["id"])["data"],"取消.png")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Discard):
            draft.reject()
        assert len(store.list())==1
        with store.connect() as db:
            assert db.execute("SELECT count(*) FROM task_images").fetchone()[0]==2
        application.clipboard().clear()
        board.quitting = True
        board.close()
        application.processEvents()
    print("Image UI passed: icons, file/clipboard/drop imports, text paste, preview zoom, save/reopen/remove/cancel")


if __name__=="__main__":
    main()
