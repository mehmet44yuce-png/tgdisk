"""Sihirbazın Linux'a dokunan işleri: bağlama klasörü, diskler, pano, dosya yöneticisi."""

from __future__ import annotations

import os
import shutil
import subprocess

from .platform import Platform

_SKIP_PREFIX = ("/proc", "/sys", "/dev", "/run", "/boot", "/snap", "/var/snap")
_REAL_FS = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "vfat", "exfat", "ntfs",
            "ntfs3", "fuseblk", "zfs", "jfs", "reiserfs"}


def _read_mounts() -> str:
    with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
        return f.read()


def _free_gb(path: str) -> float:
    return round(shutil.disk_usage(path).free / 1024 ** 3, 1)


def _writable(path: str) -> bool:
    return os.access(path, os.W_OK)


def _unescape(p: str) -> str:
    return p.replace("\\040", " ").replace("\\011", "\t").replace("\\134", "\\")


def _spawn(argv: list[str]) -> None:
    subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _feed(argv: list[str], text: str) -> bool:
    try:
        r = subprocess.run(argv, input=text.encode("utf-8"), timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class LinuxPlatform(Platform):
    kind = "linux"

    def winfsp_installed(self) -> bool:          # sihirbaz adı ortak: "sürücü bileşeni var mı"
        from ..mount_linux import fuse_installed
        return fuse_installed()

    def install_winfsp(self) -> bool:
        return False                             # fuse3 .deb bağımlılığı; burada kurulmaz

    def drive_ready(self, drive: str) -> bool:
        return os.path.ismount(drive)

    def open_drive(self, drive: str) -> None:
        _spawn(["xdg-open", drive])

    def free_letters(self, current: str) -> list[str]:
        return []                                # Linux'ta harf yok; klasör seçilir

    def disks(self) -> list[dict]:
        out, seen = [], set()
        for line in _read_mounts().splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            path, fs = _unescape(parts[1]), parts[2]
            if fs not in _REAL_FS or path.startswith(_SKIP_PREFIX) or path in seen:
                continue
            if path != "/" and not path.startswith(("/media/", "/mnt/", "/home")):
                continue
            seen.add(path)
            # kullanıcının yazamadığı disk (kök, ayrı /home bölümü) seçilirse geçici klasör
            # açılamaz ve sürücü hiç bağlanmaz; ev klasörü zaten "önerilen" seçenek
            if not _writable(path):
                continue
            try:
                out.append({"drive": path, "free_gb": _free_gb(path)})
            except OSError:
                continue
        return out

    def disk_present(self, drive: str) -> bool:
        return drive == "/" or os.path.ismount(drive)

    def copy_text(self, text: str) -> bool:
        for argv in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]):
            exe = shutil.which(argv[0])
            if exe:
                return _feed([exe, *argv[1:]], text)
        return False
