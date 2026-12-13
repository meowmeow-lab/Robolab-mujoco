"""本机方舟配置。密钥由当前 Windows 用户的 DPAPI 保护。"""
import base64
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import sys

try:
    import win32crypt
    from pywintypes import error as WindowsErrorCode
except ImportError:
    win32crypt = None
    WindowsErrorCode = OSError

CONFIG = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "RoboLab" / "ark.json"


def read_config():
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        if win32crypt is None:
            raise ImportError
        blob = base64.b64decode(data["key_dpapi"], validate=True)
        key = win32crypt.CryptUnprotectData(blob, None, None, None, 1)[1].decode("ascii")
        model = data["model"]
        if isinstance(model, str) and model.strip() and key:
            return model, key
    except FileNotFoundError:
        pass
    except (ImportError, OSError, ValueError, KeyError, TypeError, WindowsErrorCode):
        print("无法读取方舟配置，请在网页重新保存。", file=sys.stderr)
    return "", ""


def save_config(model, key):
    if win32crypt is None:
        raise ValueError("保存密钥需要 Windows 的 pywin32，请使用项目的 Anaconda 环境。") from None
    try:
        blob = win32crypt.CryptProtectData(key.encode("ascii"), "RoboLab", None, None, None, 1)
        data = {"model": model, "key_dpapi": base64.b64encode(blob).decode("ascii")}
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=CONFIG.parent, delete=False) as tmp:
            tmp.write(json.dumps(data, indent=2).encode())
        try:
            os.replace(tmp.name, CONFIG)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    except (OSError, WindowsErrorCode):
        raise ValueError("无法加密或写入本机配置，请检查当前用户权限。") from None
