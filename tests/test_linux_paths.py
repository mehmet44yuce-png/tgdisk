"""Linux yolları: veri klasörü, bağlama klasörü (Windows ayarı Linux'ta okunursa dahil)."""

import sys
from pathlib import Path

import pytest

from tgdisk import config
from tgdisk.config import Config


@pytest.fixture
def linux(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("TGDISK_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    return tmp_path


def test_default_home_follows_xdg(linux, monkeypatch):
    assert config.default_home() == linux / ".local" / "share" / "tgdisk"
    monkeypatch.setenv("XDG_DATA_HOME", str(linux / "veri"))
    assert config.default_home() == linux / "veri" / "tgdisk"


def test_tgdisk_home_wins(linux, monkeypatch):
    monkeypatch.setenv("TGDISK_HOME", str(linux / "x"))
    assert config.default_home() == linux / "x"


def test_default_mount_target(linux):
    assert config.default_mount_target() == str(linux / "TgDisk")


def test_windows_drive_letter_falls_back_on_linux(linux):
    assert config.mount_target(Config(mount_drive="T:")) == str(linux / "TgDisk")
    assert config.mount_target(Config(mount_drive="~/Dosyalar")) == str(linux / "Dosyalar")
    assert config.mount_target(Config(mount_drive="/mnt/tg")) == "/mnt/tg"


def test_windows_unchanged(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert config.default_mount_target() == "T:"
    assert config.mount_target(Config(mount_drive="R:")) == "R:"
