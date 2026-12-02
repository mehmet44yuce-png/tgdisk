import sys

import pytest

from tgdisk import cli, crypto
from tgdisk.config import Paths
from tgdisk.remember import forget, load_remembered, protect, save_remembered, unprotect

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI yalnızca Windows")


def test_dpapi_roundtrip():
    blob = protect(b"gizli veri")
    assert b"gizli veri" not in blob
    assert unprotect(blob) == b"gizli veri"


def test_remember_and_load(tmp_path):
    paths = Paths(tmp_path)
    vault, master, _ = crypto.create_vault("uzun-bir-parola")
    save_remembered(paths, master, vault)
    assert load_remembered(paths, vault) == master
    forget(paths)
    assert load_remembered(paths, vault) is None


def test_remembered_key_ignored_for_other_vault(tmp_path):
    paths = Paths(tmp_path)
    vault, master, _ = crypto.create_vault("uzun-bir-parola")
    save_remembered(paths, master, vault)
    other, _, _ = crypto.create_vault("uzun-bir-parola")
    assert load_remembered(paths, other) is None


def test_password_change_keeps_remembered_key(tmp_path):
    paths = Paths(tmp_path)
    vault, master, _ = crypto.create_vault("uzun-bir-parola")
    save_remembered(paths, master, vault)
    changed = crypto.change_password(vault, master, "baska-uzun-parola")
    assert load_remembered(paths, changed) == master


def test_corrupt_file_is_ignored(tmp_path):
    paths = Paths(tmp_path)
    vault, master, _ = crypto.create_vault("uzun-bir-parola")
    save_remembered(paths, master, vault)
    (tmp_path / "master.dpapi").write_bytes(b"bozuk")
    assert load_remembered(paths, vault) is None


def test_cli_does_not_ask_password_when_remembered(tmp_path, monkeypatch, capsys):
    home, store = tmp_path / "home", tmp_path / "store"
    monkeypatch.setenv("TGDISK_PASSWORD", "uzun-bir-parola")
    cli.main(["--home", str(home), "init", "--backend", "local", "--store", str(store), "--yes"])
    cli.main(["--home", str(home), "remember"])
    assert (home / "master.dpapi").exists()

    monkeypatch.delenv("TGDISK_PASSWORD")

    def no_prompt(*a, **k):
        raise AssertionError("parola sorulmamalıydı")
    monkeypatch.setattr(cli.getpass, "getpass", no_prompt)
    cli.main(["--home", str(home), "mkdir", "/a"])
    capsys.readouterr()
    cli.main(["--home", str(home), "ls"])
    assert "a/" in capsys.readouterr().out

    cli.main(["--home", str(home), "forget"])
    assert not (home / "master.dpapi").exists()
