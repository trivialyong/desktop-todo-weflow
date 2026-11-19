"""User-scoped Windows DPAPI storage. No key enters SQLite or the Agent API."""
from pathlib import Path
import ctypes
from ctypes import wintypes
import os
import sys

from wechat_sync import SyncError


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    if sys.platform != "win32":
        raise SyncError("API Key 安全保存需要 Windows 用户加密服务")
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source, target = Blob(len(data), buffer), Blob()
    crypt = ctypes.windll.crypt32
    if decrypt:
        function = crypt.CryptUnprotectData
        function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                             ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        success = function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        function = crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
                             ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        success = function(ctypes.byref(source), "桌面日程 DeepSeek", None, None, None, 1, ctypes.byref(target))
    if not success:
        raise SyncError("无法保存或解密 API Key。请在当前 Windows 账户中重新填写。")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class KeyVault:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / "deepseek-key.bin"

    def exists(self):
        return self.path.is_file()

    def save(self, key):
        key = key.strip()
        if not key or len(key) > 512 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise SyncError("API Key 格式无效，请粘贴完整密钥")
        encrypted = protect(key.encode("utf-8"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_bytes(encrypted)
        os.replace(temporary, self.path)

    def load(self):
        if not self.exists():
            raise SyncError("请先在「AI 与连接」中填写 DeepSeek API Key")
        try:
            return protect(self.path.read_bytes(), decrypt=True).decode("utf-8")
        except (OSError, ValueError):
            raise SyncError("API Key 无法读取，请在当前 Windows 账户中重新填写") from None

    def clear(self):
        self.path.unlink(missing_ok=True)
