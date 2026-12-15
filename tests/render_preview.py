"""Render our own widgets as review artifacts, independent of desktop capture."""
from pathlib import Path
import sys
import tempfile
from datetime import date

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop import create_application, Board, TaskEditor
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QColor, QFont, QPen
from store import Store

application = create_application()
application.setQuitOnLastWindowClosed(False)
output = Path(__file__).resolve().parents[1]/".test-data"
output.mkdir(exist_ok=True)

# Deliberately fictional sample poster, generated only for UI review.
poster = QImage(600,840,QImage.Format.Format_RGB32)
poster.fill(QColor("#f0f0e5"))
painter = QPainter(poster)
painter.fillRect(0,0,600,16,QColor("#245d4b"))
painter.setPen(QColor("#245d4b"))
painter.setFont(QFont("Microsoft YaHei UI",16))
painter.drawText(48,100,"COMMUNITY  /  TALK")
painter.setFont(QFont("Microsoft YaHei UI",36,QFont.Weight.Bold))
painter.drawText(44,225,"城市与社区")
painter.drawText(44,300,"学术讲座")
painter.setPen(QPen(QColor("#245d4b"),2))
painter.drawLine(48,360,552,360)
painter.setFont(QFont("Microsoft YaHei UI",15))
painter.drawText(48,421,"11 月 19 日  ·  14:00 — 15:30")
painter.drawText(48,468,"社区发展与公共空间")
painter.setPen(Qt.PenStyle.NoPen)
for x,y,w,h,color in [(48,545,118,165,"#92b2a1"),(180,590,128,120,"#245d4b"),(322,510,105,200,"#c0cbb6"),(441,565,111,145,"#6e9580")]:
    painter.fillRect(x,y,w,h,QColor(color))
painter.setPen(QColor("#738277"))
painter.setFont(QFont("Microsoft YaHei UI",10))
painter.drawText(48,790,"界面演示海报 · 示例信息")
painter.end()
poster.save(str(output/"sample-poster.png"))
with tempfile.TemporaryDirectory() as directory:
    store = Store(Path(directory)/"tasks.sqlite3")
    for task in [
        {"title":"完成社区与人口小组作业规划","priority":"important_urgent","start_time":"09:00","end_time":"10:30"},
        {"title":"完成一套卷子","priority":"important_urgent"},
        {"title":"学术讲座","priority":"urgent_not_important","start_time":"14:00","end_time":"15:30"},
        {"title":"准备献血慰问","priority":"important_not_urgent"},
        {"title":"整理本周的阅读笔记","priority":"neither"},
        {"title":"确认本周安排","priority":"important_not_urgent","completed":True}]:
        store.create({**task,"date":date.today().isoformat()})
    board = Board(store,{"port":18765,"token":"test"})
    board.resize(390,320)
    board.show()
    application.processEvents()
    board.grab().save(str(output/"compact-preview.png"))
    editor = TaskEditor(board,store.list()[0])
    editor.description.setPlainText("确认小组分工，整理资料和下一步计划。")
    editor.add_image_files([str(output/"sample-poster.png")])
    editor.show()
    application.processEvents()
    editor.grab().save(str(output/"editor-images-preview.png"))
    editor.accept()
    board.quitting = True
    board.close()
    application.processEvents()
    print("Rendered compact-preview.png and editor-images-preview.png")
