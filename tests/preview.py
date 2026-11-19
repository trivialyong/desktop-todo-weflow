"""Isolated sample board for manual UI review; data is removed on exit."""
from pathlib import Path
import sys
import tempfile
from datetime import date

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import main
from store import Store

with tempfile.TemporaryDirectory() as directory:
    store = Store(Path(directory) / "tasks.sqlite3")
    today = date.today().isoformat()
    for task in [
        {"title": "完成社区与人口小组作业规划", "priority": "important_urgent", "start_time": "09:00", "end_time": "10:30",
         "description": "确认分工，整理资料与下一步计划。"},
        {"title": "准备献血慰问", "priority": "important_not_urgent", "start_time": "14:00", "end_time": "15:00"},
        {"title": "确认学术讲座的报名信息", "priority": "urgent_not_important", "source": "wechat", "external_id": "preview:1"},
        {"title": "整理本周的阅读笔记", "priority": "neither"},
        {"title": "列出今天最重要的三件事", "priority": "important_not_urgent", "completed": True},
    ]:
        store.create({**task, "date": today})
    store.note(today, "留一点空白，给临时发生的好事情。")
    sys.argv = [sys.argv[0], "--data-dir", directory, "--port", "18766"]
    main()
