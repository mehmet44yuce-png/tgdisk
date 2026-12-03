"""SQLite dizini: klasör ağacı, dosya sürümleri ve Telegram mesajlarına eşleme."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .sync import ops as sops
from .sync.ops import PURGE_DELAY, ROOT_UID as SYNC_ROOT_UID

ROOT_ID = 1

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Telegram'a yüklenen miktar (günlük sınır için; yalnız bu bilgisayar, eşitlenmez)
CREATE TABLE IF NOT EXISTS upload_log (
    ts    REAL NOT NULL,
    bytes INTEGER NOT NULL,
    files INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS upload_log_ts ON upload_log(ts);

CREATE TABLE IF NOT EXISTS nodes (
    id          INTEGER PRIMARY KEY,
    uid         TEXT NOT NULL UNIQUE,
    parent_id   INTEGER REFERENCES nodes(id),
    name        TEXT NOT NULL,
    is_dir      INTEGER NOT NULL,
    size        INTEGER NOT NULL DEFAULT 0,
    mtime       REAL NOT NULL,
    ctime       REAL NOT NULL,
    sha256      TEXT,
    file_key    BLOB,              -- ana anahtarla sarılmış dosya anahtarı
    blocks_per_part INTEGER,
    state       TEXT NOT NULL DEFAULT 'ready',   -- ready | uploading
    deleted_at  REAL,              -- NULL değilse çöp kutusunda
    rev         INTEGER NOT NULL DEFAULT 0       -- eşitleme: yerleşimi belirleyen kanal konumu; <0 = gönderilmedi
);

-- Aynı klasörde aynı adla yalnızca bir canlı kayıt
CREATE UNIQUE INDEX IF NOT EXISTS nodes_live_name
    ON nodes(parent_id, name) WHERE deleted_at IS NULL AND state = 'ready';
CREATE INDEX IF NOT EXISTS nodes_parent ON nodes(parent_id);

CREATE TABLE IF NOT EXISTS parts (
    node_id     INTEGER NOT NULL REFERENCES nodes(id) ON DELETE CASCADE,
    idx         INTEGER NOT NULL,
    msg_id      INTEGER NOT NULL,
    plain_size  INTEGER NOT NULL,
    cipher_size INTEGER NOT NULL,
    PRIMARY KEY (node_id, idx)
);

-- Telegram'dan silinmesi bekleyen mesajlar (çöp boşaltma, yarım kalan yüklemeler)
CREATE TABLE IF NOT EXISTS orphan_msgs (
    msg_id  INTEGER PRIMARY KEY,
    added   REAL NOT NULL,
    not_before REAL NOT NULL DEFAULT 0   -- bu zamandan önce silinmez (eşitlemede kalıcı silme gecikmesi)
);

-- Eşitleme: diğer bilgisayarlara gönderilecek yerel değişiklikler
CREATE TABLE IF NOT EXISTS sync_outbox (
    seq      INTEGER PRIMARY KEY AUTOINCREMENT,
    op_id    TEXT NOT NULL UNIQUE,
    body     TEXT NOT NULL,        -- op (JSON)
    uids     TEXT NOT NULL,        -- yerleşimi bu op'a bağlı düğümler (JSON liste)
    created  REAL NOT NULL         -- gönderilen satır silinir (kaydı sync_seen'de kalır)
);
-- Eşitleme: düğümü ya da üst klasörü henüz gelmemiş uzak op'lar
CREATE TABLE IF NOT EXISTS sync_pending (
    id       INTEGER PRIMARY KEY,
    pos      INTEGER NOT NULL,
    wait_uid TEXT NOT NULL,
    body     TEXT NOT NULL,
    added    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sync_pending_wait ON sync_pending(wait_uid);
-- Eşitleme: uygulanmış op kimlikleri (aynı günlüğün iki kez gelmesine karşı)
CREATE TABLE IF NOT EXISTS sync_seen (
    op_id TEXT PRIMARY KEY,
    pos   INTEGER NOT NULL,
    ts    REAL NOT NULL
);
"""

