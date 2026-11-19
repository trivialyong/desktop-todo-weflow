"""Exercise the installed EXE with isolated data, including taskbar relaunch IPC."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

ROOT = Path(os.environ.get("DESKTOP_TODO_NATIVE_ROOT", Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(ROOT))
from desktop import create_application
from app import instance_name
from PySide6.QtNetwork import QLocalSocket

application = create_application()
with tempfile.TemporaryDirectory() as directory:
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    executable = ROOT / ("DesktopTodo.exe" if (ROOT / "DesktopTodo.exe").exists() else "桌面日程.exe")
    args = [str(executable), "--data-dir", directory, "--port", str(port), "--tray"]
    environment = dict(os.environ, PYTHONHOME="Z:\\missing", PYTHONPATH="Z:\\missing")
    process = subprocess.Popen(args, cwd=tempfile.gettempdir(), env=environment)
    try:
        deadline = time.monotonic() + 20
        healthy = False
        while time.monotonic() < deadline:
            if process.poll() is not None:
                log = Path(directory) / "app.log"
                detail = log.read_text(encoding="utf-8") if log.exists() else "no app log"
                raise AssertionError(f"Native app exited before startup ({process.returncode}): {detail}")
            try:
                config = json.loads((Path(directory) / "config.json").read_text())
                request = Request(f"http://127.0.0.1:{port}/health",
                                  headers={"Authorization": "Bearer " + config["token"]})
                with urlopen(request, timeout=1) as response:
                    healthy = json.load(response)["status"] == "ok"
                if healthy:
                    break
            except (OSError, ValueError):
                time.sleep(0.1)
        assert healthy, "Native app failed to start its API"
        # A second EXE invocation must restore the first instance and exit cleanly.
        second = subprocess.run(args[:-1], timeout=10, cwd=tempfile.gettempdir(), env=environment)
        assert second.returncode == 0, second.returncode
        assert process.poll() is None
        connection = QLocalSocket()
        connection.connectToServer(instance_name(Path(directory)))
        assert connection.waitForConnected(2000), "No window activation server"
        connection.disconnectFromServer()
        log = Path(directory) / "app.log"
        assert not log.read_text(encoding="utf-8"), log.read_text(encoding="utf-8")
        print("Native EXE passed: standalone runtime, arbitrary working directory, ignored Python env, API, tray startup and second-instance restore")
    finally:
        # Only the isolated test process created here is stopped.
        process.terminate()
        process.wait(timeout=10)
