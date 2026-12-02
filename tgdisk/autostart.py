"""Windows açılışında T: sürücüsünü gizli başlatma (HKCU Run + wscript ile gizli VBS)."""

from __future__ import annotations

import subprocess
import sys

from .app import AppError
from .config import Paths

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TgDisk"


def _require_windows() -> None:
    if sys.platform != "win32":
        raise AppError("Otomatik başlatma yalnızca Windows'ta")


def is_running(paths: Paths) -> bool:
    from .app import AlreadyRunning, InstanceLock
    lock = InstanceLock(paths.home / "tgdisk.lock")
    try:
        lock.acquire()
    except AlreadyRunning:
        return True
    lock.release()
    return False


def _launch_vbs(vbs) -> None:
    """VBS'i pencere açmadan başlatır; başlatan terminal kapansa da yaşasın diye mümkünse
    iş nesnesinden ayrılır. (DETACHED_PROCESS kullanılmaz: alt süreçler pencere açardı.)"""
    base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    cmd = ["wscript.exe", "//B", "//Nologo", str(vbs)]
    try:
        subprocess.Popen(cmd, creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except OSError:
        subprocess.Popen(cmd, creationflags=base)


def enable_autostart(paths: Paths, start_now: bool) -> str:
    """Açılış kaydını yazar; start_now ise sürücüyü hemen de başlatır. "on" döner."""
    _require_windows()
    import winreg
    from .mount import autostart_vbs
    vbs = paths.home / "tgdisk-mount.vbs"
    vbs.write_bytes(autostart_vbs(sys.executable).encode("cp1254", errors="replace"))
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'wscript.exe //B //Nologo "{vbs}"')
    if start_now and not is_running(paths):
        _launch_vbs(vbs)
    return "on"


def disable_autostart(paths: Paths) -> None:
    _require_windows()
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        try:
            winreg.DeleteValue(k, RUN_NAME)
        except FileNotFoundError:
            pass
    (paths.home / "tgdisk-mount.vbs").unlink(missing_ok=True)
