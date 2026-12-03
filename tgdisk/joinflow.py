"""Başka bilgisayardaki TgDisk'e katılma adımları.

Komut satırı (`tgdisk join`) ve kurulum sihirbazı aynı fonksiyonları kullanır; soru sorma
ve ekrana yazma çağıranındır. Hiçbir fonksiyon parola, kod ya da API bilgisi yazdırmaz.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .app import AppError, read_vault, save_session
from .autostart import enable_autostart
from .config import Config, Paths, default_home, save_config
from .remember import save_remembered


@dataclass(frozen=True)
class Channel:
    id: int
    access_hash: int
    title: str


@dataclass(frozen=True)
class FinishResult:
    remembered: bool
    autostart: str          # "on" | "skipped-home" | "skipped-foreign" | "off"
    started: bool


def check_fresh(paths: Paths) -> None:
    if paths.vault.exists() or paths.index.exists():
        raise AppError(f"Bu bilgisayarda TgDisk zaten kurulu: {paths.home}. Katılma yalnızca "
                       "yeni kurulumda yapılır.")


async def join_from_backend(paths: Paths, cfg: Config, backend, unlock: Callable[[dict], bytes],
                            session: str | None = None) -> bytes:
    """Var olan kanala katılır: sabitlenmiş kasayı indirir, unlock(kasa) ile ana anahtarı açar,
    dizini anlık görüntüden kurar; en son kasa, ayarlar ve (verildiyse) Telegram oturumunu
    yazar. Hata olursa hiçbir şey bırakmaz. Ana anahtarı döner."""
    from .index import Index
    from .sync.engine import VAULT_EXT, Sync, SyncError
    doc = await backend.pinned()
    if doc is None or not doc.name.endswith(VAULT_EXT):
        raise AppError("Bu kanalda TgDisk kasası yok. Önce asıl bilgisayarda TgDisk'in yeni "
                       "sürümünü bir kez açın (tgdisk info yeterli).")
    data = await backend.download(doc.msg_id)
    master = unlock(json.loads(data))          # yanlış parola: WrongPassword, hiçbir şey yazılmadı
    paths.ensure()
    index = Index(paths.index)
    try:
        index.set_meta("sync_device", uuid.uuid4().hex)
        try:
            await Sync(index, backend, master, paths.tmp).bootstrap()
        except SyncError as e:
            raise AppError(str(e)) from e
        index.set_meta("sync_vault_msg", str(doc.msg_id))
        index.set_meta("sync_vault_sha", hashlib.sha256(data).hexdigest())
    except BaseException:
        index.close()
        for suffix in ("", "-wal", "-shm"):
            Path(str(paths.index) + suffix).unlink(missing_ok=True)
        raise
    index.close()
    tmp = paths.vault.with_suffix(".tmp")
    tmp.write_bytes(data)                       # birebir aynı bayt: yeniden yayımlanmasın
    os.replace(tmp, paths.vault)
    save_config(paths, cfg)
    if session:
        save_session(paths, master, session)    # hemen: sonraki adımda pencere kapansa da kalır
    return master


async def list_channels(tg) -> list[Channel]:
    return [Channel(cid, ah, title) for cid, ah, title in await tg.owned_channels()]


def preferred_index(channels: list[Channel], channel_id: int | None) -> int | None:
    """Kurulum kodundaki kanal listede varsa onun sırası; yoksa tek kanal varsa 0."""
    for i, ch in enumerate(channels):
        if channel_id is not None and ch.id == channel_id:
            return i
    return 0 if len(channels) == 1 else None


def use_channel(cfg: Config, tg, ch: Channel) -> None:
    cfg.channel_id, cfg.channel_access_hash, cfg.channel_title = ch.id, ch.access_hash, ch.title
    tg.channel_id, tg.channel_access_hash = ch.id, ch.access_hash


def is_default_home(paths: Paths) -> bool:
    return paths.home.resolve() == default_home().resolve()


def finish_join(paths: Paths, master: bytes, *, remember: bool, autostart: bool,
                start_now: bool) -> FinishResult:
    """Parolayı hatırlar (Windows DPAPI) ve istenirse açılışta T:'yi başlatır. Açılış kaydı
    tektir: varsayılan dışı veri klasörü (deneme) asıl kurulumun kaydını ezmez. Hatırlanan
    anahtar olmadan arka planda açılış çalışamayacağı için o durumda açılış kaydı yazılmaz."""
    remembered = False
    if remember and (sys.platform == "win32" or sys.platform.startswith("linux")):
        try:
            save_remembered(paths, master, read_vault(paths))
            remembered = True
        except OSError:              # Linux: parola kasası yok/kilitli; açılışta parola sorulur
            remembered = False
    if not autostart or not remembered:
        return FinishResult(remembered, "off", False)
    if not is_default_home(paths):
        return FinishResult(remembered, "skipped-home", False)
    state = enable_autostart(paths, start_now)
    return FinishResult(remembered, state, start_now and state == "on")
