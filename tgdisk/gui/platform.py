"""Sihirbazın Windows'a dokunan işleri (testlerde sahtesi kullanılır)."""

from __future__ import annotations

import os
import sys
import tempfile
import webbrowser
from pathlib import Path

from ..config import Paths


def _run_elevated_and_wait(exe: str, params: str) -> int | None:
    """Yönetici izniyle (UAC) çalıştırır ve bitmesini bekler. İzin reddedilirse None."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
                    ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE)]

    SEE_MASK_NOCLOSEPROCESS = 0x40
    SW_SHOWNORMAL = 1                    # msiexec /qb kendi ilerleme penceresini gösterir
    info = SHELLEXECUTEINFOW(cbSize=ctypes.sizeof(SHELLEXECUTEINFOW),
                             fMask=SEE_MASK_NOCLOSEPROCESS, lpVerb="runas", lpFile=exe,
                             lpParameters=params, nShow=SW_SHOWNORMAL)
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    if not shell32.ShellExecuteExW(ctypes.byref(info)) or not info.hProcess:
        return None
    try:
        kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


class Platform:
    def __init__(self, app_dir: Path | None = None, download_dir: Path | None = None):
        self._app_dir = Path(app_dir) if app_dir else Path(sys.executable).parent
        self._download_dir = (Path(download_dir) if download_dir
                              else Path(tempfile.gettempdir()) / "TgDisk")

    def winfsp_installed(self) -> bool:
        from ..mount import winfsp_installed
        return winfsp_installed()

    def install_winfsp(self) -> bool:
        """WinFsp'i kurar: kurulum programının program klasörüne bıraktığı paketi, o yoksa
        sabit sürümü indirip (özeti doğrulanır) kullanır. İndirme olmazsa DownloadError."""
        from .. import thirdparty
        msi = self._app_dir / "winfsp.msi"
        if not msi.is_file():
            msi = thirdparty.fetch_verified(thirdparty.WINFSP_MSI_URL,
                                            thirdparty.WINFSP_MSI_SHA256,
                                            self._download_dir / "winfsp.msi")
        _run_elevated_and_wait("msiexec.exe", f'/i "{msi}" /qb')
        return self.winfsp_installed()

    def start_drive(self, paths: Paths) -> bool:
        from ..autostart import start_background
        return start_background(paths)

    def drive_running(self, paths: Paths) -> bool:
        from ..autostart import is_running
        return is_running(paths)

    def autostart_state(self, paths: Paths) -> str:
        from ..autostart import autostart_state
        return autostart_state(paths)

    def set_autostart(self, paths: Paths, on: bool) -> str:
        """Sihirbazdan açılış ayarı: başka bir kurulumun kaydını asla değiştirmez.
        Dönüş: "on" / "off" / "foreign"."""
        from .. import autostart
        if on:
            r = autostart.enable_autostart(paths, start_now=False)
            return "on" if r == "on" else "foreign"
        return "off" if autostart.disable_autostart(paths, only_ours=True) else "foreign"

    def drive_ready(self, drive: str) -> bool:
        return os.path.isdir(drive.rstrip("\\/") + "\\")

    def open_drive(self, drive: str) -> None:
        os.startfile(drive.rstrip("\\/") + "\\")       # Gezgin'de açar (konsol açmaz)

    def open_url(self, url: str) -> None:
        webbrowser.open(url)
