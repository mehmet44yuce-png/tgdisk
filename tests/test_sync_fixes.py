"""Bağımsız gözden geçirmede bulunan durumlar (her biri önce kırmızı görüldü)."""

import asyncio
import time

import pytest

from tgdisk import crypto
from tgdisk.app import App, write_vault
from tgdisk.backends.local import LocalBackend
from tgdisk.config import Config, Paths, save_config
from tgdisk.sync import apply as sapply
from tgdisk.sync import ops as sops
from tgdisk.sync.ops import encode_journal
from sync_helpers import converge, dump, live_paths, make_pc, op_mkdir, trashed_paths


@pytest.fixture
def pcs(tmp_path, master):
    store = tmp_path / "kanal"
    a = make_pc(tmp_path, "a", store, master)
    b = make_pc(tmp_path, "b", store, master)
    yield a, b
    a.index.close()
    b.index.close()


async def _put(pc, tmp_path, remote, data):
    src = tmp_path / f"src-{pc.name}"
    src.write_bytes(data)
    return await pc.disk.put(src, remote)


# ---------------------------------------------- 1: anlık görüntü bekliyorken Telegram'ı yormama

async def test_due_snapshot_with_pending_does_not_poll_every_tick(pcs, monkeypatch):
    a, _b = pcs
    monkeypatch.setattr(sops, "TICK", 0.01)
    a.index.set_meta("sync_ops_since_snap", "1000")
    a.index.set_meta("sync_last_snapshot", "1")
    sapply.apply_op(a.index, {"op": "place", "id": "q", "dev": "dev-zz", "ts": time.time(),
                              "uid": "gelmeyen", "parent": "root", "name": "n", "del": None}, 5)
    calls = {"n": 0}
    real = a.backend.list_after

    async def counting(after):
        calls["n"] += 1
        return await real(after)

    monkeypatch.setattr(a.backend, "list_after", counting)
    stop = asyncio.Event()
    task = asyncio.create_task(a.sync.run_forever(stop))
    await asyncio.sleep(1.0)
    stop.set()
    await task
    assert calls["n"] <= 2                     # yalnızca yoklama aralığında (30 sn) bir kez


# ---------------------------------------------- 2: beklenmeyen eşitleme hatası T:'yi açılmaz yapmasın

async def test_open_survives_unexpected_sync_error(tmp_path, monkeypatch):
    store = tmp_path / "kanal"
    vault, master, _r = crypto.create_vault("p")
    paths = Paths(tmp_path / "a")
    write_vault(paths, vault)
    save_config(paths, Config(backend="local", local_store=str(store), blocks_per_part=4))
    await (await App.open(paths, master=master, say=lambda m: None)).close()

    async def broken(self, after_id):
        raise ConnectionResetError("bağlantı koptu")

    monkeypatch.setattr(LocalBackend, "list_after", broken)
    app = await App.open(paths, master=master, say=lambda m: None)
    try:
        assert "bağlantı koptu" in app.sync_warning
    finally:
        await app.close()


async def test_open_does_not_wait_hours_for_telegram(tmp_path, monkeypatch):
    """Telegram cezası (flood wait) açılıştaki eşitlemeyi saatlerce bekletirse T: yine açılır."""
    from tgdisk import app as app_mod
    from tgdisk.sync.engine import Sync
    store = tmp_path / "kanal"
    vault, master, _r = crypto.create_vault("p")
    paths = Paths(tmp_path / "a")
    write_vault(paths, vault)
    save_config(paths, Config(backend="local", local_store=str(store), blocks_per_part=4))

    async def stuck(self):
        await asyncio.sleep(3600)

    monkeypatch.setattr(Sync, "start", stuck)
    monkeypatch.setattr(app_mod, "SYNC_START_TIMEOUT", 0.2)
    app = await asyncio.wait_for(App.open(paths, master=master, say=lambda m: None), 5)
    try:
        assert app.sync_warning
    finally:
        await app.close()


# ---------------------------------------------- 3: çöpteki klasörde aynı adlı iki dosya

async def test_same_name_inside_trashed_folder_restores_on_both(pcs, tmp_path):
    a, b = pcs
    f = await a.disk.mkdir("/F")
    await converge(a, b)
    await _put(a, tmp_path, "/F/a", b"A'dan")
    await a.disk.rm("/F", recursive=True)
    await _put(b, tmp_path, "/F/a", b"B'den")
    await b.sync.push()                         # kanalda B önce
    await a.sync.pull()
    await a.sync.push()
    await converge(a, b)
    assert dump(a.index) == dump(b.index)
    await a.disk.restore(a.index.node_by_uid(f.uid).id)    # hata vermemeli
    await converge(a, b)
    assert live_paths(a.index) == live_paths(b.index) == {"/F", "/F/a"}
    assert dump(a.index) == dump(b.index)


