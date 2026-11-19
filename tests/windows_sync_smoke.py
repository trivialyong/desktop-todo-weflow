"""Native DPAPI round-trip and read-only diagnosis; uses no real API Key."""
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sync_secrets import KeyVault
from wechat_sync import SyncError, WechatCLI, defaults, find_cli


with tempfile.TemporaryDirectory() as directory:
    vault = KeyVault(directory)
    dummy = "test-local-encryption-key-not-real"
    vault.save(dummy)
    assert vault.exists()
    assert dummy.encode() not in vault.path.read_bytes()
    assert vault.load() == dummy
    vault.clear()
    assert not vault.exists()
print("Windows user-key encryption round-trip passed; no real credentials used")

try:
    path = find_cli()
    print("Located existing wechat-cli:", path)
    status = WechatCLI(defaults()).status()
    print("WeChat connection is ready:", bool(status.get("connected")))
except SyncError as exc:
    print("WeChat diagnosis:", str(exc))
