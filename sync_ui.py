"""Qt settings, background scanning and task review for the WeChat integration."""
from collections import Counter
from datetime import date, datetime, timedelta
import threading
import time
import sqlite3

from PySide6.QtCore import QObject, Qt, QTimer, Signal, QDate
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QTabWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget)

from store import PRIORITIES, ValidationError
from sync_secrets import KeyVault
from wechat_sync import (Cancelled, CONTEXT_TOKENS, DEFAULT_RULES, DeepSeekClient,
    ScanRepository, SyncError, collect_messages, message_source, load_settings, scan, validate_settings)


class SyncController(QObject):
    progress = Signal(str)
    completed = Signal(str, object)
    failed = Signal(str, str)
    busy_changed = Signal(bool)

    def __init__(self, board, vault=None):
        super().__init__(board)
        self.board, self.store = board, board.store
        self.vault = vault or KeyVault(board.store.path.parent)
        self.repository = ScanRepository(self.store)
        self.busy = False
        self.closed = False
        self.cancel_event = threading.Event()
        self.thread = None
        self.last_auto = 0
        self.auto_job = False
        self.last_run = None
        self.last_status = "尚未扫描"
        self.completed.connect(self.on_completed)
        self.failed.connect(self.on_failed)
        self.progress.connect(self.on_progress)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.maybe_auto_scan)
        self.timer.start(30000)

    def on_progress(self, message):
        self.last_status = message

    def emit_safely(self, signal, *args):
        if self.closed:
            return
        try:
            signal.emit(*args)
        except RuntimeError:
            pass

    def run(self, kind, operation, auto=False):
        if self.busy or self.closed:
            return False
        self.busy = True
        self.auto_job = auto
        self.cancel_event = threading.Event()
        self.busy_changed.emit(True)

        def worker():
            try:
                value = operation(self.cancel_event, lambda message: self.emit_safely(self.progress, message))
                self.emit_safely(self.completed, kind, value)
            except (SyncError, ValidationError, OSError) as exc:
                self.emit_safely(self.failed, kind, str(exc))
            except Exception:
                # Deliberately keep raw CLI/model responses and keys out of logs.
                self.emit_safely(self.failed, kind, "扫描操作失败，未写入日程。请检查连接与配置后重试。")
        self.thread = threading.Thread(target=worker, name="wechat-scan", daemon=True)
        self.thread.start()
        return True

    def start_scan(self, first_day, last_day, settings=None, auto=False):
        settings = settings or load_settings(self.store)
        self.last_auto = time.monotonic()
        return self.run("scan", lambda cancel, progress: scan(self.store, settings, self.vault.load(),
                        first_day, last_day, cancel, progress), auto=auto)

    def on_completed(self, kind, result):
        self.busy = False
        self.busy_changed.emit(False)
        if kind == "scan":
            self.last_run = result
            count = len(result["result"]["tasks"])
            self.last_status = f"扫描完成：{count} 项待核对" + ("（复用缓存）" if result.get("cached") else "")
            if self.auto_job and result.get("cached") and result["status"] == "imported":
                self.last_status = "消息和规则未变化，已保留上次核对结果"
            elif self.auto_job and load_settings(self.store)["auto_write"] and count and not result["result"]["warnings"]:
                try:
                    self.repository.apply(result["id"], [task["external_id"] for task in result["result"]["tasks"]])
                    self.last_status = f"自动扫描完成，已同步 {count} 项"
                    self.board.refresh(force=True)
                except (SyncError, ValidationError, OSError, sqlite3.Error):
                    self.last_status = "自动写入失败，扫描结果已保留，请在微信群扫描中核对"
            if self.auto_job:
                self.board.toast(self.last_status)
        else:
            self.last_status = ("微信连接正常" if kind == "status" else "群聊列表已读取" if kind == "chats"
                else f"已读取 {len(result['messages'])} 条消息（未调用 AI）" if kind == "messages" else str(result))
        self.auto_job = False

    def on_failed(self, kind, error):
        self.busy = False
        self.busy_changed.emit(False)
        self.last_status = error
        if self.auto_job:
            self.board.toast("微信扫描未完成，请在「微信群扫描」查看原因")
        self.auto_job = False

    def maybe_auto_scan(self):
        if self.busy or self.closed:
            return
        settings = load_settings(self.store)
        minutes = settings["auto_minutes"]
        if not minutes or time.monotonic() - self.last_auto < minutes * 60:
            return
        if not self.vault.exists() or not any(group["enabled"] for group in settings["groups"]):
            return
        today = date.today()
        self.start_scan((today-timedelta(days=settings["auto_days"]-1)).isoformat(), today.isoformat(), settings, auto=True)

    def cancel(self):
        self.cancel_event.set()
        self.progress.emit("正在取消；等待当前网络请求结束后停止，结果不会写入日程…")

    def shutdown(self):
        self.closed = True
        self.cancel_event.set()
        self.timer.stop()


