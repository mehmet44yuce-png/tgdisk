"""Parolasız açılış: ana anahtarı Windows DPAPI ile bu kullanıcı hesabına bağlı saklar.

Dosya: <veri klasörü>\\master.dpapi. Yalnızca aynı Windows kullanıcısı (aynı bilgisayarda)
çözebilir. İçinde kasanın parmak izi de vardır; kasa değişirse (yeniden init) hatırlanan
anahtar sessizce yok sayılır. Telegram'daki veriler bundan etkilenmez, hep şifrelidir.
"""

from __future__ import annotations

import hashlib
import json
import sys

from . import crypto
from .config import Paths

_ENTROPY = b"tgdisk/remember/v1"


def _file(paths: Paths):
    return paths.home / "master.dpapi"


def _vault_fp(vault: dict) -> str:
    # Kurtarma anahtarıyla sarılmış ana anahtar yalnızca yeni kasada değişir;
    # parola değişince (passwd) değişmez, hatırlanan anahtar geçerli kalır.
    return hashlib.sha256(vault["master_by_recovery"].encode()).hexdigest()


def _linux() -> bool:
    return sys.platform.startswith("linux")


def available() -> bool:
    """Bu sistemde anahtar hatırlanabilir mi (Linux'ta parola kasası gerekir)."""
    if _linux():
        from . import remember_linux
        return remember_linux.available()
    return sys.platform == "win32"


def has_remembered(paths: Paths) -> bool:
    if _linux():
        from . import remember_linux
        return remember_linux.fetch(paths.home) is not None
    return _file(paths).exists()


def save_remembered(paths: Paths, master: bytes, vault: dict) -> None:
    data = json.dumps({"v": 1, "vault": _vault_fp(vault), "key": crypto.b64e(master)}).encode()
    if _linux():
        from . import remember_linux
        remember_linux.store(paths.home, data)       # Unavailable (OSError) yukarı çıkar
        return
    paths.home.mkdir(parents=True, exist_ok=True)
    _file(paths).write_bytes(protect(data))


def load_remembered(paths: Paths, vault: dict) -> bytes | None:
    if _linux():
        from . import remember_linux
        raw = remember_linux.fetch(paths.home)
    else:
        f = _file(paths)
        if sys.platform != "win32" or not f.exists():
            return None
        try:
            raw = unprotect(f.read_bytes())
        except OSError:
            return None
    if raw is None:
        return None
    try:
        info = json.loads(raw)
        if info.get("v") != 1 or info.get("vault") != _vault_fp(vault):
            return None
        return crypto.b64d(info["key"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def forget(paths: Paths) -> bool:
    if _linux():
        from . import remember_linux
        return remember_linux.delete(paths.home)
    f = _file(paths)
    existed = f.exists()
    f.unlink(missing_ok=True)
    return existed


# ---------------------------------------------------------------- DPAPI (ctypes)


def protect(data: bytes) -> bytes:
    return _dpapi("CryptProtectData", data)


def unprotect(data: bytes) -> bytes:
    return _dpapi("CryptUnprotectData", data)


def _dpapi(fn_name: str, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI yalnızca Windows'ta var")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b: bytes):
        buf = ctypes.create_string_buffer(b, len(b))
        return Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    fn = getattr(crypt32, fn_name)
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    inp, _keep1 = blob(data)
    ent, _keep2 = blob(_ENTROPY)
    out = Blob()
    CRYPTPROTECT_UI_FORBIDDEN = 0x1
    if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None,
              CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise OSError(f"{fn_name} başarısız (hata {ctypes.get_last_error()})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
