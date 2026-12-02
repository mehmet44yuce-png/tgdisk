"""Başka bilgisayardan gelen op'ları yerel dizine uygulama.

Kurallar (spec: "Yapıcı kontrolünden sonra verilen kararlar"):
- Sıra kanal sırasıdır: her op'un konumu `pos`. Bir düğümün yerleşimi (üst klasör, ad,
  çöp damgası) yalnızca daha büyük `pos` ile değişir; gönderilmemiş yerel op'u olan düğüm
  (`rev < 0`) +sonsuz sayılır, uzak op onu ezmez.
- Aynı klasörde aynı adlı iki canlı kayıt: `(rev, uid)` büyük olan adı tutar; kaybeden dosya
  çöpe gider, kaybeden klasör "ad (çakışma xxxx)" olur. Hiçbir şey kaybolmaz.
- Üst klasörü (ya da kendisi) henüz bilinmeyen op bekletilir; gelince uygulanır. 24 saati
  aşan oluşturma op'u ve kaydı burada olan taşıma op'u "Kurtarılanlar" klasörüne bağlanır;
  kaydın kendisi hiç gelmeyen yerleşim op'u atılır. Bozuk bekleyen kayıt yalnızca kendisi atılır.
- Çöpteki klasörün altına gelen kayıt onunla birlikte çöpte sayılır.
- Kalıcı silme kesindir; parçaları silen bilgisayar Telegram'dan siler (burada kuyruğa girmez).

Bu modül dizine doğrudan yazar: eşitleme kutusuna (outbox) hiçbir şey yayımlamaz.
"""

from __future__ import annotations

import base64
import json
import logging
import time

from ..index import ROOT_ID, Index, Node
from .ops import RESCUE_AFTER, RESCUE_NAME, RESCUE_UID

log = logging.getLogger(__name__)

_INF = float("inf")


def apply_op(index: Index, op: dict, pos: int) -> None:
    """Tek bir uzak op'u uygular (tekrar uygulanabilir)."""
    with index.transaction():
        _apply(index, op, pos)


def pending_count(index: Index) -> int:
    return index.db.execute("SELECT COUNT(*) FROM sync_pending").fetchone()[0]


def retry_pending(index: Index, now: float) -> int:
    """Bekleyenleri yeniden dener; RESCUE_AFTER'ı aşanları kurtarır ya da atar.
    Uygulanan + kurtarılan + atılan op sayısını döner."""
    n = 0
    with index.transaction():
        rows = index.db.execute("SELECT * FROM sync_pending ORDER BY pos").fetchall()
        for r in rows:
            if not index.db.execute("SELECT 1 FROM sync_pending WHERE id=?", (r["id"],)).fetchone():
                continue                        # bu turda başka bir op uyandırdı
            op = json.loads(r["body"])
            if index.node_by_uid(r["wait_uid"]) is not None:
                index.db.execute("DELETE FROM sync_pending WHERE id=?", (r["id"],))
                _apply_isolated(index, op, r["pos"])
                n += 1
            elif now - r["added"] > RESCUE_AFTER:
                index.db.execute("DELETE FROM sync_pending WHERE id=?", (r["id"],))
                if _rescuable(index, op, r["wait_uid"]):
                    if _apply_isolated(index, dict(op, parent=RESCUE_UID), r["pos"], rescue=True):
                        log.warning("Üst klasörü gelmeyen kayıt kurtarıldı: %s", op.get("name"))
                else:
                    log.warning("Kaydı hiç gelmeyen değişiklik atıldı (%s)", op.get("op"))
                n += 1
    return n


def _rescuable(index: Index, op: dict, wait_uid: str) -> bool:
    """Yalnızca üst klasörü beklenen kayıt kurtarılır: oluşturma ya da (kaydı burada olan)
    taşıma. Kalıcı silinmiş klasöre taşınan dosya kaybolmasın (spec, karar 5)."""
    if wait_uid != op.get("parent"):
        return False
    if op.get("op") in ("mkdir", "file"):
        return True
    return op.get("op") == "place" and index.node_by_uid(op.get("uid")) is not None


def _apply_isolated(index: Index, op: dict, pos: int, rescue: bool = False) -> bool:
    """Bekleyen bir kaydı kendi işlemi içinde uygular; bozuksa yalnızca o kayıt atılır
    (uyandıran kaydın ya da diğer bekleyenlerin uygulanması geri alınmaz)."""
    try:
        with index.transaction():
            if rescue:
                _rescue_folder(index)
            _apply(index, op, pos)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("Uygulanamayan bekleyen eşitleme kaydı atıldı (%s): %s", op.get("op"), e)
        return False


