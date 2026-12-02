"""Uzak op'ları uygulama: sıra, bekleme, çakışma, çöp, kalıcı silme, kurtarma."""

import time

import pytest

from tgdisk.index import Index
from tgdisk.sync.apply import apply_op, pending_count, retry_pending
from tgdisk.sync.ops import POS_MUL, RESCUE_AFTER, RESCUE_NAME
from sync_helpers import (dump, live_paths, op_file, op_mkdir, op_place, op_purge,
                          trashed_paths)


@pytest.fixture
def idx(tmp_path):
    i = Index(tmp_path / "i.db")
    i.set_meta("sync_device", "dev-a")
    yield i
    i.close()


def P(n: int) -> int:
    """n'inci kanal konumu."""
    return n * POS_MUL


def test_mkdir_then_file_creates_tree(idx):
    apply_op(idx, op_mkdir("d1", "root", "Belgeler"), P(1))
    apply_op(idx, op_file("f1", "d1", "a.txt", sha="s1", size=3), P(2))
    assert live_paths(idx) == {"/Belgeler", "/Belgeler/a.txt"}
    f = idx.resolve("/Belgeler/a.txt")
    assert f.rev == P(2) and f.sha256 == "s1" and f.size == 3 and f.blocks_per_part == 4
    assert [p.msg_id for p in idx.parts(f.id)] == [99]
    assert idx.unsent_count() == 0                   # uzak değişiklik geri yayımlanmaz


def test_file_before_parent_waits_then_applies(idx):
    apply_op(idx, op_file("f1", "d1", "a.txt"), P(2))
    assert pending_count(idx) == 1 and live_paths(idx) == set()
    apply_op(idx, op_mkdir("d1", "root", "B"), P(1))
    assert live_paths(idx) == {"/B", "/B/a.txt"}
    assert pending_count(idx) == 0


def test_replay_is_idempotent(idx):
    ops = [(op_mkdir("d1", "root", "B"), P(1)), (op_file("f1", "d1", "a"), P(2)),
           (op_place("f1", "root", "b"), P(3)), (op_place("d1", "root", "B", deleted=5.0), P(4))]
    for op, pos in ops:
        apply_op(idx, op, pos)
    first = dump(idx)
    for op, pos in ops:
        apply_op(idx, op, pos)
    assert dump(idx) == first
    assert pending_count(idx) == 0


def test_place_older_pos_ignored(idx):
    apply_op(idx, op_mkdir("d1", "root", "A"), P(1))
    apply_op(idx, op_place("d1", "root", "C"), P(5))
    apply_op(idx, op_place("d1", "root", "B"), P(3))
    assert live_paths(idx) == {"/C"}


def test_place_skipped_when_local_pending(idx):
    local = idx.mkdir(1, "yerel")                    # yayımlandı, gönderilmedi: rev < 0
    assert local.rev < 0
    apply_op(idx, op_place(local.uid, "root", "uzak"), P(9))
    assert live_paths(idx) == {"/yerel"}


def test_name_conflict_file_loser_trashed(idx):
    apply_op(idx, op_file("f1", "root", "x.txt", sha="eski"), P(1))
    apply_op(idx, op_file("f2", "root", "x.txt", sha="yeni"), P(2))
    assert idx.resolve("/x.txt").sha256 == "yeni"
    old = idx.node_by_uid("f1")
    assert old.deleted_at is not None and old.name == "x.txt"


def test_name_conflict_with_local_pending_incoming_loses(idx):
    mine = idx.mkdir(1, "x")                          # gönderilmemiş yerel klasör kazanır
    apply_op(idx, op_mkdir("abcd1234", "root", "x"), P(3))
    assert idx.resolve("/x").uid == mine.uid
    assert idx.node_by_uid("abcd1234").name == "x (çakışma abcd)"


def test_name_conflict_folder_loser_renamed(idx):
    apply_op(idx, op_mkdir("abcd9999", "root", "x"), P(1))
    apply_op(idx, op_file("f1", "abcd9999", "icerik"), P(2))
    apply_op(idx, op_mkdir("ffff0000", "root", "x"), P(3))
    assert live_paths(idx) == {"/x", "/x (çakışma abcd)", "/x (çakışma abcd)/icerik"}
    assert idx.resolve("/x").uid == "ffff0000"


