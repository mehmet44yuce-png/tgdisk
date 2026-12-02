"""Eşitleme testleri için ortak yardımcılar."""

from __future__ import annotations

import base64
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from tgdisk.backends.local import LocalBackend
from tgdisk.core import Disk
from tgdisk.index import Index
from tgdisk.sync.engine import Sync


@dataclass
class PC:
    """Testte bir "bilgisayar": kendi dizini, aynı kanal (ortak yerel depo)."""
    name: str
    index: Index
    backend: LocalBackend
    disk: Disk
    sync: Sync
    said: list


def make_pc(tmp_path: Path, name: str, store: Path, master: bytes, enable: bool = True) -> PC:
    home = tmp_path / name
    home.mkdir(parents=True, exist_ok=True)
    index = Index(home / "index.db")
    if enable:
        index.set_meta("sync_device", f"dev-{name}")
    backend = LocalBackend(store)
    disk = Disk(index, backend, master, home / "tmp", blocks_per_part=4)
    said: list = []
    sync = Sync(index, backend, master, home / "tmp", say=said.append)
    return PC(name, index, backend, disk, sync, said)


async def converge(*pcs: PC, rounds: int = 5) -> None:
    """Herkes gönderir, herkes alır; değişiklik kalmayana dek."""
    for _ in range(rounds):
        changed = 0
        for pc in pcs:
            changed += await pc.sync.push()
        for pc in pcs:
            changed += await pc.sync.pull()
        if not changed:
            return
    raise AssertionError("eşitleme yakınsamadı")


def dump(index: Index) -> set[tuple]:
    """Dizinin karşılaştırılabilir özeti: (yol, klasör mü, boyut, sha256, çöpte mi).
    Yerel kayıt numaralarına bakmaz; iki bilgisayarda aynı olmalı."""
    out = set()
    rows = index.db.execute("SELECT id FROM nodes WHERE state='ready' AND id != 1").fetchall()
    for r in rows:
        n = index.node(r["id"])
        out.add((index.path_of(n.id), n.is_dir, n.size, n.sha256, n.deleted_at is not None))
    return out


def live_paths(index: Index) -> set[str]:
    return {p for p, _d, _s, _h, trashed in dump(index) if not trashed}


def trashed_paths(index: Index) -> set[str]:
    return {p for p, _d, _s, _h, trashed in dump(index) if trashed}


# ------------------------------------------------------------ elle op kurma

def _base(kind: str, dev: str = "dev-b") -> dict:
    return {"op": kind, "id": uuid.uuid4().hex, "dev": dev, "ts": time.time()}


def op_mkdir(uid: str, parent: str, name: str) -> dict:
    return {**_base("mkdir"), "uid": uid, "parent": parent, "name": name,
            "mtime": 1.0, "ctime": 1.0}


def op_file(uid: str, parent: str, name: str, sha: str = "ab", size: int = 3,
            parts: list | None = None) -> dict:
    return {**_base("file"), "uid": uid, "parent": parent, "name": name, "size": size,
            "mtime": 1.0, "ctime": 1.0, "sha256": sha,
            "fk": base64.b64encode(os.urandom(60)).decode("ascii"), "bpp": 4,
            "parts": parts if parts is not None else [[0, 99, size, size + 4096 + 16]]}


def op_place(uid: str, parent: str, name: str, deleted: float | None = None,
             ts: float | None = None) -> dict:
    op = {**_base("place"), "uid": uid, "parent": parent, "name": name, "del": deleted}
    if ts is not None:
        op["ts"] = ts
    return op


def op_purge(*uids: str) -> dict:
    return {**_base("purge"), "uids": list(uids)}
