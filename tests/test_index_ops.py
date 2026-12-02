"""Dizin: eşitleme şeması, sabit kök kimliği, gecikmeli kalıcı silme, op yayımı."""

import sqlite3
import time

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
