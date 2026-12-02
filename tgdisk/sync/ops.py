"""Eşitleme sabitleri, op kurucuları ve belge kodlama.

Op'lar düğümleri `uid` ile anar. `place` bir düğümün tam yerleşimini taşır
(üst klasör, ad, çöp damgası); taşıma, çöpe atma ve geri alma hep budur.
"""

from __future__ import annotations

import base64
import json
import time
import uuid
import zlib
from typing import TYPE_CHECKING

from .. import crypto

if TYPE_CHECKING:
    from ..index import Node, Part

POS_MUL = 1_000_000              # kanal konumu = msg_id * POS_MUL + belgedeki sıra
PUSH_DEBOUNCE = 3.0              # sn: yerel değişiklikler bu kadar biriktirilip gönderilir
PULL_INTERVAL = 30.0             # sn: kanal bu aralıkla yoklanır
SNAPSHOT_EVERY = 1000            # op: bu kadar değişiklikte bir anlık görüntü
RESCUE_AFTER = 24 * 3600         # sn: üst klasörü gelmeyen kayıt "Kurtarılanlar"a
PURGE_DELAY = 7 * 24 * 3600      # sn: kalıcı silinen parçalar Telegram'dan bu kadar sonra silinir
SEEN_KEEP = 30 * 24 * 3600       # sn: tekrar koruması için görülen op kimlikleri
TICK = 1.0                       # sn: arka plan döngüsünün tur aralığı
BACKOFF_MIN = 30.0               # sn: eşitleme hatasından sonra ilk bekleme
BACKOFF_MAX = 300.0              # sn: hata sürerse en uzun bekleme
FLUSH_EVERY = 3600.0             # sn: zamanı gelen silinecek parçaları silme aralığı
ROOT_UID = "root"
RESCUE_UID = "recovered"
RESCUE_NAME = "Kurtarılanlar"


def _base(kind: str, dev: str) -> dict:
    return {"op": kind, "id": uuid.uuid4().hex, "dev": dev, "ts": time.time()}


def make_mkdir(dev: str, node: "Node", parent_uid: str) -> dict:
    return {**_base("mkdir", dev), "uid": node.uid, "parent": parent_uid, "name": node.name,
            "mtime": node.mtime, "ctime": node.ctime}


def make_file(dev: str, node: "Node", parent_uid: str, parts: list["Part"]) -> dict:
    return {**_base("file", dev), "uid": node.uid, "parent": parent_uid, "name": node.name,
            "size": node.size, "mtime": node.mtime, "ctime": node.ctime, "sha256": node.sha256,
            "fk": base64.b64encode(node.file_key).decode("ascii"), "bpp": node.blocks_per_part,
            "parts": [[p.idx, p.msg_id, p.plain_size, p.cipher_size] for p in parts]}


def make_place(dev: str, node: "Node", parent_uid: str) -> dict:
    return {**_base("place", dev), "uid": node.uid, "parent": parent_uid, "name": node.name,
            "del": node.deleted_at}


def make_purge(dev: str, uids: list[str]) -> dict:
    return {**_base("purge", dev), "uids": list(uids)}


# ------------------------------------------------------------------ belgeler

AAD_JOURNAL = b"tgdisk/journal"
AAD_SNAPSHOT = b"tgdisk/snapshot"


def _seal(master: bytes, payload: dict, aad: bytes) -> bytes:
    data = zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 6)
    return crypto.seal(master, data, aad)


def _open(master: bytes, blob: bytes, aad: bytes) -> dict:
    """Bozuk / başka anahtarla şifrelenmiş belge: crypto.CryptoError."""
    data = crypto.open_sealed(master, blob, aad)
    try:
        payload = json.loads(zlib.decompress(data).decode("utf-8"))
    except (zlib.error, ValueError) as e:
        raise crypto.CryptoError("Eşitleme belgesi okunamadı") from e
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise crypto.CryptoError("Eşitleme belgesinin sürümü tanınmıyor")
    return payload


def encode_journal(master: bytes, dev: str, ops: list[dict]) -> bytes:
    return _seal(master, {"v": 1, "dev": dev, "ops": ops}, AAD_JOURNAL)


def decode_journal(master: bytes, blob: bytes) -> dict:
    return _open(master, blob, AAD_JOURNAL)


def encode_snapshot(master: bytes, payload: dict) -> bytes:
    return _seal(master, {**payload, "v": 1}, AAD_SNAPSHOT)


def decode_snapshot(master: bytes, blob: bytes) -> dict:
    return _open(master, blob, AAD_SNAPSHOT)
