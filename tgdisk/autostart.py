"""Windows açılışında T: sürücüsünü gizli başlatma (HKCU Run + wscript ile gizli VBS).

Açılış kaydı tektir. Kurulum programı ve sihirbaz kaydı yalnızca boşsa ya da zaten bu
programı başlatıyorsa yazar; başka bir TgDisk kurulumunu (ör. geliştirme kurulumu)
gösteriyorsa dokunmaz. `tgdisk autostart on` açık komut olduğu için zorla yazar.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from .app import AppError
from .config import Paths, default_home

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TgDisk"
VBS_NAME = "tgdisk-mount.vbs"
START_VBS_NAME = "tgdisk-start.vbs"


def _lx():
    """Linux'ta .desktop uygulaması (autostart_linux), Windows'ta None."""
    if sys.platform.startswith("linux"):
        from . import autostart_linux
        return autostart_linux
    return None


def _require_windows() -> None:
    if sys.platform != "win32":
        raise AppError("Otomatik başlatma yalnızca Windows ve Linux'ta")


def is_running(paths: Paths) -> bool:
    from .app import AlreadyRunning, InstanceLock
    lock = InstanceLock(paths.home / "tgdisk.lock")
    try:
        lock.acquire()
    except AlreadyRunning:
        return True
    lock.release()
    return False


def our_command() -> str:
    from .mount import launch_command
    return launch_command(sys.executable, bool(getattr(sys, "frozen", False)))


def write_vbs(path: Path, text: str) -> None:
    """UTF-16 LE + BOM: wscript bunu okur; Türkçe dışı harfli kullanıcı adları da bozulmaz."""
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    tmp.replace(path)


def _read_vbs(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if raw[:2] == b"\xff\xfe":
        return raw[2:].decode("utf-16-le", errors="replace")
    return raw.decode("cp1254", errors="replace")      # eski sürümlerin yazdığı biçim


def _run_value(vbs: Path) -> str:
    return f'wscript.exe //B //Nologo "{vbs}"'


def current_target() -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            value, _type = winreg.QueryValueEx(k, RUN_NAME)
            return str(value)
    except FileNotFoundError:
        return None


def _write_run(command: str) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, command)


_RUN_RE = re.compile(r'sh\.Run\("((?:[^"]|"")*)"', re.IGNORECASE)


def _vbs_command(text: str) -> str | None:
    """VBS'teki sh.Run("...") komutu (çift tırnaklar çözülmüş). Açıklama satırları ve
    biçim sürümden sürüme değişebilir; sahiplik yalnız başlatılan komuta bakar."""
    m = _RUN_RE.search(text)
    return m.group(1).replace('""', '"') if m else None


def is_ours(paths: Paths) -> bool:
    if _lx():
        return _lx().is_ours(paths)
    target = current_target()
    if target is None:
        return True
    vbs = paths.home / VBS_NAME
    if str(vbs).lower() not in target.lower():
        return False
    text = _read_vbs(vbs)
    if text is None:
        return False
    cmd = _vbs_command(text)
    return cmd is not None and cmd.strip().lower() == our_command().strip().lower()


def autostart_state(paths: Paths) -> str:
    """"off": kayıt yok; "on": kayıt bu programın; "foreign": başka bir kurulumun."""
    if _lx():
        return _lx().autostart_state(paths)
    if current_target() is None:
        return "off"
    return "on" if is_ours(paths) else "foreign"


def refresh_autostart(paths: Paths) -> bool:
    """Kurulum programı güncellemeden sonra: kayıt varsa ve bu programınsa VBS'i ve kaydı
    yeniden yazar (yeni biçim). Kapalıysa açmaz, başkasınınsa dokunmaz."""
    if _lx():
        return _lx().refresh_autostart(paths)
    _require_windows()
    if autostart_state(paths) != "on":
        return False
    enable_autostart(paths, start_now=False)
    return True


def _launch_vbs(vbs: Path) -> None:
    """VBS'i pencere açmadan başlatır; başlatan terminal kapansa da yaşasın diye mümkünse
    iş nesnesinden ayrılır. (DETACHED_PROCESS kullanılmaz: alt süreçler pencere açardı.)"""
    base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    cmd = ["wscript.exe", "//B", "//Nologo", str(vbs)]
    try:
        subprocess.Popen(cmd, creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB)
    except OSError:
        subprocess.Popen(cmd, creationflags=base)


def enable_autostart(paths: Paths, start_now: bool, force: bool = False) -> str:
    """Açılış kaydını yazar ("on"); kayıt başka bir programı gösteriyorsa ve force yoksa
    dokunmaz ("skipped-foreign"). start_now ise sürücüyü hemen de başlatır."""
    if _lx():
        return _lx().enable_autostart(paths, start_now, force, is_running=is_running)
    _require_windows()
    if not force and not is_ours(paths):
        return "skipped-foreign"
    from .mount import autostart_vbs
    paths.home.mkdir(parents=True, exist_ok=True)
    vbs = paths.home / VBS_NAME
    write_vbs(vbs, autostart_vbs(our_command()))
    _write_run(_run_value(vbs))
    if start_now and not is_running(paths):
        _launch_vbs(vbs)
    return "on"


def _delete_run() -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        try:
            winreg.DeleteValue(k, RUN_NAME)
        except FileNotFoundError:
            pass


def disable_autostart(paths: Paths, only_ours: bool = False) -> bool:
    """Açılış kaydını siler. only_ours: kayıt başka bir kurulumu gösteriyorsa dokunmaz
    (kaldırıcı geliştirme kurulumunun kaydını silmesin). Silindiyse True."""
    if _lx():
        return _lx().disable_autostart(paths, only_ours)
    _require_windows()
    if only_ours and not is_ours(paths):
        return False
    _delete_run()
    (paths.home / VBS_NAME).unlink(missing_ok=True)
    return True


def has_remembered_key(paths: Paths) -> bool:
    from .remember import has_remembered
    return has_remembered(paths)


def start_background(paths: Paths) -> bool:
    """Sürücüyü pencere açmadan şimdi başlatır (açılış kaydına dokunmaz). Zaten açıksa,
    parola hatırlanmamışsa ya da veri klasörü varsayılan değilse (deneme kurulumu asıl
    T:'yle çakışmasın) başlatmaz ve False döner."""
    if _lx():
        return _lx().start_background(paths, is_running, has_remembered_key)
    _require_windows()
    if (is_running(paths) or not has_remembered_key(paths)
            or paths.home.resolve() != default_home().resolve()):
        return False
    from .mount import autostart_vbs
    vbs = paths.home / START_VBS_NAME
    write_vbs(vbs, autostart_vbs(our_command()))
    _launch_vbs(vbs)
    return True
