"""SQLite persistence and shared validation for the desktop and HTTP API."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from image_data import image_mime, MAX_TASK_IMAGES

PRIORITIES = {
    "important_urgent": ("既重要又紧急", "#f05b61", "立即处理"),
    "important_not_urgent": ("重要不紧急", "#f39a45", "安排时间"),
    "urgent_not_important": ("紧急不重要", "#69a7f5", "尽快处理"),
    "neither": ("不重要且不紧急", "#ededed", "有空再做"),
}


def now():
    return datetime.now().astimezone().isoformat(timespec="microseconds")


class ValidationError(ValueError):
    pass


def string(value, field, limit, allow_empty=True):
    if not isinstance(value, str) or len(value) > limit:
        raise ValidationError(f"{field} 必须是长度不超过 {limit} 的字符串")
    value = value.strip()
    if not allow_empty and not value:
        raise ValidationError(f"{field} 不能为空")
    return value


def validate_repeat(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValidationError("repeat 必须是重复规则对象或 null")
    frequency = value.get("frequency")
    if frequency == "daily" and set(value) == {"frequency"}:
        return {"frequency": "daily"}
    if frequency == "interval" and set(value) == {"frequency", "days"}:
        if type(value["days"]) is int and 1 <= value["days"] <= 3650:
            return {"frequency": "interval", "days": value["days"]}
    if frequency == "weekly" and set(value) == {"frequency", "weekdays"}:
        days = value["weekdays"]
        if isinstance(days, list) and days and all(type(d) is int and 0 <= d <= 6 for d in days):
            return {"frequency": "weekly", "weekdays": sorted(set(days))}
    raise ValidationError("重复规则无效：每日、每 1–3650 天，或每周指定日期（0=周一，6=周日）")


def repeat_label(rule):
    if not rule:
        return "不重复"
    if rule["frequency"] == "daily":
        return "每日重复"
    if rule["frequency"] == "interval":
        return f"每 {rule['days']} 天重复"
    return "每周" + "、".join("一二三四五六日"[d] for d in rule["weekdays"])


def latest_occurrence(current, rule, today):
    """Keep the calendar cadence, coalescing missed occurrences after downtime."""
    if current >= today:
        return current
    if rule["frequency"] == "weekly":
        latest = today - timedelta(days=min((today.weekday()-d) % 7 for d in rule["weekdays"]))
        return max(current, latest)
    interval = rule.get("days", 1)
    return current + timedelta(days=((today-current).days // interval)*interval)


def validate(payload, existing=None):
    if not isinstance(payload, dict):
        raise ValidationError("任务必须是 JSON 对象")
    fields = {"title", "description", "priority", "date", "start_time", "end_time",
              "completed", "source", "external_id", "repeat"}
    unknown = set(payload) - fields
    if unknown:
        raise ValidationError("不支持的字段：" + ", ".join(sorted(unknown)))
    defaults = {"title": "", "description": "", "priority": "important_not_urgent",
                "date": None, "start_time": None, "end_time": None, "completed": False,
                "source": "manual", "external_id": None, "repeat": None}
    task = {**defaults, **({k: existing.get(k, defaults[k]) for k in fields} if existing else {}), **payload}
    task["title"] = string(task["title"], "title", 200, False)
    task["description"] = string(task["description"], "description", 20000)
    task["source"] = string(task["source"], "source", 100, False)
    if not isinstance(task["priority"], str) or task["priority"] not in PRIORITIES:
        raise ValidationError("priority 必须使用文档中列出的四种值之一")
    if type(task["completed"]) is not bool:
        raise ValidationError("completed 必须是布尔值")
    if task["date"] is not None:
        value = string(task["date"], "date", 10, False)
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError()
        except ValueError:
            raise ValidationError("date 格式必须为 YYYY-MM-DD") from None
        task["date"] = value
    task["repeat"] = validate_repeat(task["repeat"])
    if task["repeat"]:
        if not task["date"]:
            raise ValidationError("重复任务需要开始日期")
        if task["repeat"]["frequency"] == "weekly":
            start = date.fromisoformat(task["date"])
            offset = min((d-start.weekday()) % 7 for d in task["repeat"]["weekdays"])
            task["date"] = (start + timedelta(days=offset)).isoformat()
    for field in ("start_time", "end_time"):
        value = task[field]
        if value is not None:
            value = string(value, field, 5, False)
            try:
                if datetime.strptime(value, "%H:%M").strftime("%H:%M") != value:
                    raise ValueError()
            except ValueError:
                raise ValidationError(f"{field} 格式必须为 HH:MM（24 小时制）") from None
            task[field] = value
    if (task["start_time"] or task["end_time"]) and not task["date"]:
        raise ValidationError("设置时间前请先填写日期")
    if task["end_time"] and not task["start_time"]:
        raise ValidationError("填写结束时间时必须填写开始时间")
    if task["end_time"] and task["end_time"] <= task["start_time"]:
        raise ValidationError("结束时间必须晚于开始时间；跨天任务请拆分")
    if task["external_id"] is not None:
        task["external_id"] = string(task["external_id"], "external_id", 300, False)
    return task


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
                    priority TEXT NOT NULL, date TEXT, start_time TEXT, end_time TEXT,
                    completed INTEGER NOT NULL, checklist TEXT NOT NULL, source TEXT NOT NULL,
                    external_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    deleted_at TEXT, UNIQUE(source, external_id)
                );
                CREATE TABLE IF NOT EXISTS notes (date TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS task_images (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(id),
                    name TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL,
                    position INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS task_images_task ON task_images(task_id, position);
                CREATE TABLE IF NOT EXISTS repeat_history (
                    task_id TEXT NOT NULL, date TEXT NOT NULL, completed INTEGER NOT NULL,
                    PRIMARY KEY(task_id, date)
                );
            """)
            if "repeat" not in {row[1] for row in db.execute("PRAGMA table_info(tasks)")}:
                db.execute("ALTER TABLE tasks ADD COLUMN repeat TEXT NOT NULL DEFAULT 'null'")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def decode(row):
        if row is None:
            return None
        task = dict(row)
        task["completed"] = bool(task["completed"])
        task["repeat"] = json.loads(task["repeat"])
        # Keep the old column on disk to avoid destroying existing user data,
        # but the removed checklist feature is no longer exposed or writable.
        task.pop("checklist", None)
        return task

    def get(self, task_id, include_deleted=False):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._roll_repeats(db)
            row = db.execute("SELECT * FROM tasks WHERE id=?" +
                             ("" if include_deleted else " AND deleted_at IS NULL"), (task_id,)).fetchone()
            return self.with_images(db, row)

    def list(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._roll_repeats(db)
            return [self.with_images(db, row) for row in db.execute(
                "SELECT * FROM tasks WHERE deleted_at IS NULL ORDER BY created_at, id")]

    def _roll_repeats(self, db, today=None):
        today = today or date.today()
        changed = 0
        for row in db.execute("SELECT * FROM tasks WHERE deleted_at IS NULL AND repeat != 'null' AND date < ?",
                              (today.isoformat(),)).fetchall():
            task = self.decode(row)
            latest = latest_occurrence(date.fromisoformat(task["date"]), task["repeat"], today).isoformat()
            if latest > task["date"]:
                db.execute("INSERT OR REPLACE INTO repeat_history VALUES (?,?,?)",
                           (task["id"], task["date"], int(task["completed"])))
                db.execute("UPDATE tasks SET date=?,completed=0,updated_at=? WHERE id=?",
                           (latest, now(), task["id"]))
                changed += 1
        return changed

    def roll_repeats(self, today=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._roll_repeats(db, today)

    def with_images(self, db, row):
        task = self.decode(row)
        if task is not None:
            task["images"] = [dict(image) for image in db.execute(
                "SELECT id,name,mime,length(data) AS size FROM task_images WHERE task_id=? ORDER BY position,id",
                (task["id"],))]
        return task

    def get_image(self, image_id):
        with self.connect() as db:
            row = db.execute("""SELECT i.* FROM task_images i JOIN tasks t ON t.id=i.task_id
                                WHERE i.id=? AND t.deleted_at IS NULL""", (image_id,)).fetchone()
            if not row:
                raise KeyError(image_id)
            return dict(row)

    def save_with_images(self, payload, images, task_id=None, expected_updated_at=None):
        """Commit task edits and staged image additions/removals together.

        Drafts are memory-only until this transaction. Cancel/stale editors cannot
        leave orphan images or erase attachments from a concurrent edit.
        """
        if not isinstance(images, list) or len(images)>MAX_TASK_IMAGES:
            raise ValidationError(f"每个任务最多添加 {MAX_TASK_IMAGES} 张图片")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._roll_repeats(db)
            task = (self._update(db,task_id,payload,expected_updated_at) if task_id else self._create(db,payload))
            task_id = task["id"]
            keep = set()
            for position,image in enumerate(images):
                image_id = string(image.get("id", ""), "图片 id", 100, False)
                if image_id in keep:
                    raise ValidationError("图片 id 不能重复")
                keep.add(image_id)
                if "data" in image:
                    name = string(image.get("name", "图片"), "图片名称", 200, False)
                    try:
                        mime = image_mime(image["data"])
                    except ValueError as exc:
                        raise ValidationError(str(exc)) from None
                    db.execute("INSERT INTO task_images VALUES (?,?,?,?,?,?)",
                               (image_id,task_id,name,mime,image["data"],position))
                else:
                    cursor = db.execute("UPDATE task_images SET position=? WHERE id=? AND task_id=?",
                                        (position,image_id,task_id))
                    if not cursor.rowcount:
                        raise ValidationError("图片已被移除，请重新打开任务")
            # Iterate only this task's rows; no user-supplied file paths are used.
            for row in db.execute("SELECT id FROM task_images WHERE task_id=?",(task_id,)).fetchall():
                if row[0] not in keep:
                    db.execute("DELETE FROM task_images WHERE id=?",(row[0],))
            return self.with_images(db,db.execute("SELECT * FROM tasks WHERE id=?",(task_id,)).fetchone())

    def _create(self, db, payload):
        task = validate(payload)
        stamp = now()
        task.update(id=str(uuid.uuid4()), created_at=stamp, updated_at=stamp, deleted_at=None)
        keys = list(task)
        values = [json.dumps(task[k], ensure_ascii=False) if k == "repeat" else task[k] for k in keys]
        db.execute(f"INSERT INTO tasks ({','.join(keys)},checklist) VALUES ({','.join('?' for _ in keys)},?)", values + ["[]"])
        return {**task, "images": []}

    def create(self, payload):
        try:
            with self.connect() as db:
                return self._create(db, payload)
        except sqlite3.IntegrityError:
            raise ValidationError("此 source 和 external_id 已存在，请使用批量 upsert 更新") from None

    def _update(self, db, task_id, payload, expected_updated_at=None):
        old = self.with_images(db,db.execute("SELECT * FROM tasks WHERE id=? AND deleted_at IS NULL", (task_id,)).fetchone())
        if not old:
            raise KeyError(task_id)
        if expected_updated_at and old["updated_at"] != expected_updated_at:
            raise ValidationError("任务已被其他窗口或 Agent 更新，请重新打开后编辑")
        task = validate(payload, old)
        task["updated_at"] = now()
        values = [json.dumps(v, ensure_ascii=False) if k == "repeat" else v for k, v in task.items()]
        db.execute(f"UPDATE tasks SET {','.join(k+'=?' for k in task)} WHERE id=?", values + [task_id])
        return {**old, **task}

    def update(self, task_id, payload, expected_updated_at=None):
        try:
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                self._roll_repeats(db)
                return self._update(db, task_id, payload, expected_updated_at)
        except sqlite3.IntegrityError:
            raise ValidationError("此 source 和 external_id 已被使用") from None

    def upsert_many(self, tasks):
        if not isinstance(tasks, list) or not 1 <= len(tasks) <= 100:
            raise ValidationError("tasks 必须包含 1 到 100 个任务")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._roll_repeats(db)
            return self._upsert_many(db, tasks)

    def _upsert_many(self, db, tasks):
        """Shared transaction body for the public API and reviewed native scans."""
        results = []
        for payload in tasks:
            if not isinstance(payload, dict):
                raise ValidationError("任务必须是 JSON 对象")
            source = string(payload.get("source", "agent"), "source", 100, False)
            external_id = string(payload.get("external_id", ""), "external_id", 300, False)
            payload = {**payload, "source": source, "external_id": external_id}
            old = self.with_images(db, db.execute("SELECT * FROM tasks WHERE source=? AND external_id=?",
                                                 (source, external_id)).fetchone())
            if old and old["deleted_at"]:
                results.append({"action": "skipped_deleted", "task": old})
            elif old:
                results.append({"action": "updated", "task": self._update(db, old["id"], payload)})
            else:
                results.append({"action": "created", "task": self._create(db, payload)})
        return results

    def delete(self, task_id):
        with self.connect() as db:
            stamp = now()
            cursor = db.execute("UPDATE tasks SET deleted_at=?, updated_at=? WHERE id=? AND deleted_at IS NULL",
                                (stamp, stamp, task_id))
            if not cursor.rowcount:
                raise KeyError(task_id)

    def restore(self, task_id):
        with self.connect() as db:
            db.execute("UPDATE tasks SET deleted_at=NULL, updated_at=? WHERE id=?", (now(), task_id))

    def delete_many(self, task_ids):
        """Soft-delete several tasks atomically, returning the ones that were active."""
        ids = list(dict.fromkeys(task_ids))
        if not ids:
            return []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            stamp = now()
            deleted = []
            for task_id in ids:
                cursor = db.execute(
                    "UPDATE tasks SET deleted_at=?, updated_at=? WHERE id=? AND deleted_at IS NULL",
                    (stamp, stamp, task_id))
                if cursor.rowcount:
                    deleted.append(task_id)
            return deleted

    def restore_many(self, task_ids):
        """Undo delete_many/delete without touching active rows or missing ids."""
        ids = list(dict.fromkeys(task_ids))
        if not ids:
            return []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            stamp = now()
            restored = []
            for task_id in ids:
                cursor = db.execute(
                    "UPDATE tasks SET deleted_at=NULL, updated_at=? WHERE id=? AND deleted_at IS NOT NULL",
                    (stamp, task_id))
                if cursor.rowcount:
                    restored.append(task_id)
            return restored

    def get_setting(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        with self.connect() as db:
            db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, json.dumps(value, ensure_ascii=False)))

    def note(self, day, body=None):
        with self.connect() as db:
            if body is not None:
                db.execute("INSERT INTO notes VALUES (?,?) ON CONFLICT(date) DO UPDATE SET body=excluded.body", (day, body))
            row = db.execute("SELECT body FROM notes WHERE date=?", (day,)).fetchone()
            return row[0] if row else ""
