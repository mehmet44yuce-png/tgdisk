"""Linux: oturum açılınca sürücüyü pencere açmadan başlatan ~/.config/autostart/tgdisk.desktop.

Windows'taki gibi kayıt tektir; başka bir TgDisk kurulumunu başlatan dosyaya (farklı Exec)
yalnızca zorla yazılır. Program kaldırılırsa satır hiçbir şey yapmaz (test -x).
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from .config import Paths, default_home

FILE_NAME = "tgdisk.desktop"


def desktop_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "autostart" / FILE_NAME


def our_argv() -> list[str]:
    from .mount import launch_argv
    return launch_argv(sys.executable, bool(getattr(sys, "frozen", False)))


def exec_line() -> str:
    argv = our_argv()
    inner = f"test -x {shlex.quote(argv[0])} && exec {shlex.join(argv)}"
    return f"sh -c {shlex.quote(inner)}"


def desktop_text() -> str:
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=TgDisk\n"
            "Comment=TgDisk klasörünü oturum açılınca bağlar\n"
            f"Exec={exec_line()}\n"
            "Terminal=false\n"
            "NoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n")


def _current_exec() -> str | None:
    try:
        text = desktop_path().read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith("Exec="):
            return line[len("Exec="):].strip()
    return ""


def is_ours(paths: Paths) -> bool:
    cur = _current_exec()
    return cur is None or cur == exec_line()


def autostart_state(paths: Paths) -> str:
    if _current_exec() is None:
        return "off"
    return "on" if is_ours(paths) else "foreign"


def _spawn(argv: list[str]) -> None:
    subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def enable_autostart(paths: Paths, start_now: bool, force: bool = False,
                     is_running=lambda p: False) -> str:
    if not force and not is_ours(paths):
        return "skipped-foreign"
    f = desktop_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(desktop_text(), encoding="utf-8")
    tmp.replace(f)
    if start_now and not is_running(paths):
        _spawn(our_argv())
    return "on"


def disable_autostart(paths: Paths, only_ours: bool = False) -> bool:
    if only_ours and not is_ours(paths):
        return False
    desktop_path().unlink(missing_ok=True)
    return True


def refresh_autostart(paths: Paths) -> bool:
    if autostart_state(paths) != "on":
        return False
    enable_autostart(paths, start_now=False)
    return True


def start_background(paths: Paths, is_running, has_key) -> bool:
    if (is_running(paths) or not has_key(paths)
            or paths.home.resolve() != default_home().resolve()):
        return False
    _spawn(our_argv())
    return True
