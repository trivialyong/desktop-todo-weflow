"""Windows identity, relaunch metadata and opt-in login startup."""
from contextlib import contextmanager
from pathlib import Path
import ctypes
from ctypes import wintypes
import os
import sys
import uuid

BASE = Path(__file__).resolve().parent
APP_ID = "FloatingNotes.Desktop"
EXECUTABLE = BASE / ("DesktopTodo.exe" if (BASE / "DesktopTodo.exe").exists() else "桌面日程.exe")


class DesktopAnchor:
    """Give the board its own top-level taskbar identity while keeping it
    visible when Explorer processes Show Desktop.

    Board.changeEvent immediately restores a shell-minimized window; do not
    mark it WS_EX_TOOLWINDOW, which hides it from normal app/window listings.
    """
    def __init__(self):
        self.hwnd = None

    def attach(self, hwnd):
        if sys.platform != "win32":
            return
        user = ctypes.WinDLL("user32", use_last_error=True)
        getter = user.GetWindowLongPtrW
        getter.argtypes = [wintypes.HWND, ctypes.c_int]
        getter.restype = ctypes.c_ssize_t
        setter = user.SetWindowLongPtrW
        setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        setter.restype = ctypes.c_ssize_t
        style = getter(hwnd, -20)  # GWL_EXSTYLE
        desired = (style | 0x00040000) & ~0x00000080  # APPWINDOW, not TOOLWINDOW
        if style != desired:
            ctypes.set_last_error(0)
            result = setter(hwnd, -20, desired)
            if not result and ctypes.get_last_error():
                raise ctypes.WinError(ctypes.get_last_error())
        self.hwnd = hwnd


@contextmanager
def _com_sta():
    """Ensure COM STA is initialized for Windows Shell verbs (e.g. DelegateExecute)."""
    ole = ctypes.WinDLL("ole32")
    init = ole.CoInitializeEx
    init.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    init.restype = ctypes.c_long
    uninit = ole.CoUninitialize
    uninit.argtypes = []
    uninit.restype = None
    hr = init(None, 0x2 | 0x4)  # COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE
    try:
        yield
    finally:
        if isinstance(hr, int) and hr >= 0:
            uninit()


def _shell_execute(shell, target, parameters=None, directory=None):
    """Invoke ShellExecuteW and return its documented >32 success code."""
    execute = shell.ShellExecuteW
    execute.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                        wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    execute.restype = ctypes.c_void_p
    ctypes.set_last_error(0)
    return int(execute(None, "open", target, parameters, directory, 1) or 0)


def open_local_path(path):
    """Open a real local path through Windows Shell; report launch failure.

    Folders are handed to the shell with their own path instead of spawning a
    second ``explorer.exe`` from this embedded Python process. Spawning that
    copy inherits our working directory and environment, which on some Windows
    setups ends in "explorer.exe - Application Error (0xc0000142)" and leaves
    the folder unopened. The shell's own folder verb reuses the running desktop
    process (via COM STA DelegateExecute) and also respects a replaced default
    file manager. Only when that verb is unavailable do we retry with the
    system Explorer executable, from the Windows directory, never from the
    application directory.
    """
    path = Path(path).resolve()
    if not path.exists():
        raise OSError("指定的文件或目录不存在")
    if sys.platform != "win32":
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            raise OSError("系统未能打开指定路径")
        return
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    with _com_sta():
        if path.is_dir():
            result = _shell_execute(shell, str(path))
            if result > 32:
                return
            windir = Path(os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows")
            explorer = windir / "explorer.exe"
            result = _shell_execute(shell, str(explorer), f'"{path}"', str(windir))
            if result > 32:
                return
        else:
            result = _shell_execute(shell, str(path), None, str(path.parent))
            if result > 32:
                return
    error = ctypes.get_last_error() or result
    detail = f"（错误 {error}）" if error else ""
    raise OSError(f"Windows 未能打开指定路径{detail}，请检查资源管理器和文件关联")


def startup_enabled():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            value, _ = winreg.QueryValueEx(key, APP_ID)
            return value == f'"{EXECUTABLE}" --tray'
    except FileNotFoundError:
        return False


def set_startup(enabled):
    if sys.platform != "win32":
        raise RuntimeError("开机启动仅支持 Windows")
    import winreg
    if enabled and not EXECUTABLE.is_file():
        raise RuntimeError("请先运行 tools/build_app.ps1 生成应用入口")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        if enabled:
            winreg.SetValueEx(key, APP_ID, 0, winreg.REG_SZ, f'"{EXECUTABLE}" --tray')
        else:
            try:
                winreg.DeleteValue(key, APP_ID)
            except FileNotFoundError:
                pass


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def parse(cls, text):
        return cls((ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le))


class PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class Variant(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
                ("value", ctypes.c_void_p), ("padding", ctypes.c_void_p)]


def configure_window(hwnd):
    """A taskbar pin relaunches our own EXE, including when started from a BAT."""
    if sys.platform != "win32" or not EXECUTABLE.exists():
        return
    shell = ctypes.windll.shell32
    get_store = shell.SHGetPropertyStoreForWindow
    get_store.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    get_store.restype = ctypes.c_long
    store = ctypes.c_void_p()
    iid = GUID.parse("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
    if get_store(hwnd, ctypes.byref(iid), ctypes.byref(store)) < 0:
        raise OSError("无法设置任务栏属性")
    _write_properties(store)


def configure_shortcut(path):
    get_store = ctypes.windll.shell32.SHGetPropertyStoreFromParsingName
    get_store.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                         ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    get_store.restype = ctypes.c_long
    store = ctypes.c_void_p()
    iid = GUID.parse("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
    ctypes.windll.ole32.CoInitialize(None)
    try:
        result = get_store(str(Path(path).resolve()), None, 2, ctypes.byref(iid), ctypes.byref(store))
        if result < 0:
            raise OSError(f"无法设置快捷方式属性：{path} (HRESULT 0x{result & 0xffffffff:08x})")
        _write_properties(store)
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    finally:
        ctypes.windll.ole32.CoUninitialize()


def _write_properties(store):
    vtable = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                  ctypes.POINTER(PropertyKey), ctypes.POINTER(Variant))(vtable[6])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
    commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[7])
    try:
        icon = BASE / "assets/app-rounded.ico"
        for pid, value in ((2, f'"{EXECUTABLE}"'), (3, f'{icon if icon.exists() else EXECUTABLE},0'),
                           (4, "桌面日程"), (5, APP_ID)):
            key = PropertyKey(GUID.parse("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), pid)
            buffer = ctypes.create_unicode_buffer(value)
            variant = Variant(31, (ctypes.c_ushort * 3)(), ctypes.cast(buffer, ctypes.c_void_p), None)
            if set_value(store, ctypes.byref(key), ctypes.byref(variant)) < 0:
                raise OSError("任务栏属性写入失败")
        commit(store)
    finally:
        release(store)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--shortcut", type=Path, required=True)
    args = parser.parse_args()
    configure_shortcut(args.shortcut)