# Eski veritabanlarına eklenecek sütunlar: (tablo, sütun, tanım)
_ADDED_COLUMNS = [
    ("nodes", "rev", "INTEGER NOT NULL DEFAULT 0"),
    ("orphan_msgs", "not_before", "REAL NOT NULL DEFAULT 0"),
]


class IndexError_(Exception):
    pass


class NotFound(IndexError_):
    pass


class AlreadyExists(IndexError_):
    pass


class NotADirectory(IndexError_):
    pass


class IsADirectory(IndexError_):
    pass


class DirectoryNotEmpty(IndexError_):
    pass


@dataclass
class Node:
    id: int
    uid: str
    parent_id: int | None
    name: str
    is_dir: bool
    size: int
    mtime: float
    ctime: float
    sha256: str | None
    file_key: bytes | None
    blocks_per_part: int | None
    state: str
    deleted_at: float | None
    rev: int = 0

    @classmethod
    def from_row(cls, r: sqlite3.Row) -> "Node":
        return cls(
            id=r["id"], uid=r["uid"], parent_id=r["parent_id"], name=r["name"],
            is_dir=bool(r["is_dir"]), size=r["size"], mtime=r["mtime"], ctime=r["ctime"],
            sha256=r["sha256"], file_key=r["file_key"], blocks_per_part=r["blocks_per_part"],
            state=r["state"], deleted_at=r["deleted_at"], rev=r["rev"],
        )


@dataclass
class Part:
    idx: int
    msg_id: int
    plain_size: int
    cipher_size: int


