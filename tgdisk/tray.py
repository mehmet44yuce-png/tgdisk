"""Saatin yanındaki TgDisk simgesi (yalnız `tgdisk mount --background`).

Simge, arka plandaki sürücü sürecinin içinde ayrı bir iş parçacığında çalışır (pystray).
Menü ve simge türü saf işlevlerden gelir (test edilir); pencereler ayrı süreçlerdir
(`gui.windows.launch_window`), böylece simge iş parçacığı hiçbir zaman beklemez.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .config import Paths

log = logging.getLogger(__name__)

UPDATE_EVERY = 6 * 3600


@dataclass
class TrayState:
    drive: str = "T:"
    running: bool = False
    error: str | None = None
    pending: int = 0
    sync: str | None = None          # Telegram bekletmesi gibi kısa durum notu
    update: object | None = None     # updater.Release
    packaged: bool = False
    limit: dict = field(default_factory=dict)
    unread: int = 0


def _num(x) -> str:
    try:
        return f"{float(x):g}"
    except (TypeError, ValueError):
        return "0"


def status_text(st: TrayState) -> str:
    if st.error:
        return st.error
    if not st.running:
        return "açılıyor..."
    if st.sync:
        return st.sync
    if st.pending:
        return f"{st.pending} dosya yükleniyor"
    return "hazır"


def menu_items(st: TrayState) -> list[tuple[str, str | None, bool]]:
    """(metin, eylem, etkin). Eylemi None olan satır bilgi satırıdır."""
    items: list[tuple[str, str | None, bool]] = []
    if st.update is not None:
        v = st.update.version
        if st.packaged:
            items.append((f"Güncelleme var: {v}, yükle", "guncelle", True))
        else:
            items.append((f"Yeni sürüm {v} yayında (geliştirme kurulumu: git ile alın)",
                          None, False))
    mod = st.limit.get("mod")
    if mod in ("guvenli", "risk"):
        today = f"bugün {_num(st.limit.get('bugun_gb'))} / {_num(st.limit.get('sinir_gb'))} GB"
        text = ("Toplu yükleme: güvenli hızda" if mod == "guvenli"
                else "Toplu yükleme: hepsi yükleniyor (risk sizde)")
        items.append((f"{text} ({today})", "toplu", True))
    if st.running:
        items.append((f"{st.drive} sürücüsünü aç", "ac", True))
    items.append((f"Durum: {status_text(st)}", None, False))
    items.append(("Güncellemeler" + (f" ({st.unread} yeni)" if st.unread else ""),
                  "guncellemeler", True))
    items.append(("Ayarlar", "ayarlar", True))
    if st.running:
        items.append(("Sürücüyü kapat", "kapat", True))
    else:
        items.append(("TgDisk'i kapat", "cik", True))
    return items


def icon_kind(st: TrayState) -> str:
    if st.error:
        return "hata"
    if st.limit.get("mod") == "guvenli":
        return "uyari"
    if st.update is not None:
        return "guncelleme"
    return "normal"


def tooltip(st: TrayState) -> str:
    if st.error:
        text = f"TgDisk: {st.error}"
    elif not st.running:
        text = "TgDisk: açılıyor"
    else:
        text = f"TgDisk: {st.drive} açık"
        if st.pending:
            text += f", {st.pending} dosya yükleniyor"
    return text[:120]                    # Windows ipucu sınırı 128 karakter


# ---------------------------------------------------------------- denetleyici (mantık)


class TrayController:
    """Durumu tutar, eylemleri pencerelere çevirir, güncellemeyi denetler. `tray` yalnızca
    update(state) ve notify(text) bilir; testlerde sahtesi kullanılır."""

    def __init__(self, paths: Paths, tray, upd=None, launch=None, open_drive=None,
                 clock=time.time):
        from . import updater
        if launch is None:
            from .gui.windows import launch_window as launch
        self.paths, self.tray = paths, tray
        self.upd = upd or updater
        self._launch = launch
        if open_drive is None:
            from .gui.platform import make_platform
            open_drive = make_platform().open_drive
        self._open_drive = open_drive
        self.clock = clock
        self.state = TrayState(packaged=bool(self.upd.is_packaged()))
        self.quit = threading.Event()
        self._lock = threading.Lock()
        self._checked = False
        self._told_version: str | None = None

    # ---- durum

    def _push(self) -> None:
        if self.tray is not None:
            with self._lock:
                self.tray.update(self.state)

    def _notify(self, text: str) -> None:
        if self.tray is not None:
            with contextlib.suppress(Exception):
                self.tray.notify(text)

    def startup(self) -> None:
        home = self.paths.home
        # "Sonra" yalnız o oturum içindir: yeni açılışta yeniden sorulur
        (home / "guncelleme.json").unlink(missing_ok=True)
        seen = home / "son-surum.txt"
        try:
            old = seen.read_text(encoding="utf-8").strip()
        except OSError:
            old = None
        if old and old != __version__:
            self._notify(f"TgDisk {__version__} sürümüne güncellendi. Neler değişti? "
                         "Simgeye tıklayıp Güncellemeler'i açın.")
        if old != __version__:
            try:
                seen.write_text(__version__, encoding="utf-8")
            except OSError:
                pass
        self._refresh_unread()
        self._push()

    def _refresh_unread(self) -> None:
        from . import surumler
        try:
            self.state.unread = len(surumler.unread(self.paths.home, surumler.load_changelog()))
        except Exception:  # noqa: BLE001 - sürüm notu okunamazsa sayı gösterilmez
            self.state.unread = 0

    def set_error(self, text: str | None) -> None:
        changed = text != self.state.error
        self.state.error = text
        if text:
            self.state.running = False
            if changed:
                self._notify(f"TgDisk: {text}. Simgeye tıklayın.")
        self._push()

    def on_status(self, st: dict) -> None:
        """Sürücü izleyicisinden (her ~2 sn) gelir."""
        self.state.error = None
        self.state.running = True
        self.state.drive = st.get("drive") or self.state.drive
        self.state.pending = int(st.get("pending") or 0)
        self.state.limit = st.get("limit") or {}
        wait = st.get("wait_until")
        self.state.sync = ("Telegram bekletmesi" if wait and wait > self.clock() else
                           (f"eşitleme sorunu: {st['sync_error']}" if st.get("sync_error")
                            else None))
        if st.get("toplu_sor"):
            self._safe_launch("toplu")
            lim = self.state.limit
            self._notify(f"Toplu yükleme: {_num(lim.get('bekleyen_gb'))} GB bekliyor; güvenli "
                         "hızda yükleniyor. Ayrıntı için simgeye tıklayın.")
        self._push()

    def stopped(self) -> None:
        self.state.running = False
        self._push()

    # ---- güncelleme

    def check_updates(self) -> None:
        """Engelleyici (ağ); iş parçacığında çağrılır."""
        first, self._checked = not self._checked, True
        try:
            rel = self.upd.check(__version__)
        except Exception as e:  # noqa: BLE001 - ağ yoksa sessizce sonraki denemeye
            log.info("güncelleme denetlenemedi: %r", e)
            rel = None
        self._refresh_unread()
        if rel is None:
            self._push()
            return
        self.state.update = rel
        self._push()
        if first and self.state.packaged and not self._later(rel.version):
            self._safe_launch("yeni-surum")
        elif self._told_version != rel.version:
            self._notify(f"TgDisk {rel.version} yayında. Yüklemek için simgeye tıklayın.")
        self._told_version = rel.version

    def _later(self, version: str) -> bool:
        import json
        try:
            data = json.loads((self.paths.home / "guncelleme.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and data.get("sonra") == version

    async def update_loop(self) -> None:
        import asyncio
        while not self.quit.is_set():
            await asyncio.to_thread(self.check_updates)
            for _ in range(int(UPDATE_EVERY)):
                if self.quit.is_set():
                    return
                await asyncio.sleep(1)

    # ---- eylemler

    def _safe_launch(self, name: str) -> None:
        try:
            self._launch(name, self.paths)
        except Exception as e:  # noqa: BLE001
            log.warning("pencere açılamadı (%s): %r", name, e)

    def _open_wizard(self) -> None:
        from .gui.windows import launch_wizard
        launch_wizard(self.paths)

    def action(self, name: str) -> None:
        try:
            if name == "varsayilan":                     # çift tık
                name = "ac" if self.state.running else "ayarlar"
            if name == "ac":
                self._open_drive(self.state.drive)
            elif name == "guncelle":
                self._safe_launch("yeni-surum")
            elif name in ("toplu", "guncellemeler", "kapat"):
                self._safe_launch(name)
            elif name == "ayarlar":
                self._open_wizard()
            elif name == "cik":
                from .mount import stop_file
                stop_file(self.paths.home).write_text("", encoding="utf-8")
                self.quit.set()
        except Exception as e:  # noqa: BLE001 - menü tıklaması süreci düşürmesin
            log.warning("tepsi eylemi başarısız (%s): %r", name, e)


# ---------------------------------------------------------------- gerçek simge (pystray)


def _appindicator_present() -> bool:
    """Linux: masaüstü AppIndicator kitaplığı (Ubuntu/Mint'te var; saf GNOME'da eklenti ister)."""
    try:
        import gi
    except ImportError:
        return False
    for name in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(name, "0.1")
            return True
        except (ValueError, AttributeError):
            continue
    return False


def available() -> bool:
    if sys.platform.startswith("linux"):
        return _appindicator_present()
    return True


def select_backend() -> None:
    """Linux'ta pystray'in menülü arka ucu (AppIndicator); kullanıcı başka seçtiyse dokunma."""
    if sys.platform.startswith("linux"):
        os.environ.setdefault("PYSTRAY_BACKEND", "appindicator")


COLORS = {"normal": None, "guncelleme": (46, 160, 67), "uyari": (230, 160, 20),
          "hata": (210, 50, 50)}


def make_image(kind: str, size: int = 64):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, size - 3, size - 3), radius=size // 5, fill=(35, 110, 200))
    w = size // 8                                       # "T" harfi
    d.rectangle((size * 0.22, size * 0.2, size * 0.78, size * 0.2 + w), fill="white")
    d.rectangle((size / 2 - w / 2, size * 0.2, size / 2 + w / 2, size * 0.8), fill="white")
    color = COLORS.get(kind)
    if color:
        r = size * 0.42
        d.ellipse((size - r - 1, size - r - 1, size - 1, size - 1), fill=color,
                  outline="white", width=max(2, size // 24))
    return img


class Tray:
    """pystray sarmalayıcısı. on_action(ad) simge iş parçacığından çağrılır."""

    def __init__(self, paths: Paths, on_action):
        select_backend()
        import pystray
        self._pystray = pystray
        self._on_action = on_action
        self._state = TrayState()
        self._images: dict[str, object] = {}
        self.icon = pystray.Icon("TgDisk", self._image("normal"), "TgDisk",
                                 menu=pystray.Menu(self._menu))
        self._thread: threading.Thread | None = None

    def _image(self, kind: str):
        if kind not in self._images:
            self._images[kind] = make_image(kind)
        return self._images[kind]

    def _menu(self):
        p = self._pystray
        yield p.MenuItem("Aç", self._cb("varsayilan"), default=True, visible=False)
        for i, (text, act, enabled) in enumerate(menu_items(self._state)):
            if act is None:
                yield p.MenuItem(text, None, enabled=False)
            else:
                yield p.MenuItem(text, self._cb(act), enabled=enabled)
            if i == 0 and self._state.update is not None:
                yield p.Menu.SEPARATOR

    def _cb(self, act: str):
        def run(icon, item):
            threading.Thread(target=self._on_action, args=(act,), daemon=True).start()
        return run

    def start(self) -> None:
        self._thread = threading.Thread(target=self.icon.run, name="tepsi", daemon=True)
        self._thread.start()

    def update(self, state: TrayState) -> None:
        self._state = TrayState(**vars(state))
        try:
            self.icon.icon = self._image(icon_kind(state))
            self.icon.title = tooltip(state)
            self.icon.update_menu()
        except Exception as e:  # noqa: BLE001
            log.debug("simge güncellenemedi: %r", e)

    def notify(self, text: str) -> None:
        try:
            self.icon.notify(text, "TgDisk")
        except Exception as e:  # noqa: BLE001
            log.debug("balon gösterilemedi: %r", e)

    def stop(self) -> None:
        try:
            self.icon.visible = False
            self.icon.stop()                   # simge Windows'ta kalmasın
        except Exception as e:  # noqa: BLE001
            log.debug("simge kapatılamadı: %r", e)
        if self._thread is not None:
            self._thread.join(timeout=5)