def label(text):
    widget = QLabel(text)
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def button(text, callback):
    widget = QPushButton(text)
    widget.clicked.connect(callback)
    return widget


def readonly_table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(34)
    table.setShowGrid(False)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def tab_page():
    page = QWidget()
    page.setObjectName("syncPage")
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    return page


class GroupPicker(QDialog):
    def __init__(self, parent, chats):
        super().__init__(parent)
        self.chats = chats
        self.setWindowTitle("从微信选择群聊")
        self.resize(620, 470)
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索群名或备注")
        self.search.setAccessibleName("搜索可选微信群聊")
        self.search.textChanged.connect(self.filter_rows)
        layout.addWidget(self.search)
        self.table = readonly_table(["选择", "群名 / 个人备注", "群 ID"])
        self.table.setRowCount(len(chats))
        for row, chat in enumerate(chats):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, item)
            self.table.setItem(row, 1, QTableWidgetItem(chat.get("displayName") or chat["id"]))
            self.table.setItem(row, 2, QTableWidgetItem(chat["id"]))
        self.table.setColumnWidth(0, 48)
        self.table.setColumnWidth(1, 260)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("取消", self.reject))
        row.addWidget(button("添加所选群聊", self.accept))
        layout.addLayout(row)

    def filter_rows(self, query):
        query = query.casefold().strip()
        for row, chat in enumerate(self.chats):
            self.table.setRowHidden(row, query not in (chat.get("displayName", "") + chat["id"]).casefold())

    def selected(self):
        return [chat for row, chat in enumerate(self.chats)
                if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]


