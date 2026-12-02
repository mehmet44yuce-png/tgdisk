"""İki "bilgisayar" aynı kanal üzerinde: gönderme, alma, yakınsama."""

import hashlib

import pytest

from tgdisk.backends.base import BackendError
from tgdisk.sync.ops import decode_journal
from sync_helpers import converge, dump, live_paths, make_pc, trashed_paths


@pytest.fixture
def pcs(tmp_path, master):
    store = tmp_path / "kanal"
    a = make_pc(tmp_path, "a", store, master)
    b = make_pc(tmp_path, "b", store, master)
    yield a, b
    a.index.close()
    b.index.close()


async def _put(pc, tmp_path, remote: str, data: bytes):
    src = tmp_path / f"src-{pc.name}"
    src.write_bytes(data)
    return await pc.disk.put(src, remote)


async def test_different_files_converge(pcs, tmp_path):
    a, b = pcs
    await a.disk.mkdir("/Belgeler")
    await _put(a, tmp_path, "/Belgeler/a.txt", b"A" * 5_000_000)
    await _put(b, tmp_path, "/b.txt", b"bee")
    await converge(a, b)
    assert dump(a.index) == dump(b.index)
    assert live_paths(b.index) == {"/Belgeler", "/Belgeler/a.txt", "/b.txt"}
    node = b.disk.stat("/Belgeler/a.txt")                     # diğerinin parçalarını okuyabilir
    assert await b.disk.read(node, 4_999_990, 100) == b"A" * 10


async def test_same_name_both_sides_same_winner(pcs, tmp_path):
    a, b = pcs
    await _put(a, tmp_path, "/x.txt", b"A versiyonu")
    await _put(b, tmp_path, "/x.txt", b"B versiyonu")
    await a.sync.push()
    await b.sync.push()                                        # kanalda B sonra
    await converge(a, b)
    assert dump(a.index) == dump(b.index)
    sha_b = hashlib.sha256(b"B versiyonu").hexdigest()
    sha_a = hashlib.sha256(b"A versiyonu").hexdigest()
    assert a.disk.stat("/x.txt").sha256 == sha_b
    assert {(p, h) for p, _d, _s, h, t in dump(a.index) if t} == {("/x.txt", sha_a)}


async def test_local_pending_vs_remote_place(pcs, tmp_path):
    a, b = pcs
    await _put(a, tmp_path, "/x", b"1")
    await converge(a, b)
    await a.disk.mv("/x", "/y")                                # A: gönderilmedi
    await b.disk.rm("/x")                                      # B: çöpe
    await b.sync.push()
    await a.sync.pull()
    assert live_paths(a.index) == {"/y"}                       # bekleyen yerel değişiklik ezilmez
    await a.sync.push()                                        # kanalda A'nınki sonra: kazanır
    await converge(a, b)
    assert dump(a.index) == dump(b.index)
    assert live_paths(b.index) == {"/y"}


async def test_trash_folder_vs_add_inside(pcs, tmp_path):
    a, b = pcs
    k = await a.disk.mkdir("/K")
    await converge(a, b)
    await a.disk.rm("/K", recursive=True)
    await _put(b, tmp_path, "/K/yeni.txt", b"icerik")
    await b.sync.push()
    await a.sync.push()
    await converge(a, b)
    assert dump(a.index) == dump(b.index)
    assert trashed_paths(a.index) == {"/K", "/K/yeni.txt"}     # kaybolmadı, klasörle çöpte
    await a.disk.restore(a.index.node_by_uid(k.uid).id)
    await converge(a, b)
    assert live_paths(b.index) == {"/K", "/K/yeni.txt"}
    assert dump(a.index) == dump(b.index)


async def test_duplicate_journal_after_crash(pcs, tmp_path, monkeypatch):
    a, b = pcs
    await _put(a, tmp_path, "/x", b"1")
    await converge(a, b)
    await a.disk.mv("/x", "/y")
    real = a.index.mark_sent
    calls = {"n": 0}

    def crash_once(items):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("çöktü")
        return real(items)

    monkeypatch.setattr(a.index, "mark_sent", crash_once)
    with pytest.raises(RuntimeError):
        await a.sync.push()                                    # belge gitti, işaretlenemedi
    await b.sync.pull()
    assert live_paths(b.index) == {"/y"}
    await b.disk.mv("/y", "/z")
    await b.sync.push()
    assert await a.sync.push() == 1                            # aynı op ikinci kez gider
    await converge(a, b)
    assert live_paths(a.index) == {"/z"}
    assert dump(a.index) == dump(b.index)


