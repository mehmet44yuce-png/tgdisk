"""Linux'ta bağlama: rclone FUSE ile bir klasöre (varsayılan ~/TgDisk) bağlanır.

- Klasör yoksa açılır; içinde dosya varsa bağlanmaz (rclone boş olmayan klasörü gizlerdi,
  kullanıcı dosyalarını kaybettiğini sanardı).
- Önceki oturum çökmüş ve bağlantı askıda kalmışsa (erişim OSError) önce sökülür.
- rclone bu süreç ölünce ölür (PR_SET_PDEATHSIG); kapanışta bağlantı sökülür.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess

from .mount import MountError


def _fusermount() -> str | None:
    return shutil.which("fusermount3") or shutil.which("fusermount")


def fuse_installed() -> bool:
    return _fusermount() is not None


def _run(argv: list[str]) -> int:
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False).returncode


def _listdir(path: str) -> list[str]:
    return os.listdir(path)


def _stat(path: str):
    return os.stat(path)


def _dead(target: str) -> bool:
    """Ölü FUSE ucu: stat ENOTCONN/EIO verir (os.path.ismount bunu False sayar)."""
    import errno
    try:
        _stat(target)
    except OSError as e:
        return e.errno in (errno.ENOTCONN, errno.EIO)
    return False


def unmount(target: str, lazy: bool = False) -> None:
    fm = _fusermount()
    if fm:
        _run([fm, "-uz" if lazy else "-u", target])


def prepare_target(target: str) -> None:
    if _dead(target):
        unmount(target, lazy=True)              # çökmüş eski oturumdan kalan bağlantı
        if _dead(target):
            raise MountError(f"{target} eski bağlantısı sökülemedi; bilgisayarı yeniden başlatın")
    if os.path.ismount(target):
        try:
            _listdir(target)
        except OSError:
            unmount(target, lazy=True)          # askıda kalmış eski bağlantı
        else:
            raise MountError(f"{target} zaten kullanımda (TgDisk açık olabilir)")
        if os.path.ismount(target):
            raise MountError(f"{target} eski bağlantısı sökülemedi; bilgisayarı yeniden başlatın")
    try:
        os.makedirs(target, exist_ok=True)
    except OSError as e:
        raise MountError(f"{target} klasörü açılamadı ({e.strerror}); Ayarlar'dan ev "
                         "klasörünüzde bir klasör seçin") from e
    if _listdir(target):
        raise MountError(f"{target} klasörü boş değil; içindekileri başka yere taşıyın ya da "
                         "Ayarlar'dan başka klasör seçin")


def ready(target: str) -> bool:
    return os.path.ismount(target)


def stale_or_ready(target: str) -> bool:
    return ready(target) or _dead(target)


def _load_prctl():
    import ctypes
    return ctypes.CDLL("libc.so.6", use_errno=True).prctl


def die_with_parent_fn():
    """preexec_fn döndürür: bu süreç (TgDisk) ölürse rclone'a SIGTERM gelsin. Kitaplık
    çatallanmadan ÖNCE yüklenir; çocukta import/dlopen yapılmaz (çok iş parçacıklı süreçte
    yükleyici kilidi kilitlenebilirdi)."""
    try:
        prctl = _load_prctl()
    except OSError:
        return None
    PR_SET_PDEATHSIG = 1
    sig = int(signal.SIGTERM)

    def fn() -> None:
        prctl(PR_SET_PDEATHSIG, sig)
    return fn
