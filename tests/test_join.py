"""Eşitlemeye geçiş, kasa yayımı, App ile açılış ve katılma."""

import json

import pytest

from tgdisk import cli, crypto
from tgdisk.app import App, AppError, write_vault
from tgdisk.cli import join_from_backend
from tgdisk.backends.base import BackendError
from tgdisk.backends.local import LocalBackend
from tgdisk.config import Config, Paths, save_config
from tgdisk.core import Disk
from tgdisk.index import Index
from tgdisk.sync.engine import Sync
from sync_helpers import dump

PAROLA = "dogru-parola-1"


@pytest.fixture
def setup(tmp_path):
    store = tmp_path / "kanal"
    vault, master, recovery = crypto.create_vault(PAROLA)
    paths = Paths(tmp_path / "a")
    write_vault(paths, vault)
    save_config(paths, Config(backend="local", local_store=str(store), blocks_per_part=4))
    return paths, store, master, recovery


async def _docs(store, ext):
    return [d for d in await LocalBackend(store).list_after(0) if d.name.endswith(ext)]


async def _old_install_with_file(paths, store, master, tmp_path):
    """Eşitleme öncesi sürümle yapılmış kurulum: rastgele kök uid, bir dosya."""
    paths.ensure()
    idx = Index(paths.index)
    idx.db.execute("UPDATE nodes SET uid='eski-rastgele' WHERE id=1")
    disk = Disk(idx, LocalBackend(store), master, paths.tmp, blocks_per_part=4)
    (tmp_path / "f").write_bytes(b"veri" * 1000)
    await disk.mkdir("/Arsiv")
    await disk.put(tmp_path / "f", "/Arsiv/f.txt")
    idx.close()


def _cfg(store):
    return Config(backend="local", local_store=str(store), blocks_per_part=4)


async def _join_manually(paths_b, paths_a, store, master):
    """Katılan bilgisayar: gerçek katılma akışı, parolayla."""
    got = await join_from_backend(paths_b, _cfg(store), LocalBackend(store),
                                  lambda v: crypto.unlock_vault(v, PAROLA))
    assert got == master


async def test_first_open_migrates_without_reupload(setup, tmp_path):
    paths, store, master, _ = setup
    await _old_install_with_file(paths, store, master, tmp_path)
    parts_before = await _docs(store, ".bin")
    app = await App.open(paths, master=master)
    try:
        assert app.sync_warning is None
        assert app.index.sync_enabled and app.index.node(1).uid == "root"
        pinned = await app.backend.pinned()
        assert pinned is not None and pinned.name.endswith(".cfg")
        assert json.loads(await app.backend.download(pinned.msg_id)) == json.loads(
            paths.vault.read_text(encoding="utf-8"))
        assert len(await _docs(store, ".pak")) == 1
        assert await _docs(store, ".bin") == parts_before         # parçalar yeniden yüklenmedi
        assert await app.disk.read(app.disk.stat("/Arsiv/f.txt"), 0, 4) == b"veri"
    finally:
        await app.close()


async def test_second_open_does_not_republish(setup):
    paths, store, master, _ = setup
    await (await App.open(paths, master=master)).close()
    cfg, pak = len(await _docs(store, ".cfg")), len(await _docs(store, ".pak"))
    await (await App.open(paths, master=master)).close()
    assert (len(await _docs(store, ".cfg")), len(await _docs(store, ".pak"))) == (cfg, pak)


async def test_close_pushes_local_changes(setup, tmp_path):
    paths, store, master, _ = setup
    app = await App.open(paths, master=master)
    await app.disk.mkdir("/yeni")
    await app.close()
    paths_b = Paths(tmp_path / "b")
    await _join_manually(paths_b, paths, store, master)
    idx = Index(paths_b.index)
    assert "/yeni" in {p for p, *_ in dump(idx)}
    idx.close()


async def test_passwd_change_is_published_and_picked_up(setup, tmp_path):
    paths, store, master, _ = setup
    await (await App.open(paths, master=master)).close()
    paths_b = Paths(tmp_path / "b")
    await _join_manually(paths_b, paths, store, master)
    vault = json.loads(paths.vault.read_text(encoding="utf-8"))
    write_vault(paths, crypto.change_password(vault, master, "yeni-parola-2"))   # A: tgdisk passwd
    await (await App.open(paths, master=master)).close()
    assert len(await _docs(store, ".cfg")) == 2
    app_b = await App.open(paths_b, master=master)
    await app_b.close()
    new_vault_b = json.loads(paths_b.vault.read_text(encoding="utf-8"))
    assert crypto.unlock_vault(new_vault_b, "yeni-parola-2") == master
    assert len(await _docs(store, ".cfg")) == 2                  # B eskisini geri yüklemedi


