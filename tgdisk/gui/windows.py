"""Tepsi ve sihirbazın açtığı küçük pencereler (P-0001..P-0004).

Her pencere ayrı bir süreçtir: paketlenmiş kurulumda `TgDisk-Sihirbaz.exe --pencere <ad>`,
geliştirme kurulumunda `python -m tgdisk.gui --pencere <ad>`. Aynı adlı pencere bir kez açılır
(adlı Windows muteksi); ikinci istek var olan pencereyi öne getirir.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from ..config import Paths

# ad → (kod, başlık, genişlik, yükseklik)
WINDOWS = {
    "guncellemeler": ("P-0001", "TgDisk: Güncellemeler", 900, 640),
    "yeni-surum": ("P-0002", "TgDisk: Yeni sürüm", 560, 560),
    "toplu": ("P-0003", "TgDisk: Toplu yükleme", 560, 520),
    "kapat": ("P-0004", "TgDisk: Sürücüyü kapat", 520, 360),
}


def window_command(name: str, paths: Paths, executable: str | None = None,
                   frozen: bool | None = None) -> list[str]:
    exe = executable or sys.executable
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if frozen:
        cmd = [str(Path(exe).with_name("TgDisk-Sihirbaz.exe")), "--pencere", name]
    else:
        gui = exe
        if gui.lower().endswith("python.exe"):          # pencere: konsolsuz yorumlayıcı
            gui = gui[: -len("python.exe")] + "pythonw.exe"
        cmd = [gui, "-m", "tgdisk.gui", "--pencere", name]
    return cmd + ["--home", str(paths.home)]


def launch_window(name: str, paths: Paths) -> None:
    if name not in WINDOWS:
        raise ValueError(f"Bilinmeyen pencere: {name}")
    flags = 0
    if sys.platform == "win32":
        # konsol yok; sürücünün iş nesnesine bağlı kalmasın (sürücü kapanınca pencere ölmesin)
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                 | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000))
    try:
        subprocess.Popen(window_command(name, paths), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
    except OSError:
        if not flags:
            raise
        # iş nesnesi ayrılmaya izin vermiyorsa ayrılmadan aç
        subprocess.Popen(window_command(name, paths), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags & ~0x01000000, close_fds=True)


_held = []   # açık muteks tutamaçları (süreç bitene dek)


def single_instance(name: str) -> bool:
    """Bu pencere adı için ilk örnek miyiz? İkinciyse var olan pencereyi öne getirir."""
    if sys.platform != "win32":
        return True
    import ctypes
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, f"Local\\TgDisk-pencere-{name}")
    if kernel32.GetLastError() == 183:          # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        title = WINDOWS.get(name, (None, None))[1]
        if title:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                user32.ShowWindow(hwnd, 9)          # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
        return False
    _held.append(handle)
    return True
