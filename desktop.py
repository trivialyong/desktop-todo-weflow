"""Compact DPI-aware UI. Background alpha never changes text opacity."""
from __future__ import annotations
import ctypes
from datetime import date, timedelta
import json
import logging
from pathlib import Path
import sys
import uuid

BASE = Path(__file__).resolve().parent
if (BASE / ".deps").is_dir():
    sys.path.insert(0, str(BASE / ".deps"))
try:
    from PySide6.QtCore import Qt, QTimer, QRect, QPoint, QUrl, Signal, QBuffer, QIODevice, QSize, QDate, QLocale
    from PySide6.QtGui import QColor, QPainter, QPen, QFont, QAction, QActionGroup, QShortcut, QKeySequence, QDesktopServices, QIcon, QImage, QImageReader, QPixmap, QPalette, QTextCharFormat
    from PySide6.QtWidgets import (
        QApplication, QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
        QLineEdit, QPlainTextEdit, QPushButton, QToolButton, QCheckBox, QComboBox,
        QScrollArea, QMenu, QMessageBox, QSlider, QSpinBox, QFileDialog, QFrame, QCalendarWidget, QSystemTrayIcon, QSizePolicy,
    )
except ImportError as exc:
    raise RuntimeError("缺少界面依赖，请先双击「安装界面依赖.bat」，完成后重新启动便签。") from exc
from store import PRIORITIES, ValidationError, repeat_label
from image_data import image_mime, MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_TASK_IMAGES

TEXT, MUTED, ACCENT = "#ededed", "#969696", "#80aaff"
STYLE = """
QWidget { color: #ededed; selection-color: #ededed; }
QWidget#board, QWidget#rows, QWidget#viewport { background: transparent; }
QDialog { background: #101010; }
QLabel { background: transparent; }
QToolButton { background: transparent; border: none; border-radius: 4px; padding: 3px 6px; }
QToolButton:hover { background: rgba(255,255,255,16); }
QToolButton#view { font-weight: 600; }
QLineEdit, QPlainTextEdit, QComboBox { background: #1b1b1b; border: 1px solid #303030;
    border-radius: 4px; padding: 6px; selection-background-color: #414141; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #777777; }
QLineEdit#quick { background: rgba(255,255,255,9); border: none; padding: 8px 9px; }
QLineEdit#search { background: rgba(255,255,255,9); border: none; padding: 6px 9px; }
QPushButton { background: #252525; border: none; border-radius: 4px; padding: 7px 14px; }
QPushButton:hover { background: #333333; }
QPushButton#save { background: #e5e5e5; color: #080808; }
QPushButton#delete { background: transparent; color: #f08080; padding-left: 0; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 5px; margin: 0; }
QScrollBar::handle:vertical { background: rgba(255,255,255,40); min-height: 25px; border-radius: 2px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 5px; margin: 0; }
QScrollBar::handle:horizontal { background: #454545; min-width: 25px; border-radius: 2px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
QMenu { background: #171717; color: #ededed; border: 1px solid #353535; padding: 5px; }
QMenu::item { padding: 7px 24px 7px 15px; border-radius: 3px; }
QMenu::item:selected { background: #303030; }
QMenu::separator { height: 1px; background: #303030; margin: 4px 8px; }
QComboBox QAbstractItemView { background: #191919; color: #ededed; selection-background-color: #383838; }
QCheckBox { spacing: 7px; background: transparent; }
QCheckBox::indicator { width: 12px; height: 12px; border: 1px solid #969696; border-radius: 3px; background: transparent; }
QCheckBox::indicator:checked { background: #969696; border-color: #969696; }
QToolTip { color: #ededed; background: #202020; border: 1px solid #454545; padding: 5px; }
QSlider::groove:horizontal { background: #393939; height: 4px; border-radius: 2px; }
QSlider::handle:horizontal { background: #eeeeee; width: 12px; margin: -4px 0; border-radius: 6px; }
QSpinBox { background: #202020; border: 1px solid #404040; border-radius: 4px; padding: 5px; }
QFrame#calendarPopup { background: #171717; border: 1px solid #454545; border-radius: 5px; }
QCalendarWidget QWidget#qt_calendar_navigationbar { background: #202020; }
QCalendarWidget QAbstractItemView { background: #171717; color: #ededed;
    selection-background-color: #426592; selection-color: white; border: none; outline: none; }
QWidget#syncPage { background: #101010; }
QTabWidget::pane { background: #101010; border: 1px solid #303030; border-radius: 4px; }
QTabBar::tab { background: #1b1b1b; color: #969696; padding: 9px 16px; border: none; margin-right: 3px; }
QTabBar::tab:selected { background: #303030; color: #ededed; }
QTabBar::tab:hover { color: #ededed; background: #252525; }
QTableWidget { background: #161616; color: #ededed; border: 1px solid #303030;
    selection-background-color: #304464; selection-color: #ffffff; gridline-color: #303030; }
QTableWidget::item { padding: 5px; }
QHeaderView::section { background: #242424; color: #bcbcbc; border: none;
    border-bottom: 1px solid #3a3a3a; padding: 6px; }
QTableCornerButton::section { background: #242424; border: none; }
QDateEdit { background: #1b1b1b; color: #ededed; border: 1px solid #303030;
    border-radius: 4px; padding: 6px; }
QPushButton:disabled, QToolButton:disabled { color: #666666; background: #1a1a1a; }
"""


def create_application():
    existing = QApplication.instance()
    if existing:
        return existing
    if sys.platform == "win32":
        try:
            # Separate this app's taskbar group from other Python programs.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FloatingNotes.Desktop")
            # Must run before any native window. Qt handles monitor DPI changes.
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    application = QApplication([sys.argv[0]])
    application.setApplicationName("悬浮便签")
    application.setApplicationDisplayName("悬浮便签")
    application.setQuitOnLastWindowClosed(False)
    icon_path = BASE/"assets/app.ico"
    application.setWindowIcon(QIcon(str(icon_path if icon_path.exists() else BASE/"assets/app.svg")))
    application.setStyle("Fusion")
    font = QFont("Microsoft YaHei UI", 9)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    application.setFont(font)
    application.setStyleSheet(STYLE)
    return application