async def test_push_failure_keeps_ops(pcs, monkeypatch):
    a, b = pcs
    real = a.backend.upload
    calls = {"n": 0}

    async def fail_once(*args, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise BackendError("ağ yok")
        return await real(*args, **kw)

    monkeypatch.setattr(a.backend, "upload", fail_once)
    await a.disk.mkdir("/k")
    with pytest.raises(BackendError):
        await a.sync.push()
    assert a.index.unsent_count() == 1
    assert await a.sync.push() == 1
    await b.sync.pull()
    assert live_paths(b.index) == {"/k"}


async def test_undecryptable_doc_is_skipped(pcs, tmp_path):
    a, b = pcs
    junk = tmp_path / "junk"
    junk.write_bytes(b"\x00" * 64)
    await a.backend.upload(junk, "0123456789abcdef.dat")
    await a.disk.mkdir("/k")
    await a.sync.push()
    assert await b.sync.pull() == 1
    assert live_paths(b.index) == {"/k"}
    assert any("atlandı" in m for m in b.said)


async def _rich_tree(pc, tmp_path):
    await pc.disk.mkdir("/D")
    await _put(pc, tmp_path, "/D/f.bin", b"Z" * 5_000_000)
    await pc.disk.mkdir("/D/alt")
    await _put(pc, tmp_path, "/t.txt", b"cop")
    await pc.disk.rm("/t.txt")
    await _put(pc, tmp_path, "/v.txt", b"1")
    await _put(pc, tmp_path, "/v.txt", b"22")            # eski sürüm çöpte


async def test_join_from_snapshot_matches(pcs, tmp_path, master):
    a, _b = pcs
    await _rich_tree(a, tmp_path)
    assert await a.sync.snapshot() is not None
    await a.disk.mkdir("/sonradan")
    await a.sync.push()
    c = make_pc(tmp_path, "c", tmp_path / "kanal", master)
    await c.sync.bootstrap()
    assert dump(c.index) == dump(a.index)
    assert "/sonradan" in live_paths(c.index)
    assert await c.disk.read(c.disk.stat("/D/f.bin"), 4_999_998, 2) == b"ZZ"
    c.index.close()


async def test_snapshot_refused_when_not_settled(pcs, tmp_path, monkeypatch):
    a, _b = pcs
    from sync_helpers import op_file
    from tgdisk.sync.apply import apply_op
    apply_op(a.index, op_file("f1", "gelmeyen-klasor", "x"), 5_000_000)
    assert await a.sync.snapshot() is None                     # bekleyen uzak kayıt var
    a.index.db.execute("DELETE FROM sync_pending")

    async def no_push():
        return 0
    monkeypatch.setattr(a.sync, "push", no_push)
    await a.disk.mkdir("/k")
    assert await a.sync.snapshot() is None                     # gönderilmemiş yerel değişiklik var
    assert await a.backend.latest_doc(".pak") is None


async def test_bootstrap_without_snapshot_raises(pcs):
    from tgdisk.sync.engine import SyncError
    a, _b = pcs
    with pytest.raises(SyncError):
        await a.sync.bootstrap()


async def test_bootstrap_refuses_non_empty_index(pcs, tmp_path):
    from tgdisk.sync.engine import SyncError
    a, b = pcs
    await a.disk.mkdir("/x")
    await a.sync.snapshot()
    await b.disk.mkdir("/benim")
    with pytest.raises(SyncError):
        await b.sync.bootstrap()


async def test_snapshot_replay_overlap_is_harmless(pcs, tmp_path, master):
    a, _b = pcs
    await _rich_tree(a, tmp_path)
    await a.sync.push()
    await a.sync.snapshot()
    c = make_pc(tmp_path, "c", tmp_path / "kanal", master)
    await c.sync.bootstrap()
    before = dump(c.index)
    c.index.set_meta("sync_last_msg", "0")                     # tüm günlüğü baştan yeniden uygula
    await c.sync.pull()
    assert dump(c.index) == before
    c.index.db.execute("DELETE FROM sync_seen")                # tekrar koruması olmadan da
    c.index.set_meta("sync_last_msg", "0")
    assert await c.sync.pull() > 0
    assert dump(c.index) == before
    c.index.close()


@pytest.fixture
def fast_loop(monkeypatch):
    from tgdisk.sync import ops
    monkeypatch.setattr(ops, "PUSH_DEBOUNCE", 0.05)
    monkeypatch.setattr(ops, "PULL_INTERVAL", 0.05)
    monkeypatch.setattr(ops, "TICK", 0.02)
    monkeypatch.setattr(ops, "BACKOFF_MIN", 0.05)
    monkeypatch.setattr(ops, "BACKOFF_MAX", 0.1)


async def _until(cond, timeout=5.0):
    import asyncio
    t = 0.0
    while not cond():
        await asyncio.sleep(0.02)
        t += 0.02
        if t > timeout:
            raise AssertionError("koşul zamanında sağlanmadı")


async def test_run_forever_pushes_and_pulls(pcs, tmp_path, fast_loop):
    import asyncio
    a, b = pcs
    stop = asyncio.Event()
    flushed = []

    async def flush():
        flushed.append(1)
    tasks = [asyncio.create_task(a.sync.run_forever(stop, flush)),
             asyncio.create_task(b.sync.run_forever(stop))]
    await _put(a, tmp_path, "/canli.txt", b"merhaba")
    await _until(lambda: "/canli.txt" in live_paths(b.index))
    await b.disk.mkdir("/geri")
    await _until(lambda: "/geri" in live_paths(a.index))
    assert a.sync.status()["sync_last"] is not None
    stop.set()
    await asyncio.wait_for(asyncio.gather(*tasks), 5)
    st = a.sync.status()
    assert st["sync_unsent"] == 0 and st["sync_waiting"] == 0 and st["sync_error"] is None


async def test_run_forever_final_push_on_stop(pcs, monkeypatch):
    import asyncio
    from tgdisk.sync import ops
    monkeypatch.setattr(ops, "PUSH_DEBOUNCE", 3600)             # normalde göndermezdi
    monkeypatch.setattr(ops, "TICK", 0.02)
    a, b = pcs
    stop = asyncio.Event()
    task = asyncio.create_task(a.sync.run_forever(stop))
    await a.disk.mkdir("/son")
    await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 5)
    assert a.index.unsent_count() == 0
    await b.sync.pull()
    assert live_paths(b.index) == {"/son"}