# ------------------------------------------------------------------ uygulama

def _apply(index: Index, op: dict, pos: int) -> None:
    kind = op.get("op")
    if kind in ("mkdir", "file"):
        _create(index, op, pos)
    elif kind == "place":
        _place(index, op, pos)
    elif kind == "purge":
        _purge(index, op)
    else:
        log.warning("Bilinmeyen eşitleme kaydı atlandı: %r", kind)


def _create(index: Index, op: dict, pos: int) -> None:
    uid = op["uid"]
    if index.node_by_uid(uid) is not None:
        return                                   # zaten var (tekrar ya da anlık görüntüden)
    parent = index.node_by_uid(op["parent"])
    if parent is None:
        _wait(index, op, pos, op["parent"])
        return
    if not parent.is_dir:
        log.warning("Üst kayıt klasör değil, atlandı: %s", op.get("name"))
        return
    is_dir = op["op"] == "mkdir"
    # çöpteki klasöre gelen onunla çöpte (_make_room üst klasörün damgasını döner)
    name, deleted = _make_room(index, parent, op["name"], pos, uid, is_dir, op["ts"], None)
    if is_dir:
        cur = index.db.execute(
            "INSERT INTO nodes(uid, parent_id, name, is_dir, mtime, ctime, deleted_at, rev) "
            "VALUES (?,?,?,1,?,?,?,?)",
            (uid, parent.id, name, op["mtime"], op["ctime"], deleted, pos))
    else:
        cur = index.db.execute(
            "INSERT INTO nodes(uid, parent_id, name, is_dir, size, mtime, ctime, sha256, file_key, "
            "blocks_per_part, state, deleted_at, rev) VALUES (?,?,?,0,?,?,?,?,?,?,'ready',?,?)",
            (uid, parent.id, name, op["size"], op["mtime"], op["ctime"], op["sha256"],
             base64.b64decode(op["fk"]), op["bpp"], deleted, pos))
        index.db.executemany(
            "INSERT INTO parts(node_id, idx, msg_id, plain_size, cipher_size) VALUES (?,?,?,?,?)",
            [(cur.lastrowid, i, m, p, c) for i, m, p, c in op["parts"]])
    _wake(index, uid)


def _place(index: Index, op: dict, pos: int) -> None:
    n = index.node_by_uid(op["uid"])
    if n is None:
        _wait(index, op, pos, op["uid"])
        return
    if n.id == ROOT_ID or n.rev < 0 or pos <= n.rev:
        return                                   # eski op ya da gönderilmemiş yerel değişiklik
    newp = index.node_by_uid(op["parent"])
    if newp is None:
        _wait(index, op, pos, op["parent"])
        return
    if not newp.is_dir or _is_inside(index, newp.id, n.id):
        log.warning("Geçersiz taşıma atlandı: %s", op.get("name"))
        return
    target = op["del"]
    name = op["name"]
    if target is None or target == newp.deleted_at:
        # canlı ya da çöpteki klasörle birlikte duracak: aynı damgalı kardeşle ad çakışmasın
        name, target = _make_room(index, newp, name, pos, n.uid, n.is_dir, op["ts"], n.id)
    cur = n.deleted_at
    if target is not None:
        if cur is None:
            index._mark_deleted(n.id, target)
        elif cur != target:
            _restamp(index, n.id, cur, target)
    index.db.execute("UPDATE nodes SET parent_id=?, name=?, rev=? WHERE id=?",
                     (newp.id, name, pos, n.id))
    if target is None and cur is not None:
        _restamp(index, n.id, cur, None)


def _purge(index: Index, op: dict) -> None:
    nodes = [n for n in (index.node_by_uid(u) for u in op["uids"]) if n is not None]
    ids = {n.id for n in nodes}
    for n in sorted(nodes, key=lambda x: -len(index._ancestors(x.id))):   # önce çocuklar
        if n.id == ROOT_ID:
            continue
        others = index.db.execute("SELECT id FROM nodes WHERE parent_id=?", (n.id,)).fetchall()
        for r in others:
            if r["id"] not in ids:               # silen bilgisayarın bilmediği kayıt: kurtar
                _rescue_node(index, r["id"])
        index.db.execute("DELETE FROM nodes WHERE id=?", (n.id,))


