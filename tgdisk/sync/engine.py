"""Eşitleme motoru: yerel değişiklikleri kanala gönderir, diğerlerininkini uygular.

Kanaldaki belge türleri uzantıdan anlaşılır (adlar rastgele):
  .bin parça · .dat günlük · .pak anlık görüntü · .cfg kasa
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path
from typing import Callable

from .. import crypto
from ..backends.base import Backend
from ..index import Index
from .apply import apply_op, retry_pending
from .ops import POS_MUL, decode_journal, encode_journal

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
        db = self.index.db
        n = 0
        for i, op in enumerate(payload.get("ops", [])):
            pos = msg_id * POS_MUL + i
            op_id = op.get("id")
            seen = db.execute("SELECT pos FROM sync_seen WHERE op_id=?", (op_id,)).fetchone()
            if seen is not None:
                if op.get("dev") == mine and pos < seen["pos"]:
                    self._first_position(op, seen["pos"], pos)
                continue
            if op.get("dev") == mine:
                r = db.execute("SELECT seq FROM sync_outbox WHERE op_id=?", (op_id,)).fetchone()
                if r is not None:                # gönderildi ama işaretlenemedi (çökme)
                    self.index.mark_sent([(r["seq"], pos)])
                continue
            try:
                apply_op(self.index, op, pos)
            except Exception as e:  # noqa: BLE001 - tek bozuk kayıt eşitlemeyi durdurmasın
                self.say(f"Eşitleme: uygulanamayan kayıt atlandı ({op.get('op')}: {e})")
            db.execute("INSERT OR IGNORE INTO sync_seen(op_id, pos, ts) VALUES (?,?,?)",
                       (op_id, pos, op.get("ts", time.time())))
            n += 1
        return n

    def _first_position(self, op: dict, later: int, first: int) -> None:
        """Kendi op'umuz kanala iki kez gitmiş: geçerli konum ilk görünüşüdür (diğer
        bilgisayarlar ikinci kopyayı atlar)."""
        db = self.index.db
        db.execute("UPDATE sync_seen SET pos=? WHERE op_id=?", (first, op["id"]))
        if op.get("uid"):
            db.execute("UPDATE nodes SET rev=? WHERE uid=? AND rev=?", (first, op["uid"], later))

    # ------------------------------------------------------------ yardımcı

    def _count(self, n: int) -> None:
        """Son anlık görüntüden beri işlenen op sayısı (anlık görüntü zamanlaması)."""
        if n:
            cur = int(self.index.get_meta("sync_ops_since_snap", "0"))
            self.index.set_meta("sync_ops_since_snap", str(cur + n))


__all__ = ["Sync", "SyncError", "JOURNAL_EXT", "SNAPSHOT_EXT", "VAULT_EXT"]