class WechatSyncDialog(QDialog):
    def __init__(self, board):
        super().__init__(board)
        self.board, self.controller, self.store = board, board.sync_controller, board.store
        self.current_run = None
        self.setWindowTitle("微信群扫描")
        self.resize(820, 710)
        self.setMinimumSize(650, 570)
        self.settings = load_settings(self.store)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.make_scan_tab()
        self.make_messages_tab()
        self.make_groups_tab()
        self.make_connection_tab()
        self.status = label(self.controller.last_status)
        self.status.setAccessibleName("微信扫描状态")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        footer.addWidget(button("保存配置", self.save_settings))
        footer.addStretch()
        footer.addWidget(button("关闭", self.close))
        layout.addLayout(footer)
        self.controller.progress.connect(self.show_progress)
        self.controller.completed.connect(self.on_completed)
        self.controller.failed.connect(self.on_failed)
        self.controller.busy_changed.connect(self.set_busy)
        self.load_history()
        self.initial = self.snapshot()
        self.set_busy(self.controller.busy)

    def make_scan_tab(self):
        page = tab_page()
        layout = QVBoxLayout(page)
        layout.addWidget(label("按所选日期读取已启用群聊，将其中的文字发送给 DeepSeek 提取日程。默认先预览，由你勾选后写入；AI 调用按你的 DeepSeek 账户计费。"))
        row = QHBoxLayout()
        self.first_day = QDateEdit(QDate.currentDate())
        self.last_day = QDateEdit(QDate.currentDate())
        for widget, name in ((self.first_day, "扫描开始日期"), (self.last_day, "扫描结束日期")):
            widget.setDisplayFormat("yyyy-MM-dd")
            widget.setCalendarPopup(True)
            widget.setAccessibleName(name)
        row.addWidget(self.first_day)
        row.addWidget(label("至"))
        row.addWidget(self.last_day)
        row.addStretch()
        self.scan_button = button("扫描并预览", self.start_scan)
        self.read_button = button("仅读取消息", self.read_messages)
        self.cancel_button = button("取消扫描", self.controller.cancel)
        row.addWidget(self.read_button)
        row.addWidget(self.scan_button)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        history_row = QHBoxLayout()
        history_row.addWidget(label("扫描记录"))
        self.history = QComboBox()
        self.history.setAccessibleName("历史扫描记录")
        self.history.currentIndexChanged.connect(self.history_selected)
        history_row.addWidget(self.history, 1)
        layout.addLayout(history_row)
        self.summary = label("尚无扫描结果。先填写 API Key、群聊列表和统一规则。")
        layout.addWidget(self.summary)
        self.preview = readonly_table(["写入", "任务", "日期 / 时段", "优先级"])
        self.preview.setAccessibleName("扫描结果预览")
        self.preview.setColumnWidth(0, 44)
        self.preview.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.preview.setColumnWidth(2, 175)
        self.preview.setColumnWidth(3, 120)
        self.preview.currentCellChanged.connect(self.show_task_detail)
        layout.addWidget(self.preview, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("选择一项，查看来源、具体要求与判定依据")
        self.detail.setAccessibleName("扫描任务来源及判断依据")
        self.detail.setMaximumHeight(115)
        layout.addWidget(self.detail)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("扫描覆盖范围和需核对事项")
        self.report.setMaximumHeight(100)
        layout.addWidget(self.report)
        actions = QHBoxLayout()
        actions.addWidget(button("全选", lambda: self.check_all(True)))
        actions.addWidget(button("全不选", lambda: self.check_all(False)))
        actions.addStretch()
        self.import_button = button("写入勾选日程", self.import_selected)
        actions.addWidget(self.import_button)
        layout.addLayout(actions)
        self.tabs.addTab(page, "扫描与预览")

    def make_messages_tab(self):
        page = tab_page()
        layout = QVBoxLayout(page)
        self.message_summary = label("选择群聊与日期后点「仅读取消息」。原文只在本次窗口中显示，不调用 AI，不写入待办。")
        layout.addWidget(self.message_summary)
        self.message_table = readonly_table(["时间", "群聊", "发送人", "类型", "正文摘录"])
        self.message_table.setAccessibleName("已读取的微信群消息")
        self.message_table.setColumnWidth(0, 145)
        self.message_table.setColumnWidth(1, 170)
        self.message_table.setColumnWidth(2, 100)
        self.message_table.setColumnWidth(3, 60)
        self.message_table.currentCellChanged.connect(self.show_message_detail)
        layout.addWidget(self.message_table, 1)
        self.message_detail = QPlainTextEdit()
        self.message_detail.setReadOnly(True)
        self.message_detail.setAccessibleName("微信消息完整正文与引用")
        self.message_detail.setMaximumHeight(170)
        layout.addWidget(self.message_detail)
        self.message_notes = label("")
        self.message_notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.message_notes)
        self.raw_messages = []
        # Keep the original three tab indexes stable for existing users/tests.
        self.messages_page = page

    def make_groups_tab(self):
        page = tab_page()
        layout = QVBoxLayout(page)
        layout.addWidget(label("只扫描启用的匹配项。完整群名必须唯一；建议从微信选群，使用稳定群 ID。备注前缀与关键词可匹配多个群。"))
        self.groups = QTableWidget(0, 4)
        self.groups.setHorizontalHeaderLabels(["启用", "匹配方式", "群 ID / 群名 / 关键词", "显示名称（可选）"])
        self.groups.setAccessibleName("要扫描的微信群聊列表")
        self.groups.verticalHeader().hide()
        self.groups.verticalHeader().setDefaultSectionSize(34)
        self.groups.setShowGrid(False)
        self.groups.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.groups.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.groups.horizontalHeader().setStretchLastSection(True)
        self.groups.setColumnWidth(0, 45)
        self.groups.setColumnWidth(1, 100)
        for group in self.settings["groups"]:
            self.add_group(group)
        layout.addWidget(self.groups, 1)
        actions = QHBoxLayout()
        actions.addWidget(button("添加一行", lambda: self.add_group()))
        actions.addWidget(button("移除选中行", self.remove_groups))
        self.pick_button = button("从微信选群", self.fetch_groups)
        actions.addWidget(self.pick_button)
        actions.addStretch()
        layout.addLayout(actions)
        form = QFormLayout()
        self.aliases = QLineEdit("，".join(self.settings["aliases"]))
        self.aliases.setPlaceholderText("你的姓名、昵称、群内称呼，多个用逗号分隔")
        self.aliases.setAccessibleName("用于本人点名判断的称呼")
        self.roles = QLineEdit(self.settings["roles"])
        self.roles.setPlaceholderText("如：2024 级本科生、团员、某项目成员")
        self.roles.setAccessibleName("本人所属群体或身份")
        self.week_start = QComboBox()
        self.week_start.addItem("周一", "monday")
        self.week_start.addItem("周日", "sunday")
        self.week_start.setCurrentIndex(self.week_start.findData(self.settings["week_start"]))
        form.addRow("本人称呼", self.aliases)
        form.addRow("所属群体", self.roles)
        form.addRow("每周开始于", self.week_start)
        layout.addLayout(form)
        layout.addWidget(label("统一提取规则（对所有已启用群聊生效）"))
        self.rules = QPlainTextEdit(self.settings["rules"])
        self.rules.setAccessibleName("所有群聊统一提取规则")
        self.rules.setMinimumHeight(125)
        layout.addWidget(self.rules, 1)
        self.tabs.addTab(page, "群聊与规则")

    def make_connection_tab(self):
        page = tab_page()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        self.source = QComboBox()
        self.source.addItem("微信 CLI", "cli")
        self.source.addItem("weflow MCP", "mcp")
        self.source.setCurrentIndex(self.source.findData(self.settings["source"]))
        self.source.setAccessibleName("微信消息来源")
        form.addRow("消息来源", self.source)
        self.mcp_config = QLineEdit(self.settings["mcp_config"])
        self.mcp_config.setAccessibleName("MCP 配置文件路径")
        mcp_row = QHBoxLayout()
        mcp_row.addWidget(self.mcp_config, 1)
        mcp_row.addWidget(button("浏览…", self.browse_mcp))
        form.addRow("MCP 配置文件", mcp_row)
        self.mcp_server = QLineEdit(self.settings["mcp_server"])
        self.mcp_server.setAccessibleName("MCP 服务器名称")
        form.addRow("MCP 服务器名", self.mcp_server)
        form.addRow("", label("读取 WorkBuddy mcp.json 或 Codex config.toml 中的本机 stdio 配置；每次操作建立连接，结束后关闭。"))
        self.cli_path = QLineEdit(self.settings["cli_path"])
        self.cli_path.setPlaceholderText("自动查找 PATH / WorkBuddy；也可指定 wechat-cli.exe")
        self.cli_path.setAccessibleName("微信 CLI 程序路径")
        path_row = QHBoxLayout()
        path_row.addWidget(self.cli_path, 1)
        self.cli_browse = button("浏览…", self.browse_cli)
        path_row.addWidget(self.cli_browse)
        form.addRow("微信 CLI", path_row)
        self.cli_data = QLineEdit(self.settings["cli_data_dir"])
        self.cli_data.setPlaceholderText("留空使用原 CLI 的默认目录")
        form.addRow("CLI 数据目录", self.cli_data)
        self.cli_port = QSpinBox()
        self.cli_port.setRange(0, 65535)
        self.cli_port.setSpecialValueText("使用 CLI 默认端口")
        self.cli_port.setValue(self.settings["cli_port"])
        form.addRow("CLI 端口", self.cli_port)
        self.source.currentIndexChanged.connect(self.update_source_controls)
        self.update_source_controls()
        self.maximum = QSpinBox()
        self.maximum.setRange(100, 10000)
        self.maximum.setSingleStep(100)
        self.maximum.setValue(self.settings["max_messages"])
        form.addRow("每群读取上限", self.maximum)
        self.connection_button = button("检查微信连接", self.check_cli)
        form.addRow("", self.connection_button)
        form.addRow("AI 服务", label("DeepSeek · https://api.deepseek.com · OpenAI 兼容格式"))
        self.model = QLineEdit(self.settings["model"])
        self.model.setAccessibleName("DeepSeek 模型名称")
        form.addRow("模型", self.model)
        form.addRow("上下文", label("1M（1,048,576 tokens）；长消息分批处理"))
        self.effort = QComboBox()
        for text, value in (("低", "low"), ("中", "medium"), ("高", "high"), ("最高", "max")):
            self.effort.addItem(text, value)
        self.effort.setCurrentIndex(self.effort.findData(self.settings["reasoning_effort"]))
        self.effort.setAccessibleName("AI 思考强度")
        form.addRow("思考强度", self.effort)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setAccessibleName("DeepSeek API Key")
        self.update_key_placeholder()
        form.addRow("API Key", self.api_key)
        key_actions = QHBoxLayout()
        self.test_button = button("保存并测试 AI 连接", self.test_ai)
        key_actions.addWidget(self.test_button)
        key_actions.addWidget(button("清除已存密钥", self.clear_key))
        key_actions.addStretch()
        form.addRow("", key_actions)
        self.auto_minutes = QSpinBox()
        self.auto_minutes.setRange(0, 1440)
        self.auto_minutes.setSpecialValueText("关闭")
        self.auto_minutes.setSuffix(" 分钟")
        self.auto_minutes.setValue(self.settings["auto_minutes"])
        form.addRow("自动扫描间隔", self.auto_minutes)
        self.auto_days = QSpinBox()
        self.auto_days.setRange(1, 7)
        self.auto_days.setValue(self.settings["auto_days"])
        self.auto_days.setSuffix(" 天（含今天）")
        form.addRow("自动扫描范围", self.auto_days)
        self.auto_write = QCheckBox("自动扫描后直接写入（有需核对提示时仍保留预览）")
        self.auto_write.setChecked(self.settings["auto_write"])
        form.addRow("", self.auto_write)
        layout.addLayout(form)
        layout.addWidget(label("密钥通过当前 Windows 账户加密保存，不进入日程数据库或外部 Agent 接口。思考强度“中”按 medium 发送，DeepSeek 当前将其映射为 high。"))
        layout.addWidget(label("自动扫描仅在应用运行时执行，隐藏到托盘后继续；可配合应用菜单中的开机启动。关闭此窗口不会取消正在进行的扫描。"))
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, "AI 与连接")
        self.tabs.addTab(self.messages_page, "群聊原文")

    def update_source_controls(self):
        mcp = self.source.currentData() == "mcp"
        self.mcp_config.setEnabled(mcp)
        self.mcp_server.setEnabled(mcp)
        for widget in (self.cli_path, self.cli_browse, self.cli_data, self.cli_port):
            widget.setEnabled(not mcp)

    def update_key_placeholder(self):
        self.api_key.setPlaceholderText("已安全保存；留空保持原密钥" if self.controller.vault.exists() else "由你填写 DeepSeek API Key")

    def add_group(self, group=None):
        group = group or {"mode": "name", "value": "", "enabled": True, "name": ""}
        row = self.groups.rowCount()
        self.groups.insertRow(row)
        checked = QTableWidgetItem()
        checked.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        checked.setCheckState(Qt.CheckState.Checked if group["enabled"] else Qt.CheckState.Unchecked)
        self.groups.setItem(row, 0, checked)
        mode = QComboBox()
        for text, value in (("群 ID", "id"), ("完整群名", "name"), ("备注前缀", "prefix"), ("包含关键词", "contains")):
            mode.addItem(text, value)
        mode.setCurrentIndex(mode.findData(group["mode"]))
        self.groups.setCellWidget(row, 1, mode)
        self.groups.setItem(row, 2, QTableWidgetItem(group["value"]))
        self.groups.setItem(row, 3, QTableWidgetItem(group.get("name", "")))

    def remove_groups(self):
        for row in sorted({index.row() for index in self.groups.selectedIndexes()}, reverse=True):
            self.groups.removeRow(row)

    def snapshot(self):
        return {"source": self.source.currentData(), "mcp_config": self.mcp_config.text().strip(),
                "mcp_server": self.mcp_server.text().strip(),
                "cli_path": self.cli_path.text().strip(), "cli_data_dir": self.cli_data.text().strip(),
                "cli_port": self.cli_port.value(), "groups": [
                    {"mode": self.groups.cellWidget(row, 1).currentData(),
                     "value": self.groups.item(row, 2).text().strip(), "name": self.groups.item(row, 3).text().strip(),
                     "enabled": self.groups.item(row, 0).checkState() == Qt.CheckState.Checked}
                    for row in range(self.groups.rowCount())
                    if self.groups.item(row, 2).text().strip() or self.groups.item(row, 3).text().strip()],
                "aliases": [part.strip() for part in self.aliases.text().replace("，", ",").split(",") if part.strip()],
                "roles": self.roles.text().strip(), "rules": self.rules.toPlainText(),
                "week_start": self.week_start.currentData(), "model": self.model.text().strip(),
                "reasoning_effort": self.effort.currentData(), "context_tokens": CONTEXT_TOKENS,
                "max_messages": self.maximum.value(), "auto_minutes": self.auto_minutes.value(),
                "auto_days": self.auto_days.value(), "auto_write": self.auto_write.isChecked()}

    def save_settings(self):
        try:
            settings = validate_settings(self.snapshot())
            if self.api_key.text().strip():
                self.controller.vault.save(self.api_key.text())
            self.store.set_setting("wechat_sync", settings)
            self.settings = settings
            self.api_key.clear()
            self.update_key_placeholder()
            self.initial = self.snapshot()
            self.status.setText("配置已保存")
            return settings
        except (SyncError, ValidationError, OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "配置未保存", str(exc))
            return None

    def browse_cli(self):
        filename, _ = QFileDialog.getOpenFileName(self, "选择微信 CLI", "", "Windows 程序 (*.exe);;所有文件 (*)")
        if filename:
            self.cli_path.setText(filename)

    def browse_mcp(self):
        filename, _ = QFileDialog.getOpenFileName(self, "选择 MCP 配置", "", "MCP 配置 (*.json *.toml);;所有文件 (*)")
        if filename:
            self.mcp_config.setText(filename)

    def check_cli(self):
        settings = self.save_settings()
        if settings:
            self.controller.run("status", lambda cancel, progress: message_source(settings).status(cancel))

    def fetch_groups(self):
        settings = self.save_settings()
        if settings:
            self.controller.run("chats", lambda cancel, progress: message_source(settings).chats(cancel))

    def read_messages(self):
        settings = self.save_settings()
        if settings:
            first, last = (widget.date().toString("yyyy-MM-dd") for widget in (self.first_day, self.last_day))
            self.controller.run("messages", lambda cancel, progress: collect_messages(settings, first, last, cancel, progress))

    def show_messages(self, result):
        self.raw_messages = result["messages"]
        self.message_table.setRowCount(0)
        self.message_table.setRowCount(len(self.raw_messages))
        for row, message in enumerate(self.raw_messages):
            values = (datetime.fromtimestamp(message["timestamp"]).strftime("%m-%d %H:%M:%S"),
                message["group_name"], message["sender"], message["kind"], message["text"].replace("\n", " ")[:160])
            for column, value in enumerate(values):
                self.message_table.setItem(row, column, QTableWidgetItem(value))
        self.message_summary.setText(f"{result['first_day']} 至 {result['last_day']} · {len(result['groups'])} 个群 · {len(self.raw_messages)} 条消息（未调用 AI，未写入待办）")
        self.message_notes.setText("\n".join(result["warnings"]) or "所选范围已读完；图片与语音等媒体不做识别。")
        self.message_detail.clear()
        if self.raw_messages:
            self.message_table.setCurrentCell(0, 0)
        self.tabs.setCurrentWidget(self.messages_page)

    def show_message_detail(self, row, *_):
        if 0 <= row < len(self.raw_messages):
            message = self.raw_messages[row]
            text = f"{message['sent_at']} · {message['group_name']} · {message['sender']}\n\n{message['text']}"
            if message["quoted_text"]:
                text += "\n\n引用原文：\n" + message["quoted_text"]
            self.message_detail.setPlainText(text)

    def test_ai(self):
        settings = self.save_settings()
        if settings:
            self.controller.run("ai", lambda cancel, progress: DeepSeekClient(settings, self.controller.vault.load()).test_connection(cancel))

    def clear_key(self):
        try:
            self.controller.vault.clear()
            self.api_key.clear()
            self.update_key_placeholder()
            self.status.setText("已清除保存的 DeepSeek API Key")
        except OSError:
            QMessageBox.warning(self, "未能清除", "密钥文件无法修改，请检查数据目录权限")

    def start_scan(self):
        settings = self.save_settings()
        if settings:
            self.tabs.setCurrentIndex(0)
            self.status.setText("正在准备扫描…")
            self.controller.start_scan(self.first_day.date().toString("yyyy-MM-dd"),
                                       self.last_day.date().toString("yyyy-MM-dd"), settings)

    def set_busy(self, busy):
        for widget in (self.scan_button, self.read_button, self.pick_button, self.connection_button, self.test_button):
            widget.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)

    def show_progress(self, message):
        self.status.setText(message)

    def on_failed(self, kind, error):
        self.status.setText(error)

    def on_completed(self, kind, result):
        self.status.setText(self.controller.last_status)
        if kind == "scan":
            self.load_history(result["id"])
        elif kind == "messages":
            self.show_messages(result)
        elif kind == "chats":
            picker = GroupPicker(self, result)
            if picker.exec() == QDialog.DialogCode.Accepted:
                existing = {(self.groups.cellWidget(row, 1).currentData(), self.groups.item(row, 2).text())
                            for row in range(self.groups.rowCount())}
                for chat in picker.selected():
                    if ("id", chat["id"]) not in existing:
                        self.add_group({"mode": "id", "value": chat["id"], "enabled": True,
                                        "name": chat.get("displayName") or chat["id"]})
                self.status.setText("已添加所选群聊，请保存配置")
                self.tabs.setCurrentIndex(1)

    def load_history(self, selected_id=None):
        records = self.controller.repository.recent()
        self.history.blockSignals(True)
        self.history.clear()
        for record in records:
            result = record["result"]
            status = "已写入" if record["status"] == "imported" else "待核对"
            self.history.addItem(f"{record['created_at'][:16].replace('T', ' ')} · {len(result['tasks'])} 项 · {status}", record)
        index = next((i for i, record in enumerate(records) if record["id"] == selected_id), 0)
        self.history.setCurrentIndex(index if records else -1)
        self.history.blockSignals(False)
        self.history_selected()

    def history_selected(self, *_):
        self.current_run = self.history.currentData()
        self.preview.setRowCount(0)
        self.detail.clear()
        self.report.clear()
        self.import_button.setEnabled(bool(self.current_run and self.current_run["result"]["tasks"]))
        if not self.current_run:
            return
        result = self.current_run["result"]
        counts = Counter(task["priority"] for task in result["tasks"])
        distribution = "、".join(f"{PRIORITIES[key][0]} {count}" for key, count in counts.items())
        self.summary.setText(f"{result['first_day']} 至 {result['last_day']} · {len(result['groups'])} 个群 · "
                             f"{result['message_count']} 条消息 · {len(result['tasks'])} 项日程" +
                             (f"\n{distribution}" if distribution else ""))
        self.preview.setRowCount(len(result["tasks"]))
        for row, task in enumerate(result["tasks"]):
            checked = QTableWidgetItem()
            checked.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            checked.setCheckState(Qt.CheckState.Checked)
            self.preview.setItem(row, 0, checked)
            self.preview.setItem(row, 1, QTableWidgetItem(task["title"]))
            when = task.get("date") or "待确认"
            if task.get("start_time"):
                when += " " + task["start_time"] + ("–"+task["end_time"] if task.get("end_time") else "")
            self.preview.setItem(row, 2, QTableWidgetItem(when))
            self.preview.setItem(row, 3, QTableWidgetItem(PRIORITIES[task["priority"]][0]))
        coverage = [f"{group['name']}：{group['count']} 条" + (" · 历史可能不完整" if group["possibly_truncated"] else "")
                    for group in result["groups"]]
        self.report.setPlainText("\n".join(coverage + result["warnings"]))
        if result["tasks"]:
            self.preview.setCurrentCell(0, 1)

    def show_task_detail(self, row, *_):
        if self.current_run and 0 <= row < len(self.current_run["result"]["tasks"]):
            self.detail.setPlainText(self.current_run["result"]["tasks"][row]["description"])

    def check_all(self, checked):
        for row in range(self.preview.rowCount()):
            self.preview.item(row, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def import_selected(self):
        if not self.current_run:
            return
        selected = [task["external_id"] for row, task in enumerate(self.current_run["result"]["tasks"])
                    if self.preview.item(row, 0).checkState() == Qt.CheckState.Checked]
        try:
            results = self.controller.repository.apply(self.current_run["id"], selected)
            counts = Counter(item["action"] for item in results)
            self.board.refresh(force=True)
            self.load_history(self.current_run["id"])
            self.status.setText(f"已新增 {counts['created']} 项，更新 {counts['updated']} 项，跳过已删除 {counts['skipped_deleted']} 项")
        except (SyncError, ValidationError, OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "未能写入日程", str(exc))

    def reject(self):
        if self.snapshot() != self.initial or self.api_key.text().strip():
            answer = QMessageBox.question(self, "保存扫描配置", "配置尚未保存，是否保存后关闭？",
                                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Save)
            if answer == QMessageBox.StandardButton.Cancel:
                return
            if answer == QMessageBox.StandardButton.Save and not self.save_settings():
                return
        super().reject()
