"""Agent adapter: import upsert_tasks, or pass a JSON file on the command line."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

DEFAULT_CONFIG = Path(__file__).resolve().parent / "data" / "config.json"


def upsert_tasks(tasks, config_path=DEFAULT_CONFIG, timeout=15):
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    request = Request(f"http://127.0.0.1:{config['port']}/api/tasks/batch",
                      data=json.dumps({"tasks": tasks}, ensure_ascii=False).encode("utf-8"),
                      headers={"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"},
                      method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get("error", str(exc))
        except ValueError:
            detail = str(exc)
        raise RuntimeError(f"API {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError("无法连接悬浮便签，请先启动小程序或 headless 服务") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="将 Agent 整理的任务 JSON 批量写入桌面便签")
    parser.add_argument("file", type=Path, help='JSON 文件：任务数组或 {"tasks": [...]}')
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    try:
        data = json.loads(args.file.read_text(encoding="utf-8-sig"))
        tasks = data["tasks"] if isinstance(data, dict) else data
        result = upsert_tasks(tasks, args.config)
        for item in result["results"]:
            print(f"{item['action']}: {item['task']['title']}")
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        parser.exit(1, f"写入失败：{exc}\n")