def test_revive_renames_colliding_child_instead_of_failing(tmp_path):
    from tgdisk.index import Index
    from tgdisk.sync.apply import apply_op
    from sync_helpers import op_file, op_place
    idx = Index(tmp_path / "i.db")
    idx.set_meta("sync_device", "dev-a")
    P = sops.POS_MUL
    apply_op(idx, op_mkdir("d1", "root", "F"), 1 * P)
    apply_op(idx, op_file("f1", "d1", "a"), 2 * P)
    apply_op(idx, op_place("d1", "root", "F", deleted=50.0), 3 * P)
    # Tutarsız durum (eski sürüm / yarış): aynı damgayla çöpte aynı adlı ikinci dosya
    apply_op(idx, op_file("f2", "d1", "b"), 4 * P)
    idx.db.execute("UPDATE nodes SET name='a' WHERE uid='f2'")
    apply_op(idx, op_place("d1", "root", "F"), 5 * P)          # geri al: çökmemeli
    assert idx.node_by_uid("d1").deleted_at is None
    names = {idx.node_by_uid(u).name for u in ("f1", "f2")}
    assert "a" in names and any(n.startswith("a (çakışma") for n in names)
    idx.close()


# ---------------------------------------------- 4: --home ile katılma gerçek T: açılışını değiştirmesin

def test_join_with_custom_home_does_not_touch_autostart(tmp_path, master, monkeypatch, capsys):
    from tgdisk import cli, joinflow
    store = tmp_path / "kanal"
    vault, m, _r = crypto.create_vault("parola-x")
    pa = Paths(tmp_path / "a")
    write_vault(pa, vault)
    save_config(pa, Config(backend="local", local_store=str(store), blocks_per_part=4))
    asyncio.run(_open_close(pa, m))
    called = []

    def fake_autostart(paths, start_now):
        called.append(paths.home)
        return "on"

    monkeypatch.setattr(joinflow, "enable_autostart", fake_autostart)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "parola-x")
    monkeypatch.setattr("builtins.input", lambda prompt="": "e")
    monkeypatch.setattr(joinflow, "save_remembered", lambda *a, **k: None)
    monkeypatch.setattr(cli.sys, "platform", "win32")
    cli.main(["--home", str(tmp_path / "b"), "join", "--backend", "local", "--store", str(store)])
    assert called == []
    assert "Katılma tamam" in capsys.readouterr().out


async def _open_close(paths, master):
    await (await App.open(paths, master=master, say=lambda m: None)).close()


# ---------------------------------------------- 5: bozuk bekleyen kayıt / bozuk op eşitlemeyi durdurmasın

def test_bad_pending_child_does_not_break_parent_create(tmp_path):
    from tgdisk.index import Index
    idx = Index(tmp_path / "i.db")
    idx.set_meta("sync_device", "dev-a")
    bad = {"op": "file", "id": "x1", "dev": "dev-zz", "ts": time.time(), "uid": "u1",
           "parent": "p1", "name": "n"}                       # eksik alanlı
    sapply.apply_op(idx, bad, 5)
    sapply.apply_op(idx, op_mkdir("p1", "root", "P"), 6)       # çökmemeli
    assert idx.node_by_uid("p1") is not None
    assert sapply.pending_count(idx) == 0
    sapply.apply_op(idx, dict(bad, id="x2", parent="p2"), 7)   # gelmeyen üst klasörü bekler
    assert sapply.pending_count(idx) == 1
    idx.db.execute("UPDATE sync_pending SET added=0")
    sapply.retry_pending(idx, time.time())                     # bozuk kayıt atılır, hata yok
    assert sapply.pending_count(idx) == 0
    idx.close()


async def test_non_dict_op_in_journal_does_not_stop_sync(pcs, tmp_path, master):
    a, b = pcs
    blob = encode_journal(master, "dev-x", ["çöp", dict(op_mkdir("d9", "root", "Gecerli"), dev="dev-x")])
    p = tmp_path / "j"
    p.write_bytes(blob)
    await a.backend.upload(p, "00112233aabbccdd.dat")
    await b.sync.pull()
    assert live_paths(b.index) == {"/Gecerli"}
    await a.disk.mkdir("/sonra")
    await a.sync.push()
    await b.sync.pull()
    assert "/sonra" in live_paths(b.index)


# ---------------------------------------------- 6: kalıcı silinen klasöre taşınan kayıt kurtarılsın

async def test_move_into_purged_folder_is_rescued_on_both(pcs, tmp_path):
    a, b = pcs
    await a.disk.mkdir("/F")
    await _put(a, tmp_path, "/y", b"yy")
    await converge(a, b)
    await a.disk.rm("/F", recursive=True)
    await a.disk.empty_trash()
    await b.disk.mv("/y", "/F/y")                              # B çöpü henüz görmedi
    await a.sync.push()
    await b.sync.pull()
    await b.sync.push()
    await converge(a, b)
    later = time.time() + sops.RESCUE_AFTER + 10
    sapply.retry_pending(a.index, later)
    sapply.retry_pending(b.index, later)
    assert live_paths(a.index) == live_paths(b.index)
    assert f"/{sops.RESCUE_NAME}/y" in live_paths(a.index)