def tool(text, callback, tooltip=""):
    widget = QToolButton()
    widget.setText(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(callback)
    widget.setToolTip(tooltip)
    widget.setAccessibleName(tooltip or text)
    return widget


def caption(text):
    label = QLabel(text)
    label.setStyleSheet(f"color:{MUTED};")
    return label


def task_time(task, today=None):
    today = today or date.today()
    day = task["date"]
    if not day:
        return "未设日期"
    day_date = date.fromisoformat(day)
    when = task["start_time"] or ""
    if when and task["end_time"]:
        when += "–" + task["end_time"]
    if day == today.isoformat():
        return when or "今天"
    prefix = "明天" if day_date == today + timedelta(days=1) else (
        f"{day_date.month}/{day_date.day}" if day_date.year == today.year else day)
    return f"{prefix} {when}".strip()


def resized_rect(original, edge, delta, minimum):
    """Fallback geometry, shared by all edges/corners and regression tests."""
    result = QRect(original)
    if edge & Qt.Edge.LeftEdge:
        result.setLeft(min(original.left()+delta.x(), original.right()-minimum.width()+1))
    if edge & Qt.Edge.RightEdge:
        result.setRight(max(original.right()+delta.x(), original.left()+minimum.width()-1))
    if edge & Qt.Edge.TopEdge:
        result.setTop(min(original.top()+delta.y(), original.bottom()-minimum.height()+1))
    if edge & Qt.Edge.BottomEdge:
        result.setBottom(max(original.bottom()+delta.y(), original.top()+minimum.height()-1))
    return result


class EdgeHandle(QWidget):
    def __init__(self, board, edges, cursor):
        super().__init__(board)
        self.board, self.edges = board, edges
        self.setCursor(cursor)
        self.setMouseTracking(True)
        self.setAccessibleName("拖动调整窗口大小")
        self.origin = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = None
            handle = self.board.windowHandle()
            if not handle or not handle.startSystemResize(self.edges):
                self.origin = (event.globalPosition().toPoint(), self.board.geometry())
            event.accept()

    def mouseMoveEvent(self, event):
        if self.origin and event.buttons() & Qt.MouseButton.LeftButton:
            point, rect = self.origin
            self.board.setGeometry(resized_rect(rect, self.edges, event.globalPosition().toPoint()-point,
                                                self.board.minimumSize()))

    def mouseReleaseEvent(self, event):
        self.origin = None


class Header(QWidget):
    def __init__(self, board):
        super().__init__()
        self.board, self.origin = board, None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.view_button = tool("所有 ⌄", board.view_menu, "选择待办范围")
        self.view_button.setObjectName("view")
        layout.addWidget(self.view_button)
        layout.addStretch()
        self.minimize_button = tool("−", board.minimize_to_tray, "隐藏到系统托盘")
        self.minimize_button.setFixedWidth(28)
        layout.addWidget(self.minimize_button)
        self.menu_button = tool("···", board.menu, "菜单")
        self.menu_button.setFixedWidth(28)
        layout.addWidget(self.menu_button)
        self.setFixedHeight(32)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = None
            handle = self.board.windowHandle()
            if not handle or not handle.startSystemMove():
                self.origin = event.globalPosition().toPoint()-self.board.pos()

    def mouseMoveEvent(self, event):
        if self.origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.board.move(event.globalPosition().toPoint()-self.origin)

    def mouseReleaseEvent(self, event):
        self.origin = None


class TaskRow(QWidget):
    edit_requested = Signal(dict)
    toggle_requested = Signal(dict)

    def __init__(self, task):
        super().__init__()
        self.task = task
        self.setFixedHeight(36)
        self.setMinimumWidth(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(task["title"]+" "+task_time(task))
        self.setToolTip(task["title"]+"\n"+(task["date"] or "未设日期")+" "+
                        (task["start_time"] or "")+("–"+task["end_time"] if task["end_time"] else "")+
                        "\n"+PRIORITIES[task["priority"]][0]+
                        ("\n↻ "+repeat_label(task["repeat"]) if task.get("repeat") else "")+
                        ("\n"+task["description"] if task["description"] else ""))
        self.hovered = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.checkbox = QCheckBox(self)
        self.checkbox.setAccessibleName("完成任务："+task["title"])
        self.checkbox.setChecked(task["completed"])
        self.checkbox.setGeometry(6, 10, 18, 18)
        color = MUTED if task["completed"] else PRIORITIES[task["priority"]][1]
        self.checkbox.setStyleSheet(f"QCheckBox::indicator {{border-color:{color};}}")
        self.checkbox.clicked.connect(lambda: self.toggle_requested.emit(self.task))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hovered:
            painter.setBrush(QColor(255,255,255,10))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(self.rect(),4,4)
        painter.setPen(QColor(255,255,255,13))
        painter.drawLine(31,self.height()-1,self.width()-3,self.height()-1)
        when = ("↻ " if self.task.get("repeat") else "") + task_time(self.task)
        time_width = painter.fontMetrics().horizontalAdvance(when)
        right = self.width()-7
        painter.setPen(QColor(MUTED if self.task["completed"] else
                              "#e38b8b" if self.task["date"] and self.task["date"] < date.today().isoformat() else ACCENT))
        painter.drawText(QRect(right-time_width,0,time_width,self.height()),Qt.AlignmentFlag.AlignVCenter,when)
        font = painter.font()
        font.setStrikeOut(self.task["completed"])
        painter.setFont(font)
        painter.setPen(QColor(MUTED if self.task["completed"] else TEXT))
        title_width = max(1,right-time_width-12-31)
        title = painter.fontMetrics().elidedText(self.task["title"],Qt.TextElideMode.ElideRight,title_width)
        painter.drawText(QRect(31,0,title_width,self.height()),Qt.AlignmentFlag.AlignVCenter,title)

    def enterEvent(self,event):
        self.hovered = True
        self.update()

    def leaveEvent(self,event):
        self.hovered = False
        self.update()

    def mouseReleaseEvent(self,event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.edit_requested.emit(self.task)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            self.edit_requested.emit(self.task)
        elif event.key() == Qt.Key.Key_Space:
            self.toggle_requested.emit(self.task)
        else:
            super().keyPressEvent(event)

    def context_menu(self,point):
        menu = QMenu(self)
        menu.addAction("编辑任务",lambda:self.edit_requested.emit(self.task))
        menu.addAction("标为未完成" if self.task["completed"] else "标为已完成",lambda:self.toggle_requested.emit(self.task))
        menu.exec(self.mapToGlobal(point))


def decode_image(data):
    image_mime(data)
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width()*size.height()>MAX_IMAGE_PIXELS:
        raise ValueError("无法读取图片，或图片超过 4000 万像素")
    image = reader.read()
    if image.isNull():
        raise ValueError("图片文件已损坏或格式不受支持")
    return image


def local_image_paths(mime):
    extensions = {".png",".jpg",".jpeg",".webp",".gif",".bmp"}
    return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()
            and Path(url.toLocalFile()).suffix.lower() in extensions] if mime.hasUrls() else []


class ImageNoteEdit(QPlainTextEdit):
    """Keep normal text editing, accepting clipboard images and image-file drops."""
    def __init__(self, editor):
        super().__init__()
        self.editor = editor

    def canInsertFromMimeData(self, mime):
        return mime.hasImage() or bool(local_image_paths(mime)) or super().canInsertFromMimeData(mime)

    def insertFromMimeData(self, mime):
        try:
            if self.editor.import_mime(mime):
                return
        except ValueError as exc:
            QMessageBox.warning(self,"未能添加图片",str(exc))
            return
        super().insertFromMimeData(mime)

    def dragEnterEvent(self,event):
        if local_image_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self,event):
        if local_image_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self,event):
        if local_image_paths(event.mimeData()):
            self.editor.add_image_files(local_image_paths(event.mimeData()))
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class ImageViewer(QDialog):
    def __init__(self,parent,image,name):
        super().__init__(parent)
        self.image = image
        self.scale = 1.0
        self.fit_mode = True
        self.setWindowTitle(name)
        area = self.screen().availableGeometry()
        self.resize(min(780,area.width()-80),min(760,area.height()-100))
        self.setMinimumSize(320,260)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10,10,10,10)
        layout.setSpacing(8)
        bar = QHBoxLayout()
        title = caption(name)
        title.setMinimumWidth(0)
        title.setToolTip(name)
        title.setText(title.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,200))
        bar.addWidget(title,1)
        bar.addWidget(tool("−",lambda:self.zoom(1/1.25),"缩小"))
        self.zoom_label = caption("100%")
        self.zoom_label.setFixedWidth(46)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.addWidget(self.zoom_label)
        bar.addWidget(tool("＋",lambda:self.zoom(1.25),"放大"))
        bar.addWidget(tool("100%",lambda:self.set_scale(1)))
        bar.addWidget(tool("适应窗口",self.fit))
        layout.addLayout(bar)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setAccessibleName("图片预览："+name)
        self.scroll.setWidget(self.picture)
        layout.addWidget(self.scroll,1)
        QShortcut(QKeySequence("Ctrl++"),self,lambda:self.zoom(1.25))
        QShortcut(QKeySequence("Ctrl+-"),self,lambda:self.zoom(1/1.25))
        QTimer.singleShot(0,self.fit)

    def set_scale(self,value,fit=False):
        self.fit_mode = fit
        maximum = min(4,(64_000_000/(self.image.width()*self.image.height()))**0.5)
        self.scale = max(0.01,min(maximum,value))
        size = QSize(max(1,round(self.image.width()*self.scale)),max(1,round(self.image.height()*self.scale)))
        self.picture.setPixmap(QPixmap.fromImage(self.image).scaled(size,Qt.AspectRatioMode.KeepAspectRatio,
                                                                   Qt.TransformationMode.SmoothTransformation))
        self.picture.resize(size)
        self.zoom_label.setText(f"{round(self.scale*100)}%")

    def zoom(self,multiple):
        self.set_scale(self.scale*multiple)

    def fit(self):
        size = self.scroll.viewport().size()
        self.set_scale(min((size.width()-4)/self.image.width(),(size.height()-4)/self.image.height(),1),fit=True)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"scroll") and self.fit_mode:
            QTimer.singleShot(0,self.fit)


