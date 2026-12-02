"""Dizin: eşitleme şeması, sabit kök kimliği, gecikmeli kalıcı silme, op yayımı."""

import sqlite3
import time

import pytest

from tgdisk.index import Index
from tgdisk.sync.ops import PURGE_DELAY

OLD_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE nodes (
    id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, parent_id INTEGER REFERENCES nodes(id),
    name TEXT NOT NULL, is_dir INTEGER NOT NULL, size INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL, ctime REAL NOT NULL, sha256 TEXT, file_key BLOB,
    blocks_per_part INTEGER, state TEXT NOT NULL DEFAULT 'ready', deleted_at REAL);
CREATE TABLE parts (node_id INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    idx INTEGER NOT NULL, msg_id INTEGER NOT NULL, plain_size INTEGER NOT NULL,
    cipher_size INTEGER NOT NULL, PRIMARY KEY (node_id, idx));
CREATE TABLE orphan_msgs (msg_id INTEGER PRIMARY KEY, added REAL NOT NULL);
INSERT INTO nodes(id, uid, parent_id, name, is_dir, mtime, ctime)
    VALUES (1, 'eski-rastgele-kok', NULL, '', 1, 0, 0);
INSERT INTO nodes(id, uid, parent_id, name, is_dir, mtime, ctime)
    VALUES (2, 'u2', 1, 'a', 1, 0, 0);
INSERT INTO orphan_msgs VALUES (7, 0);
"""


def _store_bins(tmp_path):
    return sorted(p.name for p in (tmp_path / "store").glob("*.bin"))


def test_new_index_root_uid_is_root(tmp_path):
    idx = Index(tmp_path / "i.db")
    assert idx.node(1).uid == "root"
    idx.close()


def test_old_db_gets_new_columns(tmp_path):
    p = tmp_path / "old.db"
    db = sqlite3.connect(p)
    db.executescript(OLD_SCHEMA)
    db.close()
    idx = Index(p)
    assert idx.node(2).rev == 0
    assert idx.node(1).uid == "eski-rastgele-kok"      # göç kökü ancak eşitleme açılınca değiştirir
    assert idx.db.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0] == 0
    assert idx.orphans() == [7]                          # eski kayıtlar hemen silinebilir
    assert not idx.sync_enabled and idx.device_id is None
    idx.close()


async def test_purge_delays_message_delete_when_sync_enabled(disk, tmp_path):
    disk.index.set_meta("sync_device", "d1")
    assert disk.index.sync_enabled and disk.index.device_id == "d1"
    (tmp_path / "f.txt").write_bytes(b"merhaba")
    await disk.put(tmp_path / "f.txt", "/f.txt")
    before = _store_bins(tmp_path)
    await disk.rm("/f.txt")
    assert await disk.empty_trash() == 1
    assert _store_bins(tmp_path) == before                 # diğer bilgisayar hâlâ okuyabilir
    assert disk.index.orphans() == []
    later = time.time() + PURGE_DELAY + 1
    assert len(disk.index.orphans(now=later)) == 1


async def test_purge_immediate_without_sync(disk, tmp_path):
    (tmp_path / "f.txt").write_bytes(b"merhaba")
    await disk.put(tmp_path / "f.txt", "/f.txt")
    await disk.rm("/f.txt")
    await disk.empty_trash()
    assert _store_bins(tmp_path) == []


@pytest.fixture
def sdisk(disk):
    """Eşitlemesi açık disk."""
    disk.index.set_meta("sync_device", "dev-a")
    return disk


def _ops(index):
    return [op for _, op in index.outbox()]


async def test_each_local_change_emits_one_op(sdisk, tmp_path):
    idx = sdisk.index
    (tmp_path / "f").write_bytes(b"x" * (5 * 1024 * 1024))     # 2 parça (4 MiB'lık)
    a = await sdisk.mkdir("/a")
    f = await sdisk.put(tmp_path / "f", "/a/x")
    await sdisk.mv("/a/x", "/a/y")
    await sdisk.rm("/a/y")
    await sdisk.restore(f.id)
    await sdisk.rm("/a/y")
    await sdisk.empty_trash([f.id])
    ops = _ops(idx)
    assert [o["op"] for o in ops] == ["mkdir", "file", "place", "place", "place", "place", "purge"]
    assert all(o["dev"] == "dev-a" and o["id"] and o["ts"] for o in ops)
    assert len({o["id"] for o in ops}) == len(ops)
    mk, fo, mv, rm, rs = ops[:5]
    assert mk["uid"] == a.uid and mk["parent"] == "root" and mk["name"] == "a"
    assert fo["uid"] == f.uid and fo["parent"] == a.uid and fo["name"] == "x"
    assert fo["size"] == 5 * 1024 * 1024 and fo["bpp"] == 4 and fo["sha256"] == f.sha256
    assert len(fo["parts"]) == 2 and fo["parts"][0][0] == 0 and fo["fk"]
    assert mv["name"] == "y" and mv["parent"] == a.uid and mv["del"] is None
    assert rm["del"] is not None and rs["del"] is None
    assert ops[6]["uids"] == [f.uid]


async def test_overwrite_emits_trash_place_then_file(sdisk, tmp_path):
    (tmp_path / "f").write_bytes(b"1")
    old = await sdisk.put(tmp_path / "f", "/x")
    (tmp_path / "f").write_bytes(b"22")
    new = await sdisk.put(tmp_path / "f", "/x")
    last2 = _ops(sdisk.index)[-2:]
    assert [o["op"] for o in last2] == ["place", "file"]
    assert last2[0]["uid"] == old.uid and last2[0]["del"] is not None and last2[0]["name"] == "x"
    assert last2[1]["uid"] == new.uid


async def test_pending_rev_and_mark_sent(sdisk):
    idx = sdisk.index
    a = await sdisk.mkdir("/a")
    (seq, _), = idx.outbox()
    assert idx.node(a.id).rev == -seq
    idx.mark_sent([(seq, 5_000_001)])
    assert idx.node(a.id).rev == 5_000_001
    assert idx.unsent_count() == 0 and idx.outbox() == []
    assert idx.db.execute("SELECT pos FROM sync_seen").fetchone()[0] == 5_000_001


async def test_mark_sent_does_not_clobber_newer_pending(sdisk):
    idx = sdisk.index
    await sdisk.mkdir("/a")
    a = idx.resolve("/a")
    idx.mark_sent([(idx.outbox()[0][0], 1_000_000)])
    await sdisk.mv("/a", "/b")
    await sdisk.mv("/b", "/c")
    (s1, _), (s2, _) = idx.outbox()
    idx.mark_sent([(s1, 2_000_000)])
    assert idx.node(a.id).rev == -s2
    assert idx.unsent_count() == 1


async def test_no_outbox_when_sync_disabled(disk):
    await disk.mkdir("/a")
    await disk.mv("/a", "/b")
    assert disk.index.unsent_count() == 0
    assert disk.index.node(disk.index.resolve("/b").id).rev == 0


async def test_reused_node_id_gets_its_own_key(disk, tmp_path):
    (tmp_path / "a").write_bytes(b"A" * 100)
    (tmp_path / "b").write_bytes(b"B" * 100)
    a = await disk.put(tmp_path / "a", "/a")
    assert await disk.read(disk.stat("/a"), 0, 5) == b"AAAAA"   # anahtar önbelleğe girer
    await disk.rm("/a")
    await disk.empty_trash()
    b = await disk.put(tmp_path / "b", "/b")
    assert b.id == a.id                                         # SQLite numarayı yeniden kullandı
    assert await disk.read(disk.stat("/b"), 0, 5) == b"BBBBB"
