"""Windows shell integration: Show Desktop must leave the resident board visible.

Uses an isolated board and restores the shell state even on failure.
"""
from pathlib import Path
import ctypes
from ctypes import wintypes
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop import Board, create_application
from store import Store
from windows_app import GUID
from PySide6.QtTest import QTest


def toggle_desktop():
    """Invoke the shell's documented IShellDispatch4.ToggleDesktop method."""
    ole = ctypes.OleDLL("ole32")
    initialized = ole.CoInitializeEx(None, 2)
    obj = ctypes.c_void_p()
    clsid = GUID.parse("13709620-c279-11ce-a49e-444553540000")
    iid = GUID.parse("00020400-0000-0000-c000-000000000046")
    ole.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                    ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    try:
        ole.CoCreateInstance(ctypes.byref(clsid), None, 5, ctypes.byref(iid), ctypes.byref(obj))
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        names = (wintypes.LPWSTR * 1)("ToggleDesktop")
        dispid = ctypes.c_long()
        iid_null = GUID()
        get_names = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(GUID),
            ctypes.POINTER(wintypes.LPWSTR), wintypes.UINT, wintypes.DWORD, ctypes.POINTER(ctypes.c_long))(table[5])
        hr = get_names(obj, ctypes.byref(iid_null), names, 1, 0, ctypes.byref(dispid))
        if hr < 0:
            raise OSError(f"GetIDsOfNames failed: {hr}")
        class Params(ctypes.Structure):
            _fields_ = [("args", ctypes.c_void_p), ("named", ctypes.c_void_p),
                        ("count", wintypes.UINT), ("named_count", wintypes.UINT)]
        invoke = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(GUID),
            wintypes.DWORD, wintypes.WORD, ctypes.POINTER(Params), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(table[6])
        params = Params()
        hr = invoke(obj, dispid, ctypes.byref(iid_null), 0, 1, ctypes.byref(params), None, None, None)
        if hr < 0:
            raise OSError(f"ToggleDesktop failed: {hr}")
    finally:
        if obj:
            table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(obj)
        if initialized in (0, 1):
            ole.CoUninitialize()


def main():
    app = create_application()
    user = ctypes.WinDLL("user32")
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory)/"tasks.sqlite3")
        store.set_setting("pinned", False)
        board = Board(store, {"port": 18765, "token": "fixture"})
        board.show()
        QTest.qWait(200)
        toggled = False
        try:
            style = user.GetWindowLongPtrW(int(board.winId()), -20)
            assert style & 0x00040000, "resident board is not a normal taskbar app window"
            assert not style & 0x00000080, "resident board must remain visible in normal window listings"
            toggle_desktop()
            toggled = True
            QTest.qWait(600)
            assert user.IsWindowVisible(int(board.winId())), "Show Desktop hid the board"
            assert not user.IsIconic(int(board.winId())), "Show Desktop minimized the board"
            assert board.isVisible() and not board.hidden_to_tray
            print("Show Desktop passed: unpinned resident board remains visible, not minimized, not in tray")
        finally:
            if toggled:
                toggle_desktop()
                QTest.qWait(200)
            board.quitting = True
            board.close()
            app.processEvents()


if __name__ == "__main__":
    main()
