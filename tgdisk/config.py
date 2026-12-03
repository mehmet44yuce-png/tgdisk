"""Uygulama klasörü ve ayarlar.

Veri klasörü:
  - TGDISK_HOME ortam değişkeni verilmişse orası
  - Windows: %LOCALAPPDATA%\\TgDisk
  - Linux:   $XDG_DATA_HOME/tgdisk ya da ~/.local/share/tgdisk
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

BLOCK_SIZE = 1024 * 1024          # 1 MiB düz metin blok; şifreleme ve rastgele okuma birimi
DEFAULT_BLOCKS_PER_PART = 1024    # 1 GiB parça (Telegram ücretsiz sınırı 2 GB)


def default_home() -> Path:
    env = os.environ.get("TGDISK_HOME")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "TgDisk"
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / "tgdisk"


def default_mount_target() -> str:
    """Windows'ta sürücü harfi, Linux'ta ev klasöründe TgDisk klasörü."""
    if sys.platform == "win32":
        return "T:"
    return str(Path.home() / "TgDisk")


def mount_target(cfg: "Config") -> str:
    """Ayardaki bağlama yeri; Linux'ta Windows'tan kalma sürücü harfi varsayılana düşer."""
    t = (cfg.mount_drive or "").strip()
    if sys.platform == "win32":
        return t or "T:"
    if not t or (len(t) == 2 and t[1] == ":" and t[0].isalpha()):
        return default_mount_target()
    if t.startswith("~"):
        return str(Path.home() / t[1:].lstrip("/\\"))
    return t


@dataclass
class Config:
    backend: str = "telegram"              # "telegram" | "local"
    api_id: int | None = None
    api_hash: str | None = None
    channel_id: int | None = None
    channel_access_hash: int | None = None
    local_store: str | None = None         # backend == "local" ise parçaların klasörü
    blocks_per_part: int = DEFAULT_BLOCKS_PER_PART
    flood_sleep_threshold: int = 24 * 3600  # bu süreye kadar flood-wait'i otomatik bekle
    channel_title: str = "Arşiv"           # ilk girişte açılacak özel kanalın adı
    # `tgdisk mount` (rclone + WinFsp) ayarları
    mount_drive: str = "T:"
    mount_cache_dir: str | None = None     # boşsa <veri klasörü>\cache
    mount_cache_size: str = "20G"          # rclone --vfs-cache-max-size
    mount_quota_gb: int = 1024             # Gezgin'de görünen toplam boyut
    rclone_path: str | None = None         # boşsa PATH ve winget klasörü aranır
    # Toplu yükleme uyarısı ve güvenli hız (son 24 saat; Telegram hesabını korumak için)
    gunluk_sinir_gb: int = 20
    gunluk_sinir_dosya: int = 2000
    extra: dict = field(default_factory=dict)

    @property
    def part_size(self) -> int:
        return self.blocks_per_part * BLOCK_SIZE


class Paths:
    def __init__(self, home: Path | None = None):
        self.home = Path(home) if home else default_home()

    @property
    def config(self) -> Path:
        return self.home / "config.json"

    @property
    def vault(self) -> Path:
        return self.home / "vault.json"

    @property
    def index(self) -> Path:
        return self.home / "index.db"

    @property
    def session(self) -> Path:
        return self.home / "session.enc"

    @property
    def tmp(self) -> Path:
        return self.home / "tmp"

    def ensure(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)


def load_config(paths: Paths) -> Config:
    if not paths.config.exists():
        raise FileNotFoundError(
            f"Ayar dosyası yok: {paths.config}. Önce 'tgdisk init' çalıştırın."
        )
    data = json.loads(paths.config.read_text(encoding="utf-8"))
    known = {k: data.pop(k) for k in list(data) if k in Config.__dataclass_fields__}
    cfg = Config(**known)
    cfg.extra.update(data)
    return cfg


def save_config(paths: Paths, cfg: Config) -> None:
    paths.ensure()
    data = asdict(cfg)
    extra = data.pop("extra", {})
    data.update(extra)
    tmp = paths.config.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, paths.config)