def split_path(path: str) -> list[str]:
    """'/a/b/c' veya 'a\\b\\c' -> ['a','b','c']. '.' ve '..' kabul edilmez."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    for p in parts:
        if p in (".", ".."):
            raise IndexError_(f"Geçersiz yol bileşeni: {p!r}")
    return parts


def norm_path(path: str) -> str:
    return "/" + "/".join(split_path(path))


class Index:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self._add_missing_columns()
        self.db.executescript(SCHEMA)
        self._ensure_root()

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------ yükleme kaydı

    def record_upload(self, ts: float, nbytes: int, files: int = 1) -> None:
        self.db.execute("INSERT INTO upload_log(ts, bytes, files) VALUES (?, ?, ?)",
                        (ts, int(nbytes), int(files)))
        # iki günden eskisi gereksiz
        self.db.execute("DELETE FROM upload_log WHERE ts < ?", (ts - 2 * 86400,))

    def usage_since(self, ts: float) -> tuple[int, int]:
        row = self.db.execute("SELECT COALESCE(SUM(bytes), 0), COALESCE(SUM(files), 0) "
                              "FROM upload_log WHERE ts >= ?", (ts,)).fetchone()
        return int(row[0]), int(row[1])

    def upload_times_since(self, ts: float) -> list[tuple[float, int, int]]:
        return [(r[0], r[1], r[2]) for r in self.db.execute(
            "SELECT ts, bytes, files FROM upload_log WHERE ts >= ? ORDER BY ts", (ts,))]

    # ------------------------------------------------------------ yardımcılar

    def _add_missing_columns(self) -> None:
        """Eski sürümün veritabanına yeni sütunları ekler (SCHEMA'daki indekslerden önce)."""
        for table, col, decl in _ADDED_COLUMNS:
            cols = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if cols and col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")

    def _ensure_root(self) -> None:
        if self.db.execute("SELECT 1 FROM nodes WHERE id=?", (ROOT_ID,)).fetchone():
            return
        now = time.time()
        self.db.execute(
            "INSERT INTO nodes(id, uid, parent_id, name, is_dir, mtime, ctime) "
            "VALUES (?, ?, NULL, '', 1, ?, ?)",
            (ROOT_ID, SYNC_ROOT_UID, now, now),
        )

    @property
    def device_id(self) -> str | None:
        """Eşitleme açıksa bu kurulumun cihaz kimliği."""
        return self.get_meta("sync_device")

    @property
    def sync_enabled(self) -> bool:
        return self.device_id is not None

    def node_by_uid(self, uid: str) -> Node | None:
        r = self.db.execute("SELECT * FROM nodes WHERE uid=?", (uid,)).fetchone()
        return Node.from_row(r) if r else None

    def transaction(self):
        return _Tx(self.db)

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def node(self, node_id: int) -> Node:
        r = self.db.execute("SELECT * FROM nodes WHERE id=?", (node_id,)).fetchone()
        if not r:
            raise NotFound(f"Kayıt yok: {node_id}")
        return Node.from_row(r)

    def child(self, parent_id: int, name: str) -> Node | None:
        r = self.db.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND name=? "
            "AND deleted_at IS NULL AND state='ready'", (parent_id, name)).fetchone()
        return Node.from_row(r) if r else None

    def resolve(self, path: str) -> Node:
        node = self.node(ROOT_ID)
        for comp in split_path(path):
            if not node.is_dir:
                raise NotADirectory(f"Klasör değil: {node.name}")
            nxt = self.child(node.id, comp)
            if nxt is None:
                raise NotFound(f"Bulunamadı: {norm_path(path)}")
            node = nxt
        return node

    def try_resolve(self, path: str) -> Node | None:
        try:
            return self.resolve(path)
        except NotFound:
            return None

    def path_of(self, node_id: int) -> str:
        names: list[str] = []
        n = self.node(node_id)
        while n.parent_id is not None:
            names.append(n.name)
            n = self.node(n.parent_id)
        return "/" + "/".join(reversed(names))

    def parent_and_name(self, path: str) -> tuple[Node, str]:
        comps = split_path(path)
        if not comps:
            raise IndexError_("Kök klasör üzerinde bu işlem yapılamaz")
        parent = self.resolve("/".join(comps[:-1]))
        if not parent.is_dir:
            raise NotADirectory(f"Klasör değil: {norm_path('/'.join(comps[:-1]))}")
        return parent, comps[-1]

    # ------------------------------------------------------------ listeleme

    def list_dir(self, node_id: int) -> list[Node]:
        rows = self.db.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND deleted_at IS NULL AND state='ready' "
            "ORDER BY is_dir DESC, name COLLATE NOCASE", (node_id,)).fetchall()
        return [Node.from_row(r) for r in rows]

    def parts(self, node_id: int) -> list[Part]:
        rows = self.db.execute(
            "SELECT idx, msg_id, plain_size, cipher_size FROM parts WHERE node_id=? ORDER BY idx",
            (node_id,)).fetchall()
        return [Part(r["idx"], r["msg_id"], r["plain_size"], r["cipher_size"]) for r in rows]

    def trash(self) -> list[Node]:
        """Çöp kutusundaki en üst düzey kayıtlar (silinen klasörün içi ayrıca listelenmez)."""
        rows = self.db.execute(
            "SELECT n.* FROM nodes n LEFT JOIN nodes p ON p.id = n.parent_id "
            "WHERE n.deleted_at IS NOT NULL AND (p.deleted_at IS NULL OR p.deleted_at != n.deleted_at) "
            "ORDER BY n.deleted_at DESC").fetchall()
        return [Node.from_row(r) for r in rows]

    def usage(self) -> dict:
        r = self.db.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM nodes "
            "WHERE is_dir=0 AND deleted_at IS NULL AND state='ready'").fetchone()
        t = self.db.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(size),0) s FROM nodes "
            "WHERE is_dir=0 AND deleted_at IS NOT NULL").fetchone()
        d = self.db.execute(
            "SELECT COUNT(*) c FROM nodes WHERE is_dir=1 AND deleted_at IS NULL AND id != ?",
            (ROOT_ID,)).fetchone()
        return {"files": r["c"], "bytes": r["s"], "dirs": d["c"],
                "trash_files": t["c"], "trash_bytes": t["s"]}

    # ------------------------------------------------------------ değiştirme

    def mkdir(self, parent_id: int, name: str) -> Node:
        if self.child(parent_id, name):
            raise AlreadyExists(f"Zaten var: {name}")
        now = time.time()
        with self.transaction():
            cur = self.db.execute(
                "INSERT INTO nodes(uid, parent_id, name, is_dir, mtime, ctime) VALUES (?,?,?,1,?,?)",
                (str(uuid.uuid4()), parent_id, name, now, now))
            nid = cur.lastrowid
            dev = self.device_id
            if dev is not None:
                self._emit(sops.make_mkdir(dev, self.node(nid), self._uid(parent_id)),
                           [self.node(nid).uid])
        return self.node(nid)

    def begin_file(self, parent_id: int, name: str, size: int, mtime: float,
                   file_key_wrapped: bytes, blocks_per_part: int) -> Node:
        """Yükleme süren dosya kaydı oluşturur (state='uploading', listede görünmez)."""
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO nodes(uid, parent_id, name, is_dir, size, mtime, ctime, file_key, "
            "blocks_per_part, state) VALUES (?,?,?,0,?,?,?,?,?,'uploading')",
            (str(uuid.uuid4()), parent_id, name, size, mtime, now, file_key_wrapped, blocks_per_part))
        return self.node(cur.lastrowid)

    def add_part(self, node_id: int, part: Part) -> None:
        self.db.execute(
            "INSERT INTO parts(node_id, idx, msg_id, plain_size, cipher_size) VALUES (?,?,?,?,?)",
            (node_id, part.idx, part.msg_id, part.plain_size, part.cipher_size))

    def finish_file(self, node_id: int, sha256: str) -> list[int]:
        """Yüklemeyi tamamlar. Aynı adlı eski sürümü çöpe atar; çöpe giden kayıt id'lerini döner."""
        with self.transaction():
            n = self.node(node_id)
            old = self.child(n.parent_id, n.name)
            trashed: list[int] = []
            if old is not None:
                if old.is_dir:
                    raise IsADirectory(f"Aynı adda klasör var: {n.name}")
                self._mark_deleted(old.id, time.time())
                self._emit_place(old.id)
                trashed.append(old.id)
            self.db.execute("UPDATE nodes SET state='ready', sha256=? WHERE id=?", (sha256, node_id))
            dev = self.device_id
            if dev is not None:
                done = self.node(node_id)
                self._emit(sops.make_file(dev, done, self._uid(done.parent_id), self.parts(node_id)),
                           [done.uid])
            self._touch(n.parent_id)
        return trashed

    def abort_file(self, node_id: int) -> list[int]:
        """Yarım kalan yüklemeyi siler; Telegram'dan silinecek mesaj id'lerini döner."""
        with self.transaction():
            msgs = [p.msg_id for p in self.parts(node_id)]
            self._queue_orphans(msgs)
            self.db.execute("DELETE FROM nodes WHERE id=?", (node_id,))
        return msgs

    def stale_uploads(self) -> list[Node]:
        rows = self.db.execute("SELECT * FROM nodes WHERE state='uploading'").fetchall()
        return [Node.from_row(r) for r in rows]

    def move(self, node_id: int, new_parent_id: int, new_name: str, overwrite: bool = False) -> list[int]:
        with self.transaction():
            n = self.node(node_id)
            # Klasörü kendi altına taşımayı engelle
            p = self.node(new_parent_id)
            while True:
                if p.id == node_id:
                    raise IndexError_("Klasör kendi içine taşınamaz")
                if p.parent_id is None:
                    break
                p = self.node(p.parent_id)
            trashed: list[int] = []
            existing = self.child(new_parent_id, new_name)
            if existing is not None and existing.id != node_id:
                if not overwrite:
                    raise AlreadyExists(f"Hedefte zaten var: {new_name}")
                if existing.is_dir and not n.is_dir:
                    raise IsADirectory(f"Hedef bir klasör: {new_name}")
                if existing.is_dir and self.list_dir(existing.id):
                    raise DirectoryNotEmpty(f"Hedef klasör boş değil: {new_name}")
                self._mark_deleted(existing.id, time.time())
                self._emit_place(existing.id)
                trashed.append(existing.id)
            self.db.execute("UPDATE nodes SET parent_id=?, name=? WHERE id=?",
                            (new_parent_id, new_name, node_id))
            self._emit_place(node_id)
            self._touch(n.parent_id)
            self._touch(new_parent_id)
        return trashed

    def delete(self, node_id: int, recursive: bool = False) -> None:
        if node_id == ROOT_ID:
            raise IndexError_("Kök klasör silinemez")
        n = self.node(node_id)
        if n.is_dir and not recursive and self.list_dir(node_id):
            raise DirectoryNotEmpty(f"Klasör boş değil: {n.name}")
        with self.transaction():
            self._mark_deleted(node_id, time.time())
            self._emit_place(node_id)
            self._touch(n.parent_id)

    def restore(self, node_id: int) -> None:
        with self.transaction():
            n = self.node(node_id)
            if n.deleted_at is None:
                return
            parent = self.node(n.parent_id)
            if parent.deleted_at is not None:
                raise IndexError_("Önce üst klasör geri alınmalı")
            if self.child(n.parent_id, n.name):
                raise AlreadyExists(f"Aynı adda kayıt var: {n.name}")
            self._revive(node_id, n.deleted_at)
            self._emit_place(node_id)

    def trash_children(self, node_id: int) -> list[Node]:
        """Çöpteki bir klasörün, onunla birlikte silinmiş çocukları."""
        n = self.node(node_id)
        if n.deleted_at is None:
            return []
        rows = self.db.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND deleted_at=? AND state='ready' "
            "ORDER BY is_dir DESC, name COLLATE NOCASE", (node_id, n.deleted_at)).fetchall()
        return [Node.from_row(r) for r in rows]

    def restore_to(self, node_id: int, new_parent_id: int, new_name: str,
                   overwrite: bool = False) -> None:
        """Çöpteki kaydı (ve onunla silinen alt ağacı) verilen klasöre, verilen adla geri alır."""
        with self.transaction():
            n = self.node(node_id)
            if n.deleted_at is None:
                raise IndexError_("Kayıt çöp kutusunda değil")
            parent = self.node(new_parent_id)
            if not parent.is_dir or parent.deleted_at is not None:
                raise NotADirectory(f"Hedef klasör yok: {parent.name}")
            existing = self.child(new_parent_id, new_name)
            if existing is not None:
                if not overwrite:
                    raise AlreadyExists(f"Hedefte zaten var: {new_name}")
                self._mark_deleted(existing.id, time.time())
                self._emit_place(existing.id)
            # önce taşı (hedef ad yukarıda boş), sonra alt ağacı geri al
            self.db.execute("UPDATE nodes SET parent_id=?, name=? WHERE id=?",
                            (new_parent_id, new_name, node_id))
            self._revive(node_id, n.deleted_at)
            self._emit_place(node_id)
            self._touch(new_parent_id)

    def purge(self, node_ids: list[int] | None = None) -> list[int]:
        """Çöp kutusundaki kayıtları kalıcı siler. Telegram'dan silinecek mesaj id'lerini döner."""
        with self.transaction():
            if node_ids is None:
                rows = self.db.execute("SELECT id FROM nodes WHERE deleted_at IS NOT NULL").fetchall()
                targets = [r["id"] for r in rows]
            else:
                targets = []
                for nid in node_ids:
                    if self.node(nid).deleted_at is None:
                        raise IndexError_("Yalnızca çöp kutusundaki kayıtlar kalıcı silinebilir")
                    targets.extend(self._subtree(nid))
            msgs: list[int] = []
            uids: list[str] = []
            # Önce çocuklar: derinliğe göre tersten sil
            for nid in sorted(set(targets), key=lambda i: -len(self._ancestors(i))):
                msgs.extend(p.msg_id for p in self.parts(nid))
                uids.append(self._uid(nid))
                self.db.execute("DELETE FROM nodes WHERE id=?", (nid,))
            dev = self.device_id
            if dev is not None and uids:
                self._emit(sops.make_purge(dev, uids), [])
            # Eşitlemede diğer bilgisayar kalıcı silmeyi görene kadar parçaları okuyabilsin
            self._queue_orphans(msgs, delay=PURGE_DELAY if self.sync_enabled else 0)
        return msgs

    def orphans(self, now: float | None = None) -> list[int]:
        """Telegram'dan silinme zamanı gelmiş mesajlar."""
        now = time.time() if now is None else now
        return [r["msg_id"] for r in self.db.execute(
            "SELECT msg_id FROM orphan_msgs WHERE not_before <= ?", (now,))]

    def clear_orphans(self, msg_ids: list[int]) -> None:
        self.db.executemany("DELETE FROM orphan_msgs WHERE msg_id=?", [(m,) for m in msg_ids])

    # ------------------------------------------------------------ eşitleme kutusu

    def outbox(self, limit: int = 500) -> list[tuple[int, dict]]:
        """Gönderilmemiş yerel op'lar: (seq, op), eskiden yeniye."""
        rows = self.db.execute(
            "SELECT seq, body FROM sync_outbox ORDER BY seq LIMIT ?", (limit,)).fetchall()
        return [(r["seq"], json.loads(r["body"])) for r in rows]

    def unsent_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0]

    def mark_sent(self, items: list[tuple[int, int]]) -> None:
        """(seq, kanal konumu) çiftleri: op gönderildi. Düğümün rev'i yalnızca daha yeni bir
        yerel op beklemiyorsa (rev hâlâ bu op'u gösteriyorsa) gerçek konuma çekilir."""
        with self.transaction():
            for seq, pos in items:
                r = self.db.execute("SELECT op_id, body, uids FROM sync_outbox WHERE seq=?",
                                    (seq,)).fetchone()
                if r is None:
                    continue
                for u in json.loads(r["uids"]):
                    self.db.execute("UPDATE nodes SET rev=? WHERE uid=? AND rev=?", (pos, u, -seq))
                self.db.execute("INSERT OR IGNORE INTO sync_seen(op_id, pos, ts) VALUES (?,?,?)",
                                (r["op_id"], pos, json.loads(r["body"])["ts"]))
                self.db.execute("DELETE FROM sync_outbox WHERE seq=?", (seq,))

    def _emit(self, op: dict, uids: list[str]) -> None:
        """Yerel değişikliği (çağıranın işlemi içinde) eşitleme kutusuna yazar; uids düğümlerinin
        rev'i -seq olur: gönderilene kadar uzak değişiklikler bu düğümlerin yerleşimini ezmez."""
        if self.device_id is None:
            return
        cur = self.db.execute(
            "INSERT INTO sync_outbox(op_id, body, uids, created) VALUES (?,?,?,?)",
            (op["id"], json.dumps(op, ensure_ascii=False), json.dumps(uids), time.time()))
        self.db.executemany("UPDATE nodes SET rev=? WHERE uid=?", [(-cur.lastrowid, u) for u in uids])

    def _emit_place(self, node_id: int) -> None:
        dev = self.device_id
        if dev is None:
            return
        n = self.node(node_id)
        self._emit(sops.make_place(dev, n, self._uid(n.parent_id)), [n.uid])

    def _uid(self, node_id: int) -> str:
        return self.db.execute("SELECT uid FROM nodes WHERE id=?", (node_id,)).fetchone()["uid"]

    # ------------------------------------------------------------ iç

    def _queue_orphans(self, msgs: list[int], delay: float = 0) -> None:
        now = time.time()
        self.db.executemany(
            "INSERT OR IGNORE INTO orphan_msgs(msg_id, added, not_before) VALUES (?,?,?)",
            [(m, now, now + delay) for m in msgs])

    def _touch(self, node_id: int | None) -> None:
        if node_id is not None:
            self.db.execute("UPDATE nodes SET mtime=? WHERE id=?", (time.time(), node_id))

    def _subtree(self, node_id: int) -> list[int]:
        rows = self.db.execute(
            "WITH RECURSIVE t(id) AS (SELECT ? UNION ALL "
            "SELECT n.id FROM nodes n JOIN t ON n.parent_id = t.id) SELECT id FROM t",
            (node_id,)).fetchall()
        return [r["id"] for r in rows]

    def _ancestors(self, node_id: int) -> list[int]:
        out = []
        n = self.node(node_id)
        while n.parent_id is not None:
            out.append(n.parent_id)
            n = self.node(n.parent_id)
        return out

    def _mark_deleted(self, node_id: int, stamp: float) -> None:
        for nid in self._subtree(node_id):
            self.db.execute(
                "UPDATE nodes SET deleted_at=? WHERE id=? AND deleted_at IS NULL", (stamp, nid))

    def _occupant(self, parent_id: int, name: str, stamp: float | None) -> Node | None:
        """parent/name'de verilen damgayla duran kayıt (stamp None = canlı kayıt). Aynı damgayla
        çöpte duranlar klasörle birlikte geri gelir; ad çakışması onlar arasında da önlenir."""
        r = self.db.execute(
            "SELECT * FROM nodes WHERE parent_id=? AND name=? AND deleted_at IS ? "
            "AND state='ready'", (parent_id, name, stamp)).fetchone()
        return Node.from_row(r) if r else None

    def _conflict_name(self, parent_id: int, name: str, uid: str,
                       stamp: float | None = None) -> str:
        for n in (4, 8, len(uid)):
            cand = f"{name} (çakışma {uid[:n]})"
            if self._occupant(parent_id, cand, stamp) is None:
                return cand
        return f"{name} (çakışma {uid} {time.time_ns()})"

    def _revive(self, node_id: int, stamp: float) -> None:
        """Alt ağaçta bu damgayla çöpte olanları geri alır (üstler önce). Canlı aynı adlı kayıt
        varsa geri gelen çakışma adı alır; kardeşler arasında (rev, uid) büyük olan adı tutar,
        sıra her bilgisayarda aynıdır."""
        rows = self.db.execute(
            "WITH RECURSIVE t(id, d) AS (SELECT ?, 0 UNION ALL "
            "SELECT n.id, t.d + 1 FROM nodes n JOIN t ON n.parent_id = t.id) "
            "SELECT n.id, n.parent_id, n.name, n.uid FROM t JOIN nodes n ON n.id = t.id "
            "WHERE n.deleted_at = ? ORDER BY t.d, n.rev < 0 DESC, n.rev DESC, n.uid DESC",
            (node_id, stamp)).fetchall()
        for r in rows:
            if self.child(r["parent_id"], r["name"]) is not None:
                self.db.execute("UPDATE nodes SET name=? WHERE id=?",
                                (self._conflict_name(r["parent_id"], r["name"], r["uid"]), r["id"]))
            self.db.execute("UPDATE nodes SET deleted_at=NULL WHERE id=?", (r["id"],))


class _Tx:
    """İç içe kullanılabilen basit işlem (savepoint) yöneticisi."""

    _depth: dict[int, int] = {}

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def __enter__(self):
        d = _Tx._depth.get(id(self.db), 0)
        self.name = f"sp{d}"
        self.db.execute(f"SAVEPOINT {self.name}")
        _Tx._depth[id(self.db)] = d + 1
        return self

    def __exit__(self, exc_type, exc, tb):
        _Tx._depth[id(self.db)] -= 1
        if exc_type is None:
            self.db.execute(f"RELEASE {self.name}")
        else:
            self.db.execute(f"ROLLBACK TO {self.name}")
            self.db.execute(f"RELEASE {self.name}")
        return False
