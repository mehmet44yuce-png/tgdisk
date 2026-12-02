"""Programın kendisinin indirebildiği üçüncü taraf dosyalar: sabit sürüm + SHA-256 özeti.

Kurulum programı WinFsp'i indiremediyse sihirbazın "WinFsp'i kur" düğmesi aynı dosyayı
buradan indirir. packaging/versions.py de bu değerleri kullanır (tek kaynak).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import urllib.request
from pathlib import Path

WINFSP_VERSION = "2.2.26323"
WINFSP_MSI_URL = ("https://github.com/winfsp/winfsp/releases/download/v2.2/"
                  f"winfsp-{WINFSP_VERSION}.msi")
WINFSP_MSI_SHA256 = "36ce01f9eedbbe6842b7fb4bedc79d7d4f71983e8aceb6877b46a07b331c7e19"


class DownloadError(OSError):
    """İndirme başarısız ya da özet tutmadı."""


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_verified(url: str, sha256: str, dest: Path, timeout: int = 120) -> Path:
    """url'yi dest'e indirir; özet tutmazsa hiçbir dosya bırakmaz ve DownloadError verir.
    dest zaten varsa ve özeti tutuyorsa yeniden indirmez."""
    dest = Path(dest)
    if dest.is_file() and sha256_of(dest) == sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r, open(part, "wb") as f:
                shutil.copyfileobj(r, f)
        except OSError as e:
            raise DownloadError(f"İndirilemedi: {e}") from e
        if sha256_of(part) != sha256:
            raise DownloadError("İndirilen dosyanın özeti tutmadı")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return dest
