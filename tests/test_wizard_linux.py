"""Sihirbaz Linux'ta: harf yerine klasör, disk yerine bağlı diskler, parola kasası yoksa da çalışır."""

import os
import sys

import pytest
from test_wizard import PAROLA, FakePlatform, _installed_home, make, store  # noqa: F401

from tgdisk import remember_linux
from tgdisk.config import load_config


class LinuxFake(FakePlatform):
    kind = "linux"
    present_disks = ("/", "/media/ali/YEDEK")

    def free_letters(self, current):
        return []

    def disk_present(self, drive):
        return drive in self.present_disks


@pytest.fixture
def lx(make, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: tmp_path / "ev"))

    def no_store():
        raise remember_linux.Unavailable("yok")
    monkeypatch.setattr(remember_linux, "_open", no_store)
    w = make()
    w._plat = w.plat = LinuxFake()
    _installed_home(w)
    return w, tmp_path / "ev"


def test_state_reports_folder_and_os(lx):
    w, ev = lx
    s = w.state()
    assert s["os"] == "linux"
    assert s["drive"] == str(ev / "TgDisk")             # Windows'tan kalan "T:" değil
    assert s["remember_ok"] is False
    assert s["cache_disk"] == "" and s["cache_ok"] is True


def test_set_folder_accepts_new_or_empty_folder(lx):
    w, ev = lx
    r = w.set_drive_letter("~/Belgeler/TgDisk")
    assert r["ok"] is True and r["drive"] == str(ev / "Belgeler" / "TgDisk")
    assert load_config(w.paths_).mount_drive == str(ev / "Belgeler" / "TgDisk")


def test_set_folder_refuses_relative_or_full_folder(lx):
    w, ev = lx
    assert w.set_drive_letter("TgDisk")["ok"] is False
    full = ev / "dolu"
    full.mkdir(parents=True)
    (full / "a.txt").write_text("x", encoding="utf-8")
    r = w.set_drive_letter("~/dolu")
    assert r["ok"] is False and "boş değil" in r["error"]
    assert os.listdir(full) == ["a.txt"]


def test_cache_disk_is_a_mount_point(lx):
    w, _ = lx
    r = w.set_cache_disk("/media/ali/YEDEK")
    assert r["ok"] is True
    assert load_config(w.paths_).mount_cache_dir == "/media/ali/YEDEK/TgDisk-cache"
    s = w.state()
    assert s["cache_disk"] == "/media/ali/YEDEK" and s["cache_ok"] is True
    w.plat.present_disks = ("/",)
    assert w.state()["cache_ok"] is False
    assert w.set_cache_disk("/media/baska")["ok"] is False


def test_missing_fuse_message_has_no_windows_words(lx, monkeypatch):
    w, _ = lx
    from tgdisk.gui import wizard as wz
    monkeypatch.setattr(wz, "has_remembered_key", lambda p: True)
    w.plat.winfsp = False
    r = w.start_now()
    assert r["ok"] is False and "FUSE" in r["error"]
    assert "WinFsp" not in r["error"] and "Windows" not in r["error"]


def test_remember_without_keyring_says_so(lx):
    w, _ = lx
    r = w.remember_password(PAROLA, False)
    assert r["ok"] is False and "parola kasası" in r["error"]
