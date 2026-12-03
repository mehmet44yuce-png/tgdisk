"""Tepsi ve sihirbazın açtığı küçük pencereler (P-0001..P-0004).

Her pencere ayrı bir süreçtir: paketlenmiş kurulumda `TgDisk-Sihirbaz.exe --pencere <ad>`,
geliştirme kurulumunda `python -m tgdisk.gui --pencere <ad>`. Aynı adlı pencere bir kez açılır
(adlı Windows muteksi); ikinci istek var olan pencereyi öne getirir.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ..config import Paths

# ad → (kod, başlık, genişlik, yükseklik)
WINDOWS = {
    "guncellemeler": ("P-0001", "TgDisk: Güncellemeler", 900, 640),
    "yeni-surum": ("P-0002", "TgDisk: Yeni sürüm", 560, 560),
    "toplu": ("P-0003", "TgDisk: Toplu yükleme", 580, 620),
    "kapat": ("P-0004", "TgDisk: Sürücüyü kapat", 520, 360),
}


def window_command(name: str | None, paths: Paths, executable: str | None = None,
                   frozen: bool | None = None) -> list[str]:
    """name=None: kurulum sihirbazının kendisi (tepsideki Ayarlar)."""
    exe = executable or sys.executable
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    extra = [] if name is None else ["--pencere", name]
    if frozen:
        cmd = [str(Path(exe).with_name("TgDisk-Sihirbaz.exe")), *extra]
    else:
        gui = exe
        if gui.lower().endswith("python.exe"):          # pencere: konsolsuz yorumlayıcı
            gui = gui[: -len("python.exe")] + "pythonw.exe"
        cmd = [gui, "-m", "tgdisk.gui", *extra]
    return cmd + ["--home", str(paths.home)]


def launch_wizard(paths: Paths) -> None:
    _spawn(window_command(None, paths))


def launch_window(name: str, paths: Paths) -> None:
    if name not in WINDOWS:
        raise ValueError(f"Bilinmeyen pencere: {name}")
    _spawn(window_command(name, paths))


def _spawn(cmd: list[str]) -> None:
    flags = 0
    if sys.platform == "win32":
        # konsol yok; sürücünün iş nesnesine bağlı kalmasın (sürücü kapanınca pencere ölmesin)
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                 | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000))
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
    except OSError:
        if not flags:
            raise
        # iş nesnesi ayrılmaya izin vermiyorsa ayrılmadan aç
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags & ~0x01000000, close_fds=True)


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class WindowApi:
    """Pencerelerin Python tarafı (pywebview js_api). Her çağrı {ok, ...} ya da {ok:false, error}."""

    def __init__(self, paths: Paths, name: str, upd=None, download_dir: Path | None = None):
        from .. import updater
        self._paths, self._name = paths, name
        self._upd = upd or updater
        self._download_dir = Path(download_dir) if download_dir else (
            Path(tempfile.gettempdir()) / "TgDisk" / "guncelleme")
        self._release = None
        self._progress = {"text": "", "done": 0, "total": 0}
        self._window = None

    def _close(self) -> None:
        if self._window is not None:
            self._window.destroy()

    def state(self) -> dict:
        from .. import __version__
        from ..mount import read_status
        kod, title, *_ = WINDOWS[self._name]
        out = {"ok": True, "name": self._name, "kod": kod, "title": title,
               "version": __version__, "packaged": bool(self._upd.is_packaged())}
        st = read_status(self._paths.home) or {}
        out["drive"] = {k: st.get(k) for k in ("drive", "pending")}
        out["limit"] = st.get("limit") or {}
        if self._name == "yeni-surum":
            self._release = self._upd.check(__version__)
            out["update"] = None if self._release is None else {
                "version": self._release.version,
                "notes": self._upd.fetch_notes(self._release, __version__)}
        return out

    def changelog(self) -> dict:
        from .. import surumler
        items = surumler.load_changelog()
        return {"ok": True, "items": items, "turler": surumler.TURLER,
                "unread": surumler.unread(self._paths.home, items),
                "codes": surumler.load_codes()}

    def mark_read(self, versions: list) -> dict:
        from .. import surumler
        surumler.mark_read(self._paths.home, [str(v) for v in versions])
        return {"ok": True}

    def copy_text(self, text: str) -> dict:
        from .platform import make_platform
        if not isinstance(text, str) or not 0 < len(text) <= 64:
            return {"ok": False, "error": "Kopyalanacak kod geçersiz."}
        return {"ok": bool(make_platform().copy_text(text))}

    def progress(self) -> dict:
        return {"ok": True, **self._progress}

    def update_now(self) -> dict:
        from .. import __version__
        from ..updater import UpdateError
        rel = self._release or self._upd.check(__version__)
        if rel is None:
            return {"ok": False, "error": "Yeni sürüm bulunamadı. Daha sonra yeniden deneyin."}
        if not self._upd.is_packaged():
            return {"ok": False, "error": "Bu bilgisayardaki TgDisk geliştirme kurulumu; "
                                          "yeni sürümü kaynak koddan alın."}

        def prog(done: int, total: int) -> None:
            mb = done / 1024 / 1024
            tot = f" / {total / 1024 / 1024:.0f} MB" if total else " MB"
            self._progress = {"text": f"İndiriliyor: {mb:.0f}{tot}", "done": done,
                              "total": total}

        self._progress = {"text": "İndiriliyor...", "done": 0, "total": 0}
        try:
            path = self._upd.download(rel, self._download_dir, progress=prog)
        except UpdateError as e:
            self._progress = {"text": "", "done": 0, "total": 0}
            return {"ok": False, "error": str(e)}
        text = ("Kuruluyor: sistem parolanız sorulacak; TgDisk klasörü kapanıp yeni sürümle "
                "açılacak." if sys.platform.startswith("linux")
                else "Kuruluyor: T: sürücüsü kapanıp yeni sürümle açılacak.")
        self._progress = {"text": text, "done": 1, "total": 1}
        self._upd.run_installer(path)
        self._close()
        return {"ok": True}

    def later(self) -> dict:
        if self._release is not None:
            write_json(self._paths.home / "guncelleme.json", {"sonra": self._release.version})
        self._close()
        return {"ok": True}

    def choose(self, mod: str) -> dict:
        if mod not in ("guvenli", "risk"):
            return {"ok": False, "error": "Geçersiz seçim."}
        path = self._paths.home / "toplu.json"
        try:                                    # "soruldu" kalsın: pencere yeniden açılmasın
            data = json.loads(path.read_text(encoding="utf-8"))
            data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            data = {}
        data.update({"secim": mod, "zaman": time.time()})
        write_json(path, data)
        self._close()
        return {"ok": True}

    def stop_drive(self) -> dict:
        from ..mount import stop_file
        stop_file(self._paths.home).write_text("", encoding="utf-8")
        self._close()
        return {"ok": True}

    def close_window(self) -> dict:
        self._close()
        return {"ok": True}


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
