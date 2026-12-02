"""Eşitleme motoru: yerel değişiklikleri kanala gönderir, diğerlerininkini uygular.

Kanaldaki belge türleri uzantıdan anlaşılır (adlar rastgele):
  .bin parça · .dat günlük · .pak anlık görüntü · .cfg kasa
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Awaitable, Callable

from . import ops
from .. import crypto
from ..backends.base import Backend
from ..index import ROOT_ID, Index
from .apply import _rescue_folder, apply_op, pending_count, retry_pending
from .ops import (POS_MUL, RESCUE_UID, ROOT_UID, SEEN_KEEP, SNAPSHOT_EVERY, decode_journal,
                  decode_snapshot, encode_journal, encode_snapshot)

JOURNAL_EXT = ".dat"
SNAPSHOT_EXT = ".pak"
VAULT_EXT = ".cfg"


class SyncError(Exception):
    pass


class Sync:
    def __init__(self, index: Index, backend: Backend, master: bytes, tmp_dir: Path,
                 say: Callable[[str], None] = lambda m: None, vault_path: Path | None = None):
        self.index = index
        self.backend = backend
        self.master = master
        self.tmp_dir = Path(tmp_dir)
        self.say = say
        self.vault_path = vault_path
        self.last_ok: float | None = None
        self.last_error: str | None = None

    # ------------------------------------------------------------ açılış ve geçiş

    async def enable(self) -> bool:
        """Eşitlemeyi bu dizinde açar (yalnızca yerel): cihaz kimliği, ortak kök kimliği.
        Parçalar yeniden yüklenmez. Zaten açıksa False."""
        if self.index.sync_enabled:
            return False
        with self.index.transaction():
            self.index.db.execute("UPDATE nodes SET uid=? WHERE id=?", (ROOT_UID, ROOT_ID))
            self.index.db.execute("UPDATE nodes SET rev=0")
            self.index.set_meta("sync_device", uuid.uuid4().hex)
        return True

    async def start(self) -> bool:
        """Açılış sırası: geçiş, kanaldan alma, kasayı güncelleme, sonra yayımlama (bu sıra
        önemli: eski kasası olan bilgisayar diğerinin yeni parolasını ezmesin), ilk anlık
        görüntü. Eşitlemeye bu açılışta geçildiyse True."""
        migrated = await self.enable()
        await self.pull()
        await self.refresh_vault()
        await self.publish_vault()
        if self.index.get_meta("sync_last_snapshot") is None:
            await self.snapshot()
        return migrated

    # ------------------------------------------------------------ kasa

    async def publish_vault(self) -> bool:
        """Yerel vault.json kanaldakinden farklıysa (ilk geçiş, parola değişimi) yükleyip sabitler."""
        if self.vault_path is None or not self.vault_path.exists():
            return False
        data = self.vault_path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if sha == self.index.get_meta("sync_vault_sha"):
            return False
        msg_id = await self._upload(data, VAULT_EXT)
        await self.backend.pin(msg_id)
        self.index.set_meta("sync_vault_sha", sha)
        self.index.set_meta("sync_vault_msg", str(msg_id))
        return True

    async def refresh_vault(self) -> bool:
        """Başka bilgisayar parolayı değiştirip yeni kasayı sabitlediyse yerel kopyayı günceller.
        Yalnızca aynı kasaysa (kurtarma anahtarıyla sarılmış ana anahtar aynı) kabul edilir."""
        if self.vault_path is None or not self.vault_path.exists():
            return False
        doc = await self.backend.pinned()
        if doc is None or not doc.name.endswith(VAULT_EXT) \
                or str(doc.msg_id) == self.index.get_meta("sync_vault_msg"):
            return False
        data = await self.backend.download(doc.msg_id)
        try:
            remote = json.loads(data)
            local = json.loads(self.vault_path.read_bytes())
            same = remote.get("master_by_recovery") == local.get("master_by_recovery")
        except (ValueError, AttributeError):
            same = False
        self.index.set_meta("sync_vault_msg", str(doc.msg_id))
        if not same:
            self.say("Uyarı: kanalda sabitlenmiş kasa bu kurulumun kasası değil; dokunulmadı.")
            return False
        tmp = self.vault_path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, self.vault_path)
        self.index.set_meta("sync_vault_sha", hashlib.sha256(data).hexdigest())
        self.say("Kasa diğer bilgisayardan güncellendi (parola değişmiş olabilir).")
        return True

    # ------------------------------------------------------------ gönderme

    async def push(self) -> int:
        """Gönderilmemiş yerel op'ları tek günlük belgesi olarak kanala yükler."""
        items = self.index.outbox()
        if not items:
            return 0
        blob = encode_journal(self.master, self.index.device_id, [op for _, op in items])
        msg_id = await self._upload(blob, JOURNAL_EXT)
        self.index.mark_sent([(seq, msg_id * POS_MUL + i) for i, (seq, _) in enumerate(items)])
        self._count(len(items))
        return len(items)

    async def _upload(self, blob: bytes, ext: str) -> int:
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.tmp_dir / f"{secrets.token_hex(8)}.sync"
        tmp.write_bytes(blob)
        try:
            return await self.backend.upload(tmp, secrets.token_hex(8) + ext)
        finally:
            tmp.unlink(missing_ok=True)

    # ------------------------------------------------------------ alma

    async def pull(self) -> int:
        """Kanaldaki yeni günlükleri sırayla uygular; uygulanan uzak op sayısını döner.
        Ağ hatası (BackendError) yükselir; kaldığı yerden sonraki turda devam edilir."""
        last = int(self.index.get_meta("sync_last_msg", "0"))
        applied = 0
        for doc in await self.backend.list_after(last):
            payload = None
            if doc.name.endswith(JOURNAL_EXT):
                blob = await self.backend.download(doc.msg_id)
                try:
                    payload = decode_journal(self.master, blob)
                except crypto.CryptoError:
                    self.say(f"Eşitleme: çözülemeyen kayıt atlandı (mesaj {doc.msg_id})")
            with self.index.transaction():
                if payload is not None:
                    applied += self._apply_journal(payload, doc.msg_id)
                self.index.set_meta("sync_last_msg", str(doc.msg_id))
        applied += retry_pending(self.index, time.time())
        self._count(applied)
        return applied

    def _apply_journal(self, payload: dict, msg_id: int) -> int:
        mine = self.index.device_id
        n = 0
        items = payload.get("ops") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            self.say(f"Eşitleme: tanınmayan kayıt atlandı (mesaj {msg_id})")
            return 0
        for i, op in enumerate(items):
            pos = msg_id * POS_MUL + i
            try:                                 # tek bozuk kayıt eşitlemeyi durdurmasın
                with self.index.transaction():
                    n += self._apply_entry(op, pos, mine)
            except Exception as e:  # noqa: BLE001
                kind = op.get("op") if isinstance(op, dict) else type(op).__name__
                self.say(f"Eşitleme: uygulanamayan kayıt atlandı ({kind}: {e})")
        return n

    def _apply_entry(self, op: dict, pos: int, mine: str) -> int:
        db = self.index.db
        op_id = op["id"]
        if not isinstance(op_id, str):
            raise ValueError("kayıt kimliği yok")
        seen = db.execute("SELECT pos FROM sync_seen WHERE op_id=?", (op_id,)).fetchone()
        if seen is not None:
            if op.get("dev") == mine and pos < seen["pos"]:
                self._first_position(op, seen["pos"], pos)
            return 0
        if op.get("dev") == mine:
            r = db.execute("SELECT seq FROM sync_outbox WHERE op_id=?", (op_id,)).fetchone()
            if r is not None:                    # gönderildi ama işaretlenemedi (çökme)
                self.index.mark_sent([(r["seq"], pos)])
            return 0
        try:
            apply_op(self.index, op, pos)
        except Exception as e:  # noqa: BLE001 - uygulanamasa da görüldü sayılır
            self.say(f"Eşitleme: uygulanamayan kayıt atlandı ({op.get('op')}: {e})")
        db.execute("INSERT OR IGNORE INTO sync_seen(op_id, pos, ts) VALUES (?,?,?)",
                   (op_id, pos, op.get("ts", time.time())))
        return 1

    def _first_position(self, op: dict, later: int, first: int) -> None:
        """Kendi op'umuz kanala iki kez gitmiş: geçerli konum ilk görünüşüdür (diğer
        bilgisayarlar ikinci kopyayı atlar)."""
        db = self.index.db
        db.execute("UPDATE sync_seen SET pos=? WHERE op_id=?", (first, op["id"]))
        if op.get("uid"):
            db.execute("UPDATE nodes SET rev=? WHERE uid=? AND rev=?", (first, op["uid"], later))

    # ------------------------------------------------------------ anlık görüntü

    async def snapshot(self) -> int | None:
        """Dizinin tamamını şifreli tek belge olarak yükler. Bekleyen yerel ya da uzak
        değişiklik varsa almaz (None). Yeni bilgisayar buradan başlar."""
        if pending_count(self.index):
            return None                          # bekleyen uzak kayıt: kanala sormadan vazgeç
        await self.pull()
        await self.push()
        if self.index.unsent_count() or pending_count(self.index):
            return None
        payload = {"dev": self.index.device_id,
                   "upto": int(self.index.get_meta("sync_last_msg", "0")),
                   "nodes": self._snapshot_nodes(),
                   "seen": [[r["op_id"], r["pos"], r["ts"]] for r in self.index.db.execute(
                       "SELECT op_id, pos, ts FROM sync_seen WHERE ts > ?",
                       (time.time() - SEEN_KEEP,))]}
        msg_id = await self._upload(encode_snapshot(self.master, payload), SNAPSHOT_EXT)
        self.index.set_meta("sync_ops_since_snap", "0")
        self.index.set_meta("sync_last_snapshot", str(msg_id))
        return msg_id

    async def snapshot_if_due(self) -> int | None:
        if int(self.index.get_meta("sync_ops_since_snap", "0")) >= SNAPSHOT_EVERY:
            return await self.snapshot()
        return None

    def _snapshot_nodes(self) -> list[dict]:
        idx = self.index
        rows = idx.db.execute(
            "SELECT n.*, p.uid AS parent_uid FROM nodes n JOIN nodes p ON p.id = n.parent_id "
            "WHERE n.state='ready'").fetchall()
        out = []
        for r in rows:
            out.append({
                "uid": r["uid"], "parent": r["parent_uid"], "name": r["name"],
                "is_dir": bool(r["is_dir"]), "size": r["size"], "mtime": r["mtime"],
                "ctime": r["ctime"], "sha256": r["sha256"],
                "fk": base64.b64encode(r["file_key"]).decode("ascii") if r["file_key"] else None,
                "bpp": r["blocks_per_part"], "del": r["deleted_at"], "rev": r["rev"],
                "depth": len(idx._ancestors(r["id"])),
                "parts": [[p.idx, p.msg_id, p.plain_size, p.cipher_size]
                          for p in idx.parts(r["id"])],
            })
        out.sort(key=lambda n: n["depth"])           # üst klasörler önce
        return out

    async def bootstrap(self) -> None:
        """Boş dizini kanaldaki en yeni anlık görüntüden kurar, sonraki günlüğü uygular."""
        if self.index.db.execute("SELECT COUNT(*) FROM nodes WHERE id != ?",
                                 (ROOT_ID,)).fetchone()[0]:
            raise SyncError("Bu bilgisayardaki dizin boş değil; katılma yalnızca yeni kurulumda yapılır.")
        doc = await self.backend.latest_doc(SNAPSHOT_EXT)
        if doc is None:
            raise SyncError("Bu kanalda eşitleme bilgisi yok. Önce asıl bilgisayarda TgDisk'in "
                            "yeni sürümünü bir kez açın.")
        payload = decode_snapshot(self.master, await self.backend.download(doc.msg_id))
        db = self.index.db
        with self.index.transaction():
            ids = {ROOT_UID: ROOT_ID}
            for n in payload["nodes"]:
                parent_id = ids.get(n["parent"])
                if parent_id is None:                # olmamalı; yine de kaybetme
                    parent_id = _rescue_folder(self.index).id
                    ids.setdefault(RESCUE_UID, parent_id)
                fk = base64.b64decode(n["fk"]) if n["fk"] else None
                cur = db.execute(
                    "INSERT INTO nodes(uid, parent_id, name, is_dir, size, mtime, ctime, sha256, "
                    "file_key, blocks_per_part, state, deleted_at, rev) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,'ready',?,?)",
                    (n["uid"], parent_id, n["name"], int(n["is_dir"]), n["size"], n["mtime"],
                     n["ctime"], n["sha256"], fk, n["bpp"], n["del"], n["rev"]))
                ids[n["uid"]] = cur.lastrowid
                db.executemany(
                    "INSERT INTO parts(node_id, idx, msg_id, plain_size, cipher_size) "
                    "VALUES (?,?,?,?,?)", [(cur.lastrowid, *p) for p in n["parts"]])
            db.executemany("INSERT OR IGNORE INTO sync_seen(op_id, pos, ts) VALUES (?,?,?)",
                           [tuple(s) for s in payload["seen"]])
            self.index.set_meta("sync_last_msg", str(payload["upto"]))
            self.index.set_meta("sync_last_snapshot", str(doc.msg_id))
        await self.pull()

    # ------------------------------------------------------------ arka plan

    async def run_forever(self, stop: asyncio.Event,
                          flush_orphans: Callable[[], Awaitable[None]] | None = None) -> None:
        """Sürücü açıkken: değişiklikleri biriktirip gönderir, kanalı yoklar, gerekince anlık
        görüntü alır, zamanı gelen parçaları siler. Hata sürücüyü durdurmaz; bekleme süresi
        büyüyerek yeniden denenir. stop kurulunca son bir kez gönderip döner."""
        next_pull = 0.0
        next_flush = time.monotonic() + ops.FLUSH_EVERY
        backoff = 0.0
        retry_at = 0.0
        while not stop.is_set():
            now = time.monotonic()
            if now >= retry_at:
                try:
                    if self._push_due():
                        await self.push()
                    if now >= next_pull:
                        await self.pull()
                        await self.refresh_vault()
                        await self.publish_vault()
                        if self.index.get_meta("sync_last_snapshot") is None:
                            await self.snapshot()      # açılışta ağ yoksa geçiş burada biter
                        else:
                            await self.snapshot_if_due()   # yoklama aralığında en çok bir kez
                        self.last_ok = time.time()
                        next_pull = now + ops.PULL_INTERVAL
                    if flush_orphans is not None and now >= next_flush:
                        await flush_orphans()
                        next_flush = now + ops.FLUSH_EVERY
                    self.last_error, backoff = None, 0.0
                except Exception as e:  # noqa: BLE001 - ağ, Telegram, bozuk veri: sonra yeniden
                    self.last_error = str(e) or type(e).__name__
                    backoff = min(ops.BACKOFF_MAX, backoff * 2 if backoff else ops.BACKOFF_MIN)
                    retry_at = time.monotonic() + backoff
                    self.say(f"Eşitleme hatası: {self.last_error} "
                             f"({int(backoff)} sn sonra yeniden denenecek)")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stop.wait(), ops.TICK)
        try:
            await self.push()
        except Exception as e:  # noqa: BLE001
            self.say(f"Kapanışta değişiklikler gönderilemedi ({e}); sonraki açılışta gidecek.")

    def _push_due(self) -> bool:
        r = self.index.db.execute("SELECT MIN(created) AS c, COUNT(*) AS n FROM sync_outbox").fetchone()
        if not r["n"]:
            return False
        return r["n"] >= 500 or time.time() - r["c"] >= ops.PUSH_DEBOUNCE

    def status(self) -> dict:
        return {"sync_last": self.last_ok, "sync_unsent": self.index.unsent_count(),
                "sync_waiting": pending_count(self.index), "sync_error": self.last_error}

    # ------------------------------------------------------------ yardımcı

    def _count(self, n: int) -> None:
        """Son anlık görüntüden beri işlenen op sayısı (anlık görüntü zamanlaması)."""
        if n:
            cur = int(self.index.get_meta("sync_ops_since_snap", "0"))
            self.index.set_meta("sync_ops_since_snap", str(cur + n))


__all__ = ["Sync", "SyncError", "JOURNAL_EXT", "SNAPSHOT_EXT", "VAULT_EXT"]