class CalendarDateEdit(QLineEdit):
    """Optional ISO date with a click-to-open calendar and normal keyboard input."""
    date_cleared = Signal()

    def __init__(self,text="",parent=None):
        super().__init__(text,parent)
        self.setPlaceholderText("YYYY-MM-DD")
        self.setToolTip("点击选择日期，也可通过键盘输入 YYYY-MM-DD；留空表示不设日期")
        self.calendar_action = self.addAction(QIcon(str(BASE/"assets/chevron-down.svg")),
                                               QLineEdit.ActionPosition.TrailingPosition)
        self.calendar_action.setToolTip("展开日历")
        self.calendar_action.triggered.connect(self.show_calendar)
        self.popup = QFrame(self,Qt.WindowType.Popup)
        self.popup.setObjectName("calendarPopup")
        self.popup.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        layout = QVBoxLayout(self.popup)
        layout.setContentsMargins(7,7,7,7)
        layout.setSpacing(5)
        self.calendar = QCalendarWidget()
        self.calendar.setLocale(QLocale(QLocale.Language.Chinese,QLocale.Country.China))
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setGridVisible(False)
        self.calendar.setAccessibleName("选择任务日期")
        palette = self.calendar.palette()
        for role,color in ((QPalette.ColorRole.Window,"#202020"),(QPalette.ColorRole.Base,"#171717"),
                           (QPalette.ColorRole.AlternateBase,"#222222"),(QPalette.ColorRole.Text,TEXT),
                           (QPalette.ColorRole.WindowText,TEXT),(QPalette.ColorRole.ButtonText,TEXT),
                           (QPalette.ColorRole.Button,"#202020"),
                           (QPalette.ColorRole.Highlight,"#426592"),(QPalette.ColorRole.HighlightedText,"#ffffff")):
            palette.setColor(role,QColor(color))
        self.calendar.setPalette(palette)
        header_format = QTextCharFormat()
        header_format.setBackground(QColor("#202020"))
        header_format.setForeground(QColor("#bcbcbc"))
        self.calendar.setHeaderTextFormat(header_format)
        weekend_format = QTextCharFormat()
        weekend_format.setForeground(QColor("#d89b9b"))
        for day in (Qt.DayOfWeek.Saturday,Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(day,weekend_format)
        for name,text in (("qt_calendar_prevmonth","‹"),("qt_calendar_nextmonth","›")):
            arrow = self.calendar.findChild(QToolButton,name)
            if arrow:
                arrow.setIcon(QIcon())
                arrow.setText(text)
        self.calendar.clicked.connect(self.select_date)
        self.calendar.activated.connect(self.select_date)
        layout.addWidget(self.calendar)
        footer = QHBoxLayout()
        footer.addWidget(tool("今天",lambda:self.select_date(QDate.currentDate())))
        footer.addStretch()
        footer.addWidget(tool("不设日期",self.clear_date))
        layout.addLayout(footer)
        self.popup.setMinimumWidth(290)

    def mouseReleaseEvent(self,event):
        super().mouseReleaseEvent(event)
        if event.button()==Qt.MouseButton.LeftButton:
            self.show_calendar()

    def keyPressEvent(self,event):
        if ((event.key()==Qt.Key.Key_Down and event.modifiers() & Qt.KeyboardModifier.AltModifier)
                or event.key()==Qt.Key.Key_F4):
            self.show_calendar()
            return
        super().keyPressEvent(event)

    def show_calendar(self):
        if self.popup.isVisible():
            return
        selected = QDate.fromString(self.text().strip(),"yyyy-MM-dd")
        self.calendar.setSelectedDate(selected if selected.isValid() else QDate.currentDate())
        self.popup.adjustSize()
        area = self.screen().availableGeometry()
        anchor = self.mapToGlobal(QPoint(0,self.height()+4))
        x = max(area.left(),min(anchor.x(),area.right()-self.popup.width()+1))
        y = anchor.y()
        if y+self.popup.height()>area.bottom()+1:
            y = self.mapToGlobal(QPoint(0,0)).y()-self.popup.height()-4
        self.popup.move(x,max(area.top(),y))
        self.popup.show()
        self.calendar.setFocus()

    def select_date(self,value):
        self.setText(value.toString("yyyy-MM-dd"))
        self.popup.hide()
        self.setFocus()

    def clear_date(self):
        self.clear()
        self.date_cleared.emit()
        self.popup.hide()
        self.setFocus()


class TaskEditor(QDialog):
    def __init__(self,board,task=None,title=""):
        super().__init__(board)
        self.board,self.task = board,task
        data = task or {}
        self.images = [dict(image) for image in data.get("images",[])]
        self.setWindowTitle("编辑待办" if task else "新建待办")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(460,355)
        self.setMinimumSize(400,320)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18,18,18,15)
        layout.setSpacing(12)
        self.title_edit = QLineEdit(data.get("title",title))
        self.title_edit.setPlaceholderText("任务标题")
        self.title_edit.setAccessibleName("任务标题")
        self.title_edit.setMaxLength(200)
        layout.addWidget(self.title_edit)
        self.description = ImageNoteEdit(self)
        self.description.setPlainText(data.get("description",""))
        self.description.setPlaceholderText("内容 / 备注")
        self.description.setAccessibleName("内容与备注")
        layout.addWidget(self.description,1)
        picture_bar = QHBoxLayout()
        picture_bar.setSpacing(5)
        self.picture_caption = caption("图片")
        picture_bar.addWidget(self.picture_caption)
        picture_bar.addStretch()
        picture_bar.addWidget(tool("添加图片",self.choose_images,"添加会议海报等图片"))
        picture_bar.addWidget(tool("粘贴图片",self.paste_image,"从剪贴板粘贴图片"))
        layout.addLayout(picture_bar)
        self.image_strip = QScrollArea()
        self.image_strip.setWidgetResizable(True)
        self.image_strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.image_strip.setFixedHeight(121)
        self.image_body = QWidget()
        self.image_layout = QHBoxLayout(self.image_body)
        self.image_layout.setContentsMargins(0,0,0,0)
        self.image_layout.setSpacing(8)
        self.image_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.image_strip.setWidget(self.image_body)
        layout.addWidget(self.image_strip)
        self.setAcceptDrops(True)
        times = QHBoxLayout()
        times.setSpacing(7)
        self.date_edit = CalendarDateEdit(data.get("date") or (date.today().isoformat() if not task else ""))
        self.date_edit.setAccessibleName("任务日期")
        self.start_edit = QLineEdit(data.get("start_time") or "")
        self.start_edit.setPlaceholderText("开始 HH:MM")
        self.start_edit.setAccessibleName("开始时间")
        self.end_edit = QLineEdit(data.get("end_time") or "")
        self.end_edit.setPlaceholderText("结束 HH:MM")
        self.end_edit.setAccessibleName("结束时间")
        self.date_edit.date_cleared.connect(self.start_edit.clear)
        self.date_edit.date_cleared.connect(self.end_edit.clear)
        for widget,stretch in ((self.date_edit,4),(self.start_edit,3),(self.end_edit,3)):
            widget.setMinimumWidth(0)
            times.addWidget(widget,stretch)
        layout.addLayout(times)
        options = QHBoxLayout()
        options.setSpacing(6)
        for text,offset in (("今天",0),("明天",1)):
            options.addWidget(tool(text,lambda checked=False,d=offset:
                                   self.date_edit.setText((date.today()+timedelta(days=d)).isoformat())))
        options.addWidget(tool("清除时间",self.clear_time))
        options.addStretch()
        self.priority = QComboBox()
        self.priority.setAccessibleName("优先级")
        for key,(name,_,_) in PRIORITIES.items():
            self.priority.addItem(name,key)
        self.priority.setCurrentIndex(self.priority.findData(data.get("priority","important_not_urgent")))
        options.addWidget(self.priority)
        layout.addLayout(options)
        repeat_row = QHBoxLayout()
        self.repeat_combo = QComboBox()
        self.repeat_combo.setAccessibleName("任务重复规则")
        for label, value in (("不重复", None), ("每日重复", "daily"),
                             ("每 X 天重复", "interval"), ("每周指定日期", "weekly")):
            self.repeat_combo.addItem(label, value)
        self.repeat_days = QSpinBox()
        self.repeat_days.setRange(1, 3650)
        self.repeat_days.setSuffix(" 天")
        self.repeat_days.setAccessibleName("重复间隔天数")
        rule = data.get("repeat") or {}
        self.repeat_days.setValue(rule.get("days", 2))
        repeat_row.addWidget(self.repeat_combo)
        repeat_row.addWidget(self.repeat_days)
        repeat_row.addStretch()
        layout.addLayout(repeat_row)
        self.weekday_widget = QWidget()
        weekdays = QHBoxLayout(self.weekday_widget)
        weekdays.setContentsMargins(0, 0, 0, 0)
        weekdays.setSpacing(8)
        self.weekday_boxes = []
        for number, name in enumerate("一二三四五六日"):
            box = QCheckBox(name)
            box.setAccessibleName("每周" + name)
            box.setChecked(number in rule.get("weekdays", [date.today().weekday()]))
            weekdays.addWidget(box)
            self.weekday_boxes.append(box)
        layout.addWidget(self.weekday_widget)
        self.repeat_hint = caption("到下一次计划日期自动恢复未完成；错过多期时合并到最近一期。")
        self.repeat_hint.setWordWrap(True)
        layout.addWidget(self.repeat_hint)
        self.repeat_combo.currentIndexChanged.connect(self.update_repeat_controls)
        self.repeat_combo.setCurrentIndex(max(0, self.repeat_combo.findData(rule.get("frequency"))))
        self.update_repeat_controls()
        footer = QHBoxLayout()
        self.completed_box = QCheckBox("已完成")
        self.completed_box.setChecked(data.get("completed",False))
        footer.addWidget(self.completed_box)
        if task:
            delete_button = QPushButton("删除")
            delete_button.setObjectName("delete")
            delete_button.clicked.connect(self.delete)
            footer.addWidget(delete_button)
        footer.addStretch()
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        footer.addWidget(cancel_button)
        save_button = QPushButton("保存")
        save_button.setObjectName("save")
        save_button.setDefault(True)
        save_button.clicked.connect(self.save)
        footer.addWidget(save_button)
        layout.addLayout(footer)
        QShortcut(QKeySequence("Ctrl+Return"),self,self.save)
        self.initial = self.snapshot()
        self.initial_images = self.image_signature()
        self.rebuild_images()
        if self.images:
            self.resize(500,495)
        self.title_edit.setFocus()

    def update_repeat_controls(self):
        frequency = self.repeat_combo.currentData()
        self.repeat_days.setVisible(frequency == "interval")
        self.weekday_widget.setVisible(frequency == "weekly")
        self.repeat_hint.setVisible(bool(frequency))

    def repeat_rule(self):
        frequency = self.repeat_combo.currentData()
        if not frequency:
            return None
        rule = {"frequency": frequency}
        if frequency == "interval":
            rule["days"] = self.repeat_days.value()
        elif frequency == "weekly":
            rule["weekdays"] = [d for d, box in enumerate(self.weekday_boxes) if box.isChecked()]
        return rule

    def image_signature(self):
        return tuple(image["id"] for image in self.images)

    def choose_images(self):
        paths,_ = QFileDialog.getOpenFileNames(self,"添加图片","",
            "图片 (*.png *.jpg *.jpeg *.webp *.gif *.bmp);;所有文件 (*)")
        self.add_image_files(paths)

    def add_image_files(self, paths):
        errors = []
        for path in paths:
            try:
                source = Path(path)
                if source.stat().st_size>MAX_IMAGE_BYTES:
                    raise ValueError("图片超过 10 MB")
                self.add_image_bytes(source.read_bytes(),source.name)
            except (OSError,ValueError) as exc:
                errors.append(f"{Path(path).name}：{exc}")
        if errors:
            QMessageBox.warning(self,"部分图片未添加","\n".join(errors[:5]))

    def add_image_bytes(self, data, name="图片.png"):
        if len(self.images)>=MAX_TASK_IMAGES:
            raise ValueError(f"每个任务最多添加 {MAX_TASK_IMAGES} 张图片")
        image_mime(data)
        decode_image(data)  # Decode before staging; broken or huge files never enter the database.
        was_empty = not self.images
        self.images.append({"id":str(uuid.uuid4()),"name":name[:200],"data":data})
        self.rebuild_images()
        if was_empty:
            screen = self.screen().availableGeometry()
            self.resize(self.width(),min(self.height()+120,screen.height()-80))

    def import_mime(self, mime):
        if mime.hasImage():
            image = QImage(mime.imageData())
            if image.isNull() or image.width()*image.height()>MAX_IMAGE_PIXELS:
                raise ValueError("图片无效或像素过大")
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            image.save(buffer,"PNG")
            self.add_image_bytes(bytes(buffer.data()),"粘贴图片.png")
            return True
        paths = local_image_paths(mime)
        if paths:
            self.add_image_files(paths)
            return True
        return False

    def paste_image(self):
        try:
            if not self.import_mime(QApplication.clipboard().mimeData()):
                QMessageBox.information(self,"粘贴图片","剪贴板中没有图片。可复制图片后粘贴，或使用「添加图片」。")
        except ValueError as exc:
            QMessageBox.warning(self,"未能添加图片",str(exc))

    def image_bytes(self, image):
        if "data" in image:
            return image["data"]
        return self.board.store.get_image(image["id"])["data"]

    def rebuild_images(self):
        while self.image_layout.count():
            widget = self.image_layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.picture_caption.setText("图片"+(f" · {len(self.images)}" if self.images else ""))
        self.image_strip.setVisible(bool(self.images))
        for image in self.images:
            card = QWidget()
            card.setFixedSize(105,102)
            layout = QVBoxLayout(card)
            layout.setContentsMargins(0,0,0,0)
            layout.setSpacing(3)
            thumb = QToolButton()
            thumb.setFixedSize(105,76)
            thumb.setIconSize(QSize(101,72))
            thumb.setStyleSheet("background:#202020; border:1px solid #303030; border-radius:5px; padding:0;")
            thumb.setToolTip(image["name"]+" · 点击查看大图")
            thumb.setAccessibleName("查看图片："+image["name"])
            try:
                thumb.setIcon(QIcon(QPixmap.fromImage(decode_image(self.image_bytes(image)))))
            except (ValueError,KeyError):
                thumb.setText("图片不可用")
            thumb.clicked.connect(lambda checked=False,item=image:self.preview_image(item))
            layout.addWidget(thumb)
            bottom = QHBoxLayout()
            bottom.setContentsMargins(0,0,0,0)
            bottom.setSpacing(0)
            name = caption(image["name"])
            name.setToolTip(image["name"])
            name.setFixedWidth(78)
            name.setText(name.fontMetrics().elidedText(image["name"],Qt.TextElideMode.ElideRight,78))
            bottom.addWidget(name)
            remove = tool("×",lambda checked=False,item_id=image["id"]:self.remove_image(item_id),"移除图片（保存后生效）")
            remove.setFixedSize(23,20)
            bottom.addWidget(remove)
            layout.addLayout(bottom)
            self.image_layout.addWidget(card)

    def remove_image(self, image_id):
        self.images = [image for image in self.images if image["id"]!=image_id]
        self.rebuild_images()

    def preview_image(self, image):
        try:
            viewer = ImageViewer(self,decode_image(self.image_bytes(image)),image["name"])
        except (KeyError,ValueError) as exc:
            QMessageBox.warning(self,"无法打开图片",str(exc))
            return
        viewer.exec()

    def dragEnterEvent(self,event):
        if local_image_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self,event):
        paths = local_image_paths(event.mimeData())
        if paths:
            self.add_image_files(paths)
            event.acceptProposedAction()

    def clear_time(self):
        for widget in (self.date_edit,self.start_edit,self.end_edit):
            widget.clear()

    def snapshot(self):
        return {"title":self.title_edit.text(),"description":self.description.toPlainText(),
                "date":self.date_edit.text().strip() or None,"start_time":self.start_edit.text().strip() or None,
                "end_time":self.end_edit.text().strip() or None,"priority":self.priority.currentData(),
                "completed":self.completed_box.isChecked(), "repeat": self.repeat_rule()}

    def save(self):
        try:
            self.board.store.save_with_images(self.snapshot(),self.images,
                self.task["id"] if self.task else None,self.task["updated_at"] if self.task else None)
        except (ValidationError,KeyError) as exc:
            QMessageBox.warning(self,"未能保存",str(exc) if not isinstance(exc,KeyError) else "任务已被删除")
            return False
        except Exception:
            logging.exception("Task or image save failed")
            QMessageBox.warning(self,"未能保存","任务与图片没有保存成功，请检查磁盘空间和数据目录中的 app.log。当前编辑仍保留。")
            return False
        self.board.refresh(force=True)
        self.accept()
        return True

    def reject(self):
        if self.snapshot() != self.initial or self.image_signature()!=self.initial_images:
            answer = QMessageBox.question(self,"放弃修改","修改尚未保存，确定放弃？",
                                          QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Discard:
                return
        super().reject()

    def delete(self):
        if QMessageBox.question(self,"删除任务","确定删除？删除后可在菜单中撤销。") == QMessageBox.StandardButton.Yes:
            self.board.remove(self.task["id"])
            self.accept()


class Board(QWidget):
    def __init__(self,store,config,api_error=None):
        super().__init__()
        self.store,self.config,self.api_error = store,config,api_error
        self.tasks,self.fingerprint = [],None
        self.view = store.get_setting("compact_view","所有")
        if self.view not in ("所有","今天","未来七天"):
            self.view = "所有"
        self.show_done = store.get_setting("show_done",True)
        self.completed_collapsed = store.get_setting("completed_collapsed",True)
        self.pinned = store.get_setting("pinned",True)
        self.background_opacity = max(0.1,min(1.0,float(store.get_setting("background_opacity",0.82))))
        self.last_deleted = None
        self.quitting = False
        self.hidden_to_tray = False
        self.dialogs,self.rows = [],[]
        self.setObjectName("board")
        self.setWindowTitle("悬浮便签")
        self.setWindowFlags(Qt.WindowType.Window|Qt.WindowType.FramelessWindowHint|
                            (Qt.WindowType.WindowStaysOnTopHint if self.pinned else Qt.WindowType.Widget))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(300,180)
        # Qt uses device-independent pixels. Old Tk geometry was bitmap-scaled.
        geometry = store.get_setting("compact_geometry")
        self.resize(390,350)
        if isinstance(geometry,list) and len(geometry)==4:
            self.setGeometry(*map(int,geometry))
        else:
            area = QApplication.primaryScreen().availableGeometry()
            self.move(area.right()-self.width()-24,area.top()+80)
        self.ensure_visible()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13,7,13,9)
        layout.setSpacing(7)
        self.header = Header(self)
        self.header.view_button.setText(self.view+" ⌄")
        layout.addWidget(self.header)
        self.quick_entry = QLineEdit()
        self.quick_entry.setObjectName("quick")
        self.quick_entry.setPlaceholderText("＋ 添加任务")
        self.quick_entry.setAccessibleName("添加任务，回车保存")
        self.quick_entry.returnPressed.connect(self.quick_add)
        layout.addWidget(self.quick_entry)
        self.search_entry = QLineEdit()
        self.search_entry.setObjectName("search")
        self.search_entry.setPlaceholderText("搜索任务，Esc 收起")
        self.search_entry.setAccessibleName("搜索任务")
        self.search_entry.textChanged.connect(self.render)
        self.search_entry.hide()
        layout.addWidget(self.search_entry)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setObjectName("viewport")
        self.body = QWidget()
        self.body.setObjectName("rows")
        self.row_layout = QVBoxLayout(self.body)
        self.row_layout.setContentsMargins(0,0,0,0)
        self.row_layout.setSpacing(0)
        self.row_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll,1)
        self.toast_label = QLabel()
        self.toast_label.setStyleSheet("background:#222222; border-radius:4px; padding:5px 8px;")
        self.toast_label.hide()
        layout.addWidget(self.toast_label)
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.toast_label.hide)
        self.geometry_timer = QTimer(self)
        self.geometry_timer.setSingleShot(True)
        self.geometry_timer.timeout.connect(self.save_geometry)
        self.handles = []
        for edges,cursor in (
            (Qt.Edge.LeftEdge,Qt.CursorShape.SizeHorCursor),(Qt.Edge.RightEdge,Qt.CursorShape.SizeHorCursor),
            (Qt.Edge.TopEdge,Qt.CursorShape.SizeVerCursor),(Qt.Edge.BottomEdge,Qt.CursorShape.SizeVerCursor),
            (Qt.Edge.LeftEdge|Qt.Edge.TopEdge,Qt.CursorShape.SizeFDiagCursor),
            (Qt.Edge.RightEdge|Qt.Edge.TopEdge,Qt.CursorShape.SizeBDiagCursor),
            (Qt.Edge.LeftEdge|Qt.Edge.BottomEdge,Qt.CursorShape.SizeBDiagCursor),
            (Qt.Edge.RightEdge|Qt.Edge.BottomEdge,Qt.CursorShape.SizeFDiagCursor)):
            self.handles.append(EdgeHandle(self,edges,cursor))
        self.position_handles()
        for key,callback in (("Ctrl+N",self.edit_quick),("Ctrl+F",self.open_search),
                              ("Ctrl+Q",self.quit_app),("Escape",self.close_search),("Ctrl+Z",self.undo)):
            shortcut = QShortcut(QKeySequence(key),self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(callback)
        self.refresh(force=True)
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll)
        self.poll_timer.start(1500)
        self.tray = QSystemTrayIcon(QApplication.windowIcon(), self)
        self.tray.setToolTip("悬浮便签 · 桌面日程")
        self.tray_menu = QMenu()
        self.tray_menu.addAction("显示便签", self.restore_window)
        self.tray_menu.addAction("新建任务", self.new_from_tray)
        self.tray_menu.addAction("隐藏到托盘", self.minimize_to_tray)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("退出", self.quit_app)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self.tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.configure_taskbar()
        from windows_app import DesktopAnchor
        self.desktop_anchor = DesktopAnchor()
        self.anchor_desktop()
        self.desktop_timer = QTimer(self)
        self.desktop_timer.timeout.connect(self.anchor_desktop)
        self.desktop_timer.start(2000)
        from sync_ui import SyncController
        self.sync_controller = SyncController(self)

    def configure_taskbar(self):
        if sys.platform == "win32":
            try:
                from windows_app import configure_window
                configure_window(int(self.winId()))
            except Exception:
                logging.exception("Taskbar identity setup failed")

    def anchor_desktop(self):
        if sys.platform == "win32" and not self.quitting:
            try:
                self.desktop_anchor.attach(int(self.winId()))
            except OSError:
                logging.exception("Desktop residency setup failed")

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "desktop_anchor"):
            self.anchor_desktop()

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_window()

    def restore_window(self):
        self.hidden_to_tray = False
        self.showNormal()
        self.ensure_visible()
        self.raise_()
        self.activateWindow()
        for dialog in self.dialogs:
            if dialog.property("restore_from_tray"):
                dialog.setProperty("restore_from_tray", False)
                dialog.show()
                dialog.raise_()

    def new_from_tray(self):
        self.restore_window()
        self.edit_quick()

    def minimize_to_tray(self):
        self.hidden_to_tray = True
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            self.save_geometry()
            for dialog in self.dialogs:
                if dialog.isVisible():
                    dialog.hide()
                    dialog.setProperty("restore_from_tray", True)
            self.hide()
        else:
            self.showMinimized()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and self.isMinimized():
            # Explorer's Show Desktop must not turn the resident board into
            # an intentionally hidden tray window. Only our explicit hide does.
            if hasattr(self, "desktop_anchor") and not self.hidden_to_tray and not self.quitting:
                QTimer.singleShot(0, self.restore_desktop_board)

    def restore_desktop_board(self):
        if not self.hidden_to_tray and not self.quitting:
            self.showNormal()
            self.anchor_desktop()

    def quit_app(self):
        self.quitting = True
        if self.close():
            QApplication.instance().quit()
        else:
            self.quitting = False

    def ensure_visible(self):
        screens = QApplication.screens()
        if not any(screen.availableGeometry().intersects(self.geometry()) for screen in screens):
            self.move(screens[0].availableGeometry().topLeft()+QPoint(30,30))

    def paintEvent(self,event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(),QColor(0,0,0,0))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setBrush(QColor(0,0,0,round(self.background_opacity*255)))
        painter.setPen(QPen(QColor(255,255,255,25),1))
        painter.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),7,7)

    def position_handles(self):
        if not hasattr(self,"handles"):
            return
        w,h,e = self.width(),self.height(),6
        boxes = [(0,e,e,h-2*e),(w-e,e,e,h-2*e),(e,0,w-2*e,e),(e,h-e,w-2*e,e),
                 (0,0,e,e),(w-e,0,e,e),(0,h-e,e,e),(w-e,h-e,e,e)]
        for handle,box in zip(self.handles,boxes):
            handle.setGeometry(*box)
            handle.raise_()

    def resizeEvent(self,event):
        self.position_handles()
        self.schedule_geometry_save()
        super().resizeEvent(event)

    def moveEvent(self,event):
        self.schedule_geometry_save()
        super().moveEvent(event)

    def schedule_geometry_save(self):
        if hasattr(self,"geometry_timer") and not self.isMinimized():
            self.geometry_timer.start(400)

    def save_geometry(self):
        if not self.isMinimized():
            rect = self.geometry()
            self.store.set_setting("compact_geometry",[rect.x(),rect.y(),rect.width(),rect.height()])

    def closeEvent(self,event):
        if not self.quitting and QSystemTrayIcon.isSystemTrayAvailable():
            self.minimize_to_tray()
            event.ignore()
            return
        for dialog in list(self.dialogs):
            if dialog.property("restore_from_tray"):
                dialog.show()
            if dialog.isVisible():
                dialog.close()
                if dialog.isVisible():
                    event.ignore()
                    return
        self.poll_timer.stop()
        self.desktop_timer.stop()
        self.sync_controller.shutdown()
        self.geometry_timer.stop()
        self.save_geometry()
        self.tray.hide()
        super().closeEvent(event)

    def in_view(self,task):
        today = date.today().isoformat()
        if self.view=="今天":
            return bool(task["date"] and (task["date"]==today or (task["date"]<today and not task["completed"])))
        if self.view=="未来七天":
            return bool(task["date"] and today<=task["date"]<=(date.today()+timedelta(days=6)).isoformat())
        return True

    def set_view(self,view):
        self.view = view
        self.store.set_setting("compact_view",view)
        self.header.view_button.setText(view+" ⌄")
        self.render()

    def render(self,*_):
        position = self.scroll.verticalScrollBar().value()
        while self.row_layout.count():
            widget = self.row_layout.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.rows = []
        query = self.search_entry.text().strip().casefold()
        tasks = [task for task in self.tasks if self.in_view(task) and (self.show_done or not task["completed"])
                 and (not query or query in (task["title"]+"\n"+task["description"]).casefold())]
        tasks.sort(key=lambda t:(t["completed"],t["date"] or "9999",t["start_time"] or "99:99",t["created_at"]))
        pending = [task for task in tasks if not task["completed"]]
        completed = [task for task in tasks if task["completed"]]
        self.completed_toggle = None
        for task in pending:
            row = TaskRow(task)
            row.edit_requested.connect(self.edit)
            row.toggle_requested.connect(self.toggle_task)
            self.row_layout.addWidget(row)
            self.rows.append(row)
        if completed:
            collapsed = self.completed_collapsed and not query
            self.completed_toggle = tool(("▸" if collapsed else "▾") + f" 已完成 ({len(completed)})",
                self.toggle_completed, "展开或折叠已完成任务")
            self.completed_toggle.setStyleSheet(f"QToolButton {{ color:{MUTED}; text-align:left; padding:8px 3px; }}")
            self.completed_toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.row_layout.addWidget(self.completed_toggle)
            if not collapsed:
                for task in completed:
                    row = TaskRow(task)
                    row.edit_requested.connect(self.edit)
                    row.toggle_requested.connect(self.toggle_task)
                    self.row_layout.addWidget(row)
                    self.rows.append(row)
        if not tasks:
            empty = caption("没有匹配的任务" if query else "暂无待办")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0,24,0,24)
            self.row_layout.addWidget(empty)
        self.scroll.verticalScrollBar().setValue(position)

    def refresh(self,force=False):
        tasks = self.store.list()
        fingerprint = json.dumps(tasks,ensure_ascii=False)+date.today().isoformat()
        if force or self.fingerprint!=fingerprint:
            self.tasks,self.fingerprint = tasks,fingerprint
            self.render()

    def poll(self):
        try:
            self.refresh()
        except Exception:
            logging.exception("Desktop refresh failed")
            self.toast("读取失败，请查看数据目录中的日志")

    def show_dialog(self,dialog):
        self.dialogs.append(dialog)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda:self.dialogs.remove(dialog) if dialog in self.dialogs else None)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def run_menu_action(self, callback):
        try:
            callback()
        except Exception:
            logging.exception("Menu action failed")
            self.toast("未能打开，请查看数据目录中的 app.log")

    def deferred_action(self, menu, text, callback):
        action = menu.addAction(text)
        action.triggered.connect(lambda checked=False: QTimer.singleShot(0, lambda: self.run_menu_action(callback)))
        return action

    def edit(self,task=None):
        current = self.store.get(task["id"]) if task else None
        if task and not current:
            self.refresh(force=True)
            return
        return self.show_dialog(TaskEditor(self,current))

    def edit_quick(self):
        return self.show_dialog(TaskEditor(self,title=self.quick_entry.text()))

    def quick_add(self):
        title = self.quick_entry.text().strip()
        if not title:
            return
        try:
            self.store.create({"title":title,"date":date.today().isoformat()})
        except ValidationError as exc:
            QMessageBox.warning(self,"未能添加",str(exc))
            return
        self.quick_entry.clear()
        self.refresh(force=True)

    def toggle_task(self,task):
        try:
            self.store.update(task["id"],{"completed":not task["completed"]},task["updated_at"])
        except (KeyError,ValidationError):
            self.toast("任务已发生变化，请重试")
        self.refresh(force=True)

    def remove(self,task_id):
        try:
            self.store.delete(task_id)
        except KeyError:
            self.refresh(force=True)
            return
        self.last_deleted = task_id
        self.refresh(force=True)
        self.toast("已删除 · Ctrl+Z 或菜单撤销")

    def undo(self):
        if self.last_deleted:
            self.store.restore(self.last_deleted)
            self.last_deleted = None
            self.refresh(force=True)
            self.toast("已恢复任务")

    def toast(self,text):
        self.toast_label.setText(text)
        self.toast_label.show()
        self.toast_timer.start(3500)

    def open_search(self):
        self.search_entry.show()
        self.search_entry.setFocus()

    def close_search(self):
        self.search_entry.clear()
        self.search_entry.hide()
        self.quick_entry.setFocus()

    def view_menu(self):
        menu = QMenu(self)
        group = QActionGroup(menu)
        for view in ("所有","今天","未来七天"):
            action = QAction(view,menu,checkable=True)
            action.setChecked(view==self.view)
            group.addAction(action)
            action.triggered.connect(lambda checked=False,v=view:self.set_view(v))
            menu.addAction(action)
        menu.exec(self.header.view_button.mapToGlobal(QPoint(0,self.header.view_button.height())))

    def create_menu(self):
        menu = QMenu(self)
        menu.addAction("新建任务    Ctrl+N",self.edit_quick)
        menu.addAction("搜索任务    Ctrl+F",self.open_search)
        menu.addSeparator()
        done = menu.addAction("显示已完成")
        done.setCheckable(True)
        done.setChecked(self.show_done)
        done.triggered.connect(self.set_show_done)
        pin = menu.addAction("窗口置顶")
        pin.setCheckable(True)
        pin.setChecked(self.pinned)
        pin.triggered.connect(self.set_pinned)
        menu.addAction("背景透明度…",self.opacity_dialog)
        menu.addAction("每日便签…",self.daily_note)
        undo = menu.addAction("撤销删除    Ctrl+Z",self.undo)
        undo.setEnabled(self.last_deleted is not None)
        menu.addSeparator()
        self.deferred_action(menu, "微信群扫描…", self.wechat_sync)
        menu.addAction("Agent 接口…"+("（离线）" if self.api_error else ""),self.api_info)
        self.deferred_action(menu, "打开数据目录", self.open_data_directory)
        menu.addSeparator()
        menu.addAction("隐藏到系统托盘",self.minimize_to_tray)
        startup = menu.addAction("开机启动（登录后隐藏到托盘）")
        startup.setCheckable(True)
        from windows_app import startup_enabled
        startup.setChecked(startup_enabled())
        startup.triggered.connect(self.set_startup)
        menu.addAction("退出    Ctrl+Q",self.quit_app)
        return menu

    def menu(self):
        menu = self.create_menu()
        menu.exec(self.header.menu_button.mapToGlobal(QPoint(0,self.header.menu_button.height())))
        menu.deleteLater()

    def wechat_sync(self):
        from sync_ui import WechatSyncDialog
        for dialog in self.dialogs:
            if isinstance(dialog, WechatSyncDialog):
                dialog.show()
                dialog.raise_()
                dialog.activateWindow()
                return dialog
        return self.show_dialog(WechatSyncDialog(self))

    def open_data_directory(self):
        from windows_app import open_local_path
        try:
            open_local_path(self.store.path.parent)
        except OSError as exc:
            logging.exception("Data directory launch failed")
            QMessageBox.warning(self, "无法打开数据目录", str(exc))

    def set_startup(self, enabled):
        try:
            from windows_app import set_startup
            set_startup(enabled)
            self.toast("已开启开机启动" if enabled else "已关闭开机启动")
        except Exception as exc:
            QMessageBox.warning(self, "开机启动设置失败", str(exc))

    def set_show_done(self,value):
        self.show_done = bool(value)
        self.store.set_setting("show_done",self.show_done)
        self.render()

    def toggle_completed(self):
        self.completed_collapsed = not self.completed_collapsed
        self.store.set_setting("completed_collapsed", self.completed_collapsed)
        self.render()

    def set_pinned(self,value):
        self.pinned = bool(value)
        self.store.set_setting("pinned",self.pinned)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,self.pinned)
        self.show()
        self.configure_taskbar()
        self.anchor_desktop()

    def set_background_opacity(self,percentage):
        self.background_opacity = max(0.1,min(1,percentage/100))
        self.store.set_setting("background_opacity",self.background_opacity)
        self.update()

    def opacity_dialog(self):
        win = QDialog(self)
        win.setWindowTitle("背景透明度")
        win.resize(330,115)
        layout = QVBoxLayout(win)
        layout.setContentsMargins(18,14,18,16)
        layout.addWidget(caption("纯黑背景 · 文字保持不透明"))
        row = QHBoxLayout()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(10,100)
        slider.setAccessibleName("黑色背景不透明度")
        spin = QSpinBox()
        spin.setRange(10,100)
        spin.setSuffix(" %")
        spin.setAccessibleName("背景不透明度百分比")
        slider.setValue(round(self.background_opacity*100))
        spin.setValue(slider.value())
        slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(slider.setValue)
        slider.valueChanged.connect(self.set_background_opacity)
        row.addWidget(slider,1)
        row.addWidget(spin)
        layout.addLayout(row)
        return self.show_dialog(win)

    def daily_note(self):
        win = QDialog(self)
        win.setWindowTitle("每日便签")
        win.resize(420,310)
        layout = QVBoxLayout(win)
        row = QHBoxLayout()
        day = QLineEdit(date.today().isoformat())
        day.setAccessibleName("便签日期")
        row.addWidget(day)
        load_button = QPushButton("切换日期")
        row.addWidget(load_button)
        layout.addLayout(row)
        state = {"day":day.text()}
        text = QPlainTextEdit(self.store.note(state["day"]))
        layout.addWidget(text,1)

        def save():
            self.store.note(state["day"],text.toPlainText())

        def load():
            try:
                if date.fromisoformat(day.text()).isoformat()!=day.text():
                    raise ValueError()
            except ValueError:
                QMessageBox.warning(win,"日期格式","请填写 YYYY-MM-DD 格式的日期")
                return
            save()
            state["day"] = day.text()
            text.setPlainText(self.store.note(state["day"]))

        load_button.clicked.connect(load)
        save_button = QPushButton("保存并关闭")
        save_button.clicked.connect(lambda:(save(),win.accept()))
        layout.addWidget(save_button,alignment=Qt.AlignmentFlag.AlignRight)
        win.finished.connect(save)
        return self.show_dialog(win)

    def api_info(self):
        win = QDialog(self)
        win.setWindowTitle("Agent 接口")
        win.resize(440,245)
        layout = QVBoxLayout(win)
        layout.setContentsMargins(18,18,18,18)
        status = "接口启动失败："+str(self.api_error) if self.api_error else f"http://127.0.0.1:{self.config['port']}"
        message = QLabel(status+"\n\nPOST /api/tasks/batch\nAuthorization: Bearer <token>\n\n相同 source + external_id 自动更新原任务。")
        message.setWordWrap(True)
        message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(message)
        row = QHBoxLayout()
        copy = QPushButton("复制接口密钥")
        copy.clicked.connect(lambda:(QApplication.clipboard().setText(self.config["token"]),copy.setText("已复制")))
        row.addWidget(copy)
        docs = QPushButton("接口文档")
        docs.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(BASE/"API.md"))))
        row.addWidget(docs)
        layout.addLayout(row)
        return self.show_dialog(win)
