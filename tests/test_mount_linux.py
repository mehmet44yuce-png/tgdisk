"""Linux bağlama: ~/TgDisk klasörü, FUSE, askıda kalan bağlantı, rclone argümanları."""

import os
import sys
from pathlib import Path

import pytest

from tgdisk import mount, mount_linux
from tgdisk.config import Config
from tgdisk.mount import MountError


@pytest.fixture
def runs(monkeypatch):
    calls = []
    monkeypatch.setattr(mount_linux, "_fusermount", lambda: "fusermount3")
    monkeypatch.setattr(mount_linux, "_run", lambda argv: calls.append(argv) or 0)
    return calls


def test_rclone_args_linux(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    args = mount.rclone_args("rclone", "/home/a/TgDisk", tmp_path, "20G", 5000, tmp_path / "l")
    assert args[:4] == ["rclone", "mount", ":webdav:", "/home/a/TgDisk"]
    assert "--network-mode" not in args
    i = args.index("--volname")
    assert args[i + 1] == "TgDisk"


def test_rclone_args_windows_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    args = mount.rclone_args("rclone", "T:", tmp_path, "20G", 5000, tmp_path / "l")
    assert "--network-mode" in args
    assert args[args.index("--volname") + 1] == r"\\TgDisk\TgDisk"


def test_prepare_creates_missing_folder(tmp_path, runs, monkeypatch):
    monkeypatch.setattr(os.path, "ismount", lambda p: False)
    t = tmp_path / "TgDisk"
    mount_linux.prepare_target(str(t))
    assert t.is_dir() and runs == []


def test_prepare_refuses_folder_with_files_and_touches_nothing(tmp_path, runs, monkeypatch):
    monkeypatch.setattr(os.path, "ismount", lambda p: False)
    t = tmp_path / "TgDisk"
    t.mkdir()
    (t / "benim.txt").write_text("kişisel", encoding="utf-8")
    with pytest.raises(MountError, match="boş değil"):
        mount_linux.prepare_target(str(t))
    assert (t / "benim.txt").read_text(encoding="utf-8") == "kişisel" and runs == []


def test_prepare_cleans_stale_mount(tmp_path, runs, monkeypatch):
    t = tmp_path / "TgDisk"
    t.mkdir()
    state = {"mounted": True}
    monkeypatch.setattr(os.path, "ismount", lambda p: state["mounted"])

    def broken(p):
        if state["mounted"]:
            raise OSError(107, "Transport endpoint is not connected")
        return []
    monkeypatch.setattr(mount_linux, "_listdir", broken)

    def run(argv):
        runs.append(argv)
        state["mounted"] = False
        return 0
    monkeypatch.setattr(mount_linux, "_run", run)
    mount_linux.prepare_target(str(t))
    assert runs == [["fusermount3", "-uz", str(t)]]


def test_prepare_cleans_dead_endpoint_that_ismount_misses(tmp_path, runs, monkeypatch):
    """Ölü FUSE ucu: stat ENOTCONN verir, os.path.ismount bu yüzden False döner."""
    t = tmp_path / "TgDisk"
    t.mkdir()
    state = {"dead": True}
    monkeypatch.setattr(os.path, "ismount", lambda p: False)

    def stat(p):
        if state["dead"]:
            import errno
            raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")
        return os.stat_result((0,) * 10)
    monkeypatch.setattr(mount_linux, "_stat", stat)

    def run(argv):
        runs.append(argv)
        state["dead"] = False
        return 0
    monkeypatch.setattr(mount_linux, "_run", run)
    mount_linux.prepare_target(str(t))
    assert runs == [["fusermount3", "-uz", str(t)]]


def test_prepare_unwritable_folder_is_mount_error(tmp_path, runs, monkeypatch):
    monkeypatch.setattr(os.path, "ismount", lambda p: False)

    def deny(p, exist_ok=False):
        raise PermissionError(13, "izin yok")
    monkeypatch.setattr(mount_linux.os, "makedirs", deny)
    with pytest.raises(MountError, match="açılamadı"):
        mount_linux.prepare_target(str(tmp_path / "yok" / "TgDisk"))


def test_pdeathsig_resolved_before_fork(monkeypatch):
    loaded = []
    monkeypatch.setattr(mount_linux, "_load_prctl", lambda: loaded.append(1) or (lambda *a: 0))
    fn = mount_linux.die_with_parent_fn()
    assert loaded == [1]                       # kitaplık çatallanmadan önce yüklendi
    fn()
    assert loaded == [1]                       # çocukta yeniden yükleme yok


def test_prepare_refuses_live_mount(tmp_path, runs, monkeypatch):
    t = tmp_path / "TgDisk"
    t.mkdir()
    monkeypatch.setattr(os.path, "ismount", lambda p: True)
    monkeypatch.setattr(mount_linux, "_listdir", lambda p: ["a"])
    with pytest.raises(MountError, match="zaten kullanımda"):
        mount_linux.prepare_target(str(t))
    assert runs == []


def test_fuse_missing_message(monkeypatch):
    monkeypatch.setattr(mount_linux.shutil, "which", lambda n: None)
    assert mount_linux.fuse_installed() is False


def test_cache_dir_default_and_missing_disk(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert mount.cache_dir_for(Config(), tmp_path / "h") == tmp_path / ".cache" / "tgdisk"
    with pytest.raises(MountError, match="yok"):
        mount.cache_dir_for(Config(mount_cache_dir=str(tmp_path / "media" / "usb" / "c")),
                            tmp_path / "h")
