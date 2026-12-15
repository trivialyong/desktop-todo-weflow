"""Application entry point. HTTP service also runs without the desktop UI."""
from __future__ import annotations
import argparse
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import secrets
import sys
import hashlib
from api import make_server, start_server
from store import Store

BASE = Path(__file__).resolve().parent


def instance_name(data_dir):
    return "FloatingNotes-" + hashlib.sha256(str(data_dir.resolve()).casefold().encode()).hexdigest()[:24]


def activate_instance(data_dir):
    from PySide6.QtNetwork import QLocalSocket
    socket = QLocalSocket()
    socket.connectToServer(instance_name(data_dir))
    if not socket.waitForConnected(1000):
        return False
    socket.write(b"show")
    socket.waitForBytesWritten(1000)
    socket.disconnectFromServer()
    return True


def listen_for_activation(window, data_dir):
    from PySide6.QtNetwork import QLocalServer
    server = QLocalServer(window)
    name = instance_name(data_dir)
    QLocalServer.removeServer(name)
    if not server.listen(name):
        raise RuntimeError("无法创建应用唤醒入口：" + server.errorString())

    def reveal():
        while server.hasPendingConnections():
            socket = server.nextPendingConnection()
            window.restore_window()
            socket.disconnectFromServer()
            socket.deleteLater()
    server.newConnection.connect(reveal)
    return server


def load_config(data_dir, port_override=None):
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "config.json"
    if path.exists():
        config = json.loads(path.read_text(encoding="utf-8"))
    else:
        config = {"port": 18765, "token": secrets.token_urlsafe(32)}
        path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    if not isinstance(config.get("token"), str) or len(config["token"]) < 24:
        raise ValueError("config.json 中的 token 须至少 24 位")
    port = port_override if port_override is not None else config.get("port")
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("端口必须为 1024 到 65535 的整数")
    return {**config, "port": port}


def acquire_lock(data_dir):
    lock = (data_dir / "app.lock").open("a+b")
    if lock.seek(0, 2) == 0:
        lock.write(b"0")
        lock.flush()
    lock.seek(0)
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock


def notify_error(title, text):
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
    else:
        print(f"{title}: {text}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="悬浮便签：桌面待办与本机 Agent 接口")
    parser.add_argument("--data-dir", type=Path, default=BASE / "data")
    parser.add_argument("--port", type=int)
    parser.add_argument("--headless", action="store_true", help="仅运行 Agent API")
    parser.add_argument("--tray", action="store_true", help="启动后隐藏到系统托盘")
    args = parser.parse_args()
    server = lock = handler = running_thread = activation_server = None
    try:
        config = load_config(args.data_dir, args.port)
        if not args.headless:
            from desktop import create_application
            application = create_application()
        lock = acquire_lock(args.data_dir)
        if lock is None:
            if not args.headless and activate_instance(args.data_dir):
                return 0
            notify_error("悬浮便签", "程序已经在运行。若是更新前的旧版本，请从旧窗口菜单选择退出后重新启动。")
            return 1
        handler = RotatingFileHandler(args.data_dir / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        logging.getLogger().addHandler(handler)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        store = Store(args.data_dir / "tasks.sqlite3")
        api_error = None
        try:
            server = make_server(store, config["token"], config["port"])
        except OSError as exc:
            api_error = str(exc)
            logging.exception("API startup failed")
        if args.headless:
            if api_error:
                raise RuntimeError(f"接口无法启动：{api_error}")
            print(f"Agent API: http://127.0.0.1:{config['port']} (Ctrl+C to stop)", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            return 0
        from desktop import create_application, Board
        application = create_application()
        activation_server = None
        if server:
            running_thread = start_server(server)
        window = Board(store, config, api_error)
        activation_server = listen_for_activation(window, args.data_dir)
        # A launcher can pass SW_HIDE/SW_SHOWMINNOACTIVE in STARTUPINFO.
        # Normalize once after Windows has applied that first-show setting.
        from PySide6.QtCore import QTimer
        if args.tray:
            QTimer.singleShot(100, lambda: window.minimize_to_tray() if not window.isVisible() else None)
        else:
            window.show()
            QTimer.singleShot(100, window.restore_window)
        return application.exec()
    except Exception as exc:
        logging.exception("Application failed")
        if args.headless:
            print(f"启动失败：{exc}", file=sys.stderr)
        else:
            notify_error("启动失败", str(exc))
        return 1
    finally:
        if activation_server:
            activation_server.close()
        if server:
            if running_thread:
                server.shutdown()
                running_thread.join(timeout=3)
            server.server_close()
        if lock:
            lock.close()
        if handler:
            logging.getLogger().removeHandler(handler)
            handler.close()


if __name__ == "__main__":
    sys.exit(main())
