"""Uygulama bileşenlerini (ayarlar, kasa, oturum, dizin, arka uç, disk) bir araya getirir."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from . import crypto
from .backends.base import Backend
from .backends.local import LocalBackend
from .config import Config, Paths, load_config
from .core import Disk
from .index import Index
from .sync.engine import Sync

_AAD_SESSION = b"tgdisk/session"
SYNC_START_TIMEOUT = 60.0     # açılışta eşitlemeye ayrılan en uzun süre (sn)


class AppError(Exception):
    pass


class AlreadyRunning(AppError):
    pass


# -------------------------------------------------------------------- kasa ve oturum

def write_vault(paths: Paths, vault: dict) -> None:
    paths.ensure()
    tmp = paths.vault.with_suffix(".tmp")
    tmp.write_text(json.dumps(vault, indent=2), encoding="utf-8")
    os.replace(tmp, paths.vault)


def read_vault(paths: Paths) -> dict:
    if not paths.vault.exists():
        raise AppError(f"Kasa dosyası yok: {paths.vault}. Önce 'tgdisk init' çalıştırın.")
    return json.loads(paths.vault.read_text(encoding="utf-8"))


def save_session(paths: Paths, master: bytes, session_string: str) -> None:
    blob = crypto.seal(master, session_string.encode("utf-8"), _AAD_SESSION)
    tmp = paths.session.with_suffix(".tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, paths.session)


def load_session(paths: Paths, master: bytes) -> str:
    if not paths.session.exists():
        return ""
    return crypto.open_sealed(master, paths.session.read_bytes(), _AAD_SESSION).decode("utf-8")


def make_backend(paths: Paths, cfg: Config, master: bytes) -> Backend:
    if cfg.backend == "local":
        if not cfg.local_store:
            raise AppError("local arka uç için 'local_store' ayarı gerekli")
        return LocalBackend(cfg.local_store)
    if cfg.backend == "telegram":
        from .backends.telegram import TelegramBackend  # telethon'u yalnızca gerekince yükle
        if not cfg.api_id or not cfg.api_hash:
            raise AppError("API ID / API hash ayarlı değil")
        return TelegramBackend(
            cfg.api_id, cfg.api_hash, load_session(paths, master),
            channel_id=cfg.channel_id, channel_access_hash=cfg.channel_access_hash,
            flood_sleep_threshold=cfg.flood_sleep_threshold,
            on_session_change=lambda s: save_session(paths, master, s),
        )
    raise AppError(f"Bilinmeyen arka uç: {cfg.backend}")


# -------------------------------------------------------------------- tek örnek kilidi

class InstanceLock:
    """Aynı veri klasörünü iki TgDisk sürecinin aynı anda kullanmasını engeller."""

    def __init__(self, path: Path):
        self.path = path
        self._fh = None

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a+b")
        try:
            if sys.platform == "win32":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            self._fh.close()
            self._fh = None
            raise AlreadyRunning(
                "TgDisk zaten çalışıyor (sürücü açık olabilir). "
                "Bu komut için önce 'tgdisk stop' çalıştırın.") from e

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None


# -------------------------------------------------------------------- uygulama

class App:
    def __init__(self, paths: Paths, cfg: Config, master: bytes, index: Index,
                 backend: Backend, disk: Disk, lock: InstanceLock, sync: Sync):
        self.paths, self.cfg, self.master = paths, cfg, master
        self.index, self.backend, self.disk = index, backend, disk
        self.sync = sync
        self.sync_warning: str | None = None   # açılışta eşitleme yapılamadıysa nedeni
        self._lock = lock

    @classmethod
    async def open(cls, paths: Paths, password: str | None = None,
                   recovery_key: str | None = None, connect: bool = True,
                   master: bytes | None = None, say=print) -> "App":
        cfg = load_config(paths)
        vault = read_vault(paths)
        if master is not None:
            pass                       # hatırlanan anahtar (remember.py)
        elif recovery_key:
            master = crypto.unlock_vault_with_recovery(vault, recovery_key)
        elif password is not None:
            master = crypto.unlock_vault(vault, password)
        else:
            raise AppError("Parola ya da kurtarma anahtarı gerekli")
        lock = InstanceLock(paths.home / "tgdisk.lock")
        lock.acquire()
        index = None
        try:
            paths.ensure()
            index = Index(paths.index)
            backend = make_backend(paths, cfg, master)
            disk = Disk(index, backend, master, paths.tmp, cfg.blocks_per_part)
            sync = Sync(index, backend, master, paths.tmp, say=say, vault_path=paths.vault)
            app = cls(paths, cfg, master, index, backend, disk, lock, sync)
            if connect:
                await backend.connect()
                await disk.recover_interrupted()
                try:
                    # Telegram cezası (flood wait) saatler sürebilir: açılış onu beklemez,
                    # eksik kalan kısım sürücü açıkken arka plan döngüsünde tamamlanır
                    await asyncio.wait_for(sync.start(), SYNC_START_TIMEOUT)
                except asyncio.TimeoutError:
                    app.sync_warning = "eşitleme açılışta bitmedi, arka planda sürecek"
                    say("Uyarı: diğer bilgisayarlarla eşitleme açılışta bitmedi "
                        "(Telegram bekletiyor olabilir); arka planda sürecek.")
                except Exception as e:  # noqa: BLE001 - Telethon bağlantı hataları da dahil
                    # Eşitleme koparsa disk yerel dizinle çalışmaya devam eder
                    app.sync_warning = why = str(e) or type(e).__name__
                    say(f"Uyarı: diğer bilgisayarlarla eşitlenemedi ({why}); "
                        "daha sonra yeniden denenecek.")
            return app
        except BaseException:
            if index is not None:
                index.close()
            lock.release()
            raise

    async def close(self) -> None:
        try:
            if self.index.sync_enabled and self.index.unsent_count():
                try:
                    await self.sync.push()
                except Exception:  # noqa: BLE001 - gönderilemeyenler kutuda kalır, sonra gider
                    pass
            await self.backend.close()
        finally:
            self.index.close()
            self._lock.release()

    async def __aenter__(self) -> "App":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()