async def test_run_forever_survives_errors(pcs, fast_loop, monkeypatch):
    import asyncio
    a, b = pcs
    real = a.backend.list_after
    calls = {"n": 0}

    async def flaky(after_id):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise BackendError("ağ yok")
        return await real(after_id)

    monkeypatch.setattr(a.backend, "list_after", flaky)
    stop = asyncio.Event()
    task = asyncio.create_task(a.sync.run_forever(stop))
    await _until(lambda: a.sync.status()["sync_error"] is not None)
    assert "ağ yok" in a.sync.status()["sync_error"]
    await _until(lambda: calls["n"] > 2 and a.sync.status()["sync_error"] is None)
    stop.set()
    await asyncio.wait_for(task, 5)


async def test_journal_has_no_plaintext_names(pcs, tmp_path, master):
    a, _b = pcs
    await _put(a, tmp_path, "/gizli-ad-123.txt", b"x")
    await a.sync.push()
    doc = await a.backend.latest_doc(".dat")
    raw = await a.backend.download(doc.msg_id)
    assert b"gizli-ad-123" not in raw
    assert "gizli" not in doc.name
    # Pozitif kontrol: aynı baytlar çözülünce ad orada (doğru belgeye bakıyoruz)
    assert decode_journal(master, raw)["ops"][0]["name"] == "gizli-ad-123.txt"