# ------------------------------------------------------------------ ad çakışması

def _key(n: Node) -> tuple:
    return (_INF if n.rev < 0 else n.rev, n.uid)


def _make_room(index: Index, parent: Node, name: str, pos: int, uid: str, is_dir: bool,
               ts: float, self_id: int | None) -> tuple[str, float | None]:
    """Gelen kaydı (pos, uid) parent/name'e yerleştirmeden önce çakışmayı çözer. Üst klasör
    çöpteyse gelen onunla aynı damgayı alır; o damgayla orada duran kardeş (klasörle birlikte
    geri gelecek olan) aynı kurala tabidir, yoksa geri almada iki kayıt aynı adı ister.
    Dönüş: gelenin kullanacağı ad ve çöp damgası (canlıysa None)."""
    stamp = parent.deleted_at
    occ = index._occupant(parent.id, name, stamp)
    if occ is None or occ.id == self_id:
        return name, stamp
    if (pos, uid) > _key(occ):
        if occ.is_dir:
            index.db.execute("UPDATE nodes SET name=? WHERE id=?",
                             (index._conflict_name(parent.id, name, occ.uid, stamp), occ.id))
        elif stamp is None:
            index._mark_deleted(occ.id, ts)
        else:
            _restamp(index, occ.id, stamp, ts)
        return name, stamp
    if is_dir:
        return index._conflict_name(parent.id, name, uid, stamp), stamp
    return name, ts


def _restamp(index: Index, node_id: int, old: float, new: float | None) -> None:
    """Düğümle aynı damgayla çöpe gitmiş alt ağacın damgasını değiştirir (None = geri al)."""
    if new is None:
        index._revive(node_id, old)
        return
    for nid in index._subtree(node_id):
        index.db.execute("UPDATE nodes SET deleted_at=? WHERE id=? AND deleted_at=?",
                         (new, nid, old))


def _is_inside(index: Index, node_id: int, ancestor_id: int) -> bool:
    """node_id, ancestor_id'nin kendisi ya da altında mı?"""
    return node_id == ancestor_id or ancestor_id in index._ancestors(node_id)


# ------------------------------------------------------------------ bekleme, kurtarma

def _wait(index: Index, op: dict, pos: int, wait_uid: str) -> None:
    for r in index.db.execute("SELECT body FROM sync_pending WHERE wait_uid=?", (wait_uid,)):
        if json.loads(r["body"]).get("id") == op.get("id"):
            return                               # aynı op zaten bekliyor
    index.db.execute(
        "INSERT INTO sync_pending(pos, wait_uid, body, added) VALUES (?,?,?,?)",
        (pos, wait_uid, json.dumps(op, ensure_ascii=False), time.time()))


def _wake(index: Index, uid: str) -> None:
    rows = index.db.execute(
        "SELECT id, pos, body FROM sync_pending WHERE wait_uid=? ORDER BY pos", (uid,)).fetchall()
    index.db.executemany("DELETE FROM sync_pending WHERE id=?", [(r["id"],) for r in rows])
    for r in rows:
        _apply_isolated(index, json.loads(r["body"]), r["pos"])


def _free_name(index: Index, parent_id: int, name: str) -> str:
    cand, i = name, 2
    while index.child(parent_id, cand) is not None:
        cand, i = f"{name} ({i})", i + 1
    return cand


def _rescue_folder(index: Index) -> Node:
    n = index.node_by_uid(RESCUE_UID)
    if n is not None:
        return n
    now = time.time()
    cur = index.db.execute(
        "INSERT INTO nodes(uid, parent_id, name, is_dir, mtime, ctime, rev) VALUES (?,?,?,1,?,?,0)",
        (RESCUE_UID, ROOT_ID, _free_name(index, ROOT_ID, RESCUE_NAME), now, now))
    return index.node(cur.lastrowid)


def _rescue_node(index: Index, node_id: int) -> None:
    folder = _rescue_folder(index)
    n = index.node(node_id)
    index.db.execute("UPDATE nodes SET parent_id=?, name=? WHERE id=?",
                     (folder.id, _free_name(index, folder.id, n.name), n.id))
    if n.deleted_at is not None:
        _restamp(index, n.id, n.deleted_at, None)
