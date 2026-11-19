"""Calendar rollover, migration and conflict protection for repeating tasks."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest

from store import Store, ValidationError


class RepeatTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.directory.name) / "tasks.sqlite3")
        self.today = date.today()

    def tearDown(self):
        self.directory.cleanup()

    def create(self, rule, **fields):
        return self.store.create({"title": "学英语", "date": self.today.isoformat(), "repeat": rule, **fields})

    def test_daily_completion_stays_until_next_day_and_survives_restart(self):
        task = self.create({"frequency": "daily"}, completed=True, description="背单词", start_time="09:00")
        self.assertEqual(self.store.roll_repeats(self.today), 0)
        self.assertTrue(self.store.get(task["id"])["completed"])
        tomorrow = self.today + timedelta(days=1)
        self.assertEqual(self.store.roll_repeats(tomorrow), 1)
        loaded = Store(self.store.path).get(task["id"])
        self.assertEqual(loaded["date"], tomorrow.isoformat())
        self.assertFalse(loaded["completed"])
        self.assertEqual(loaded["description"], "背单词")
        self.assertEqual(loaded["start_time"], "09:00")
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT completed FROM repeat_history WHERE task_id=?", (task["id"],)).fetchone()[0], 1)
        with self.assertRaises(ValidationError):
            self.store.update(task["id"], {"completed": True}, task["updated_at"])

    def test_interval_keeps_anchor_after_long_downtime(self):
        task = self.create({"frequency": "interval", "days": 3}, completed=True)
        self.assertEqual(self.store.roll_repeats(self.today + timedelta(days=2)), 0)
        self.assertEqual(self.store.roll_repeats(self.today + timedelta(days=11)), 1)
        loaded = self.store.get(task["id"])
        self.assertEqual(loaded["date"], (self.today + timedelta(days=9)).isoformat())
        self.assertFalse(loaded["completed"])
        self.assertEqual(self.store.roll_repeats(self.today + timedelta(days=11)), 0)
        self.assertEqual(len(self.store.list()), 1)

    def test_weekly_multiple_days_align_and_cross_year(self):
        task = self.create({"frequency": "weekly", "weekdays": [4, 0, 4]}, date="2030-12-31")
        # Tuesday start aligns to the next selected Friday.
        self.assertEqual(task["date"], "2031-01-03")
        self.assertEqual(task["repeat"]["weekdays"], [0, 4])
        self.store.update(task["id"], {"completed": True})
        self.assertEqual(self.store.roll_repeats(date(2031, 1, 5)), 0)
        self.assertEqual(self.store.roll_repeats(date(2031, 1, 6)), 1)
        self.assertEqual(self.store.get(task["id"])["date"], "2031-01-06")
        self.assertFalse(self.store.get(task["id"])["completed"])

    def test_deleted_disabled_and_ordinary_tasks_do_not_refresh(self):
        deleted = self.create({"frequency": "daily"}, completed=True)
        disabled = self.create({"frequency": "daily"}, completed=True)
        ordinary = self.create(None, completed=True)
        self.store.delete(deleted["id"])
        self.store.update(disabled["id"], {"repeat": None})
        self.assertEqual(self.store.roll_repeats(self.today + timedelta(days=30)), 0)
        self.assertIsNone(self.store.get(deleted["id"]))
        for task in (disabled, ordinary):
            self.assertTrue(self.store.get(task["id"])["completed"])
            self.assertEqual(self.store.get(task["id"])["date"], self.today.isoformat())

    def test_reads_automatically_catch_up_and_preserve_attachments(self):
        from test_images import PNG
        task = self.store.save_with_images({"title": "复习", "date": (self.today - timedelta(days=4)).isoformat(),
                                           "repeat": {"frequency": "daily"}, "completed": True},
                                          [{"id": "repeat-image", "name": "note.png", "data": PNG}])
        loaded = Store(self.store.path).get(task["id"])
        self.assertEqual(loaded["date"], self.today.isoformat())
        self.assertFalse(loaded["completed"])
        self.assertEqual(loaded["images"], task["images"])
        self.assertEqual(self.store.get_image("repeat-image")["data"], PNG)

    def test_concurrent_rollover_only_advances_once(self):
        self.create({"frequency": "daily"})
        with ThreadPoolExecutor(max_workers=4) as pool:
            counts = list(pool.map(lambda _: self.store.roll_repeats(self.today + timedelta(days=1)), range(8)))
        self.assertEqual(sum(counts), 1)

    def test_invalid_rules_and_missing_date(self):
        for rule in ([], {}, {"frequency": "monthly"}, {"frequency": "daily", "days": 2},
                     {"frequency": "interval", "days": 0}, {"frequency": "interval", "days": True},
                     {"frequency": "weekly", "weekdays": []}, {"frequency": "weekly", "weekdays": [7]},
                     {"frequency": "weekly", "weekdays": [False]}):
            with self.subTest(rule=rule), self.assertRaises(ValidationError):
                self.create(rule)
        with self.assertRaises(ValidationError):
            self.create({"frequency": "daily"}, date=None)

    def test_legacy_schema_migrates_without_erasing_data(self):
        legacy = Path(self.directory.name) / "legacy.sqlite3"
        with sqlite3.connect(legacy) as db:
            db.execute("""CREATE TABLE tasks (id TEXT PRIMARY KEY,title TEXT NOT NULL,description TEXT NOT NULL,
                priority TEXT NOT NULL,date TEXT,start_time TEXT,end_time TEXT,completed INTEGER NOT NULL,
                checklist TEXT NOT NULL,source TEXT NOT NULL,external_id TEXT,created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,deleted_at TEXT,UNIQUE(source,external_id))""")
            db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ("old", "原有任务", "备注", "neither", None, None, None, 1, "[]", "manual", None, "x", "x", None))
        db.close()
        loaded = Store(legacy).get("old")
        self.assertIsNone(loaded["repeat"])
        self.assertTrue(loaded["completed"])
        self.assertEqual(loaded["description"], "备注")


if __name__ == "__main__":
    unittest.main()