def test_create_under_trashed_parent_joins_trash(idx):
    apply_op(idx, op_mkdir("d1", "root", "K"), P(1))
    apply_op(idx, op_place("d1", "root", "K", deleted=1234.5), P(2))
    apply_op(idx, op_file("f1", "d1", "yeni.txt"), P(3))
    assert idx.node_by_uid("f1").deleted_at == 1234.5
    assert trashed_paths(idx) == {"/K", "/K/yeni.txt"}
    apply_op(idx, op_place("d1", "root", "K", deleted=None), P(4))
    assert live_paths(idx) == {"/K", "/K/yeni.txt"}


def test_place_into_trashed_folder_joins_trash(idx):
    apply_op(idx, op_mkdir("d1", "root", "K"), P(1))
    apply_op(idx, op_file("f1", "root", "a"), P(2))
    apply_op(idx, op_place("d1", "root", "K", deleted=77.0), P(3))
    apply_op(idx, op_place("f1", "d1", "a"), P(4))   # çöpü görmeden içine taşıdı
    assert idx.node_by_uid("f1").deleted_at == 77.0
    apply_op(idx, op_place("d1", "root", "K"), P(5))
    assert live_paths(idx) == {"/K", "/K/a"}


def test_trash_then_restore_folder_keeps_separately_trashed_child(idx):
    apply_op(idx, op_mkdir("d1", "root", "K"), P(1))
    apply_op(idx, op_file("f1", "d1", "a"), P(2))
    apply_op(idx, op_file("f2", "d1", "b"), P(3))
    apply_op(idx, op_place("f1", "d1", "a", deleted=10.0), P(4))
    apply_op(idx, op_place("d1", "root", "K", deleted=20.0), P(5))
    apply_op(idx, op_place("d1", "root", "K"), P(6))
    assert live_paths(idx) == {"/K", "/K/b"}
    assert idx.node_by_uid("f1").deleted_at == 10.0


def test_purge_removes_and_does_not_queue_orphans(idx):
    apply_op(idx, op_mkdir("d1", "root", "K"), P(1))
    apply_op(idx, op_file("f1", "d1", "a"), P(2))
    apply_op(idx, op_place("d1", "root", "K", deleted=5.0), P(3))
    apply_op(idx, op_purge("f1", "d1"), P(4))
    assert dump(idx) == set()
    assert idx.orphans(now=time.time() + 10 ** 9) == []
    apply_op(idx, op_place("d1", "root", "K"), P(5))   # silinmişi geri alma: bekler, uygulanmaz
    assert dump(idx) == set()


def test_purge_keeps_child_added_elsewhere(idx):
    apply_op(idx, op_mkdir("d1", "root", "K"), P(1))
    apply_op(idx, op_file("f1", "d1", "a"), P(2))
    apply_op(idx, op_file("f2", "d1", "sonradan"), P(3))
    apply_op(idx, op_purge("f1", "d1"), P(4))          # f2'yi bilmeyen bilgisayarın silmesi
    assert live_paths(idx) == {f"/{RESCUE_NAME}", f"/{RESCUE_NAME}/sonradan"}


def test_rescue_after_24h(idx):
    apply_op(idx, op_file("f1", "hic-gelmeyen", "yetim.txt"), P(1))
    apply_op(idx, op_place("bilinmeyen", "root", "z"), P(2))
    assert pending_count(idx) == 2
    assert retry_pending(idx, time.time()) == 0
    assert retry_pending(idx, time.time() + RESCUE_AFTER + 1) == 2
    assert live_paths(idx) == {f"/{RESCUE_NAME}", f"/{RESCUE_NAME}/yetim.txt"}
    assert pending_count(idx) == 0


def test_move_into_own_subtree_skipped(idx):
    apply_op(idx, op_mkdir("d1", "root", "A"), P(1))
    apply_op(idx, op_mkdir("d2", "d1", "B"), P(2))
    apply_op(idx, op_place("d1", "d2", "A"), P(3))
    assert live_paths(idx) == {"/A", "/A/B"}