async def test_foreign_vault_not_adopted(setup, tmp_path):
    paths, store, master, _ = setup
    await (await App.open(paths, master=master)).close()
    other, _m, _r = crypto.create_vault("baska-kasa")
    f = tmp_path / "other.cfg"
    f.write_text(json.dumps(other), encoding="utf-8")
    be = LocalBackend(store)
    await be.pin(await be.upload(f, "abcdef0123456789.cfg"))
    before = paths.vault.read_bytes()
    said = []
    app = await App.open(paths, master=master, say=said.append)
    await app.close()
    assert paths.vault.read_bytes() == before
    assert any("kasa" in m.lower() for m in said)


async def test_join_local_with_password(setup, tmp_path):
    paths, store, master, _ = setup
    await _old_install_with_file(paths, store, master, tmp_path)
    await (await App.open(paths, master=master)).close()
    paths_b = Paths(tmp_path / "b")
    await _join_manually(paths_b, paths, store, master)
    assert paths_b.vault.read_bytes() == paths.vault.read_bytes()
    ia, ib = Index(paths.index), Index(paths_b.index)
    assert dump(ia) == dump(ib) and "/Arsiv/f.txt" in {p for p, *_ in dump(ib)}
    assert ib.device_id and ib.device_id != ia.device_id
    ia.close()
    ib.close()
    cfgs = len(await _docs(store, ".cfg"))
    app_b = await App.open(paths_b, master=master)           # katılan bilgisayar normal açılır
    try:
        assert app_b.sync_warning is None
        assert await app_b.disk.read(app_b.disk.stat("/Arsiv/f.txt"), 0, 4) == b"veri"
    finally:
        await app_b.close()
    assert len(await _docs(store, ".cfg")) == cfgs           # kasayı yeniden yayımlamadı


async def test_join_with_recovery_key(setup, tmp_path):
    paths, store, master, recovery = setup
    await (await App.open(paths, master=master)).close()
    paths_b = Paths(tmp_path / "b")
    got = await join_from_backend(paths_b, _cfg(store), LocalBackend(store),
                                  lambda v: crypto.unlock_vault_with_recovery(v, recovery))
    assert got == master and paths_b.vault.exists()


async def test_join_wrong_password_raises_and_writes_nothing(setup, tmp_path):
    paths, store, master, _ = setup
    await (await App.open(paths, master=master)).close()
    paths_b = Paths(tmp_path / "b")
    with pytest.raises(crypto.WrongPassword):
        await join_from_backend(paths_b, _cfg(store), LocalBackend(store),
                                lambda v: crypto.unlock_vault(v, "yanlis"))
    assert not paths_b.vault.exists() and not paths_b.config.exists()
    assert not paths_b.index.exists()


async def test_join_without_published_vault_raises(tmp_path):
    paths_b = Paths(tmp_path / "b")
    with pytest.raises(AppError):
        await join_from_backend(paths_b, _cfg(tmp_path / "bos"), LocalBackend(tmp_path / "bos"),
                                lambda v: b"")
    assert not paths_b.vault.exists() and not paths_b.index.exists()


def test_join_refuses_existing_install(setup, capsys):
    paths, store, _master, _ = setup
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(paths.home), "join", "--backend", "local", "--store", str(store)])
    assert e.value.code == 1
    assert "zaten kurulu" in capsys.readouterr().err.lower()


async def test_open_survives_sync_failure(setup, monkeypatch):
    paths, store, master, _ = setup
    await (await App.open(paths, master=master)).close()

    async def broken(self, after_id):
        raise BackendError("ağ yok")

    monkeypatch.setattr(LocalBackend, "list_after", broken)
    app = await App.open(paths, master=master)
    try:
        assert app.sync_warning and "ağ yok" in app.sync_warning
        assert app.disk.ls("/") == []                              # sürücü yine çalışır
    finally:
        await app.close()
