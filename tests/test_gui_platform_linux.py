"""Sihirbazın Linux platform katmanı: diskler, klasör, pano, dosya yöneticisi."""

import sys

import pytest

from tgdisk.gui import platform as gp
from tgdisk.gui import platform_linux as pl

MOUNTS = """\
/dev/nvme0n1p2 / ext4 rw,relatime 0 0
proc /proc proc rw 0 0
tmpfs /run tmpfs rw 0 0
/dev/nvme0n1p1 /boot/efi vfat rw 0 0
/dev/sda1 /media/ali/YEDEK ext4 rw 0 0
/dev/sdb1 /mnt/arsiv\\040disk ntfs3 rw 0 0
rclone /home/ali/TgDisk fuse.rclone rw 0 0
"""


def test_disks_lists_real_writable_disks_only(monkeypatch):
    monkeypatch.setattr(pl, "_read_mounts", lambda: MOUNTS)
    monkeypatch.setattr(pl, "_free_gb", lambda p: 12.5)
    # kök diske kullanıcı yazamaz: seçilirse /TgDisk-cache açılamaz, sürücü hiç açılmazdı
    monkeypatch.setattr(pl, "_writable", lambda p: p != "/")
    got = pl.LinuxPlatform().disks()
    assert [d["drive"] for d in got] == ["/media/ali/YEDEK", "/mnt/arsiv disk"]
    assert got[0]["free_gb"] == 12.5


def test_copy_text_without_tools(monkeypatch):
    monkeypatch.setattr(pl.shutil, "which", lambda n: None)
    assert pl.LinuxPlatform().copy_text("x") is False


def test_copy_text_uses_wl_copy(monkeypatch):
    seen = []
    monkeypatch.setattr(pl.shutil, "which", lambda n: "/usr/bin/" + n if n == "wl-copy" else None)
    monkeypatch.setattr(pl, "_feed", lambda argv, text: seen.append((argv, text)) or True)
    assert pl.LinuxPlatform().copy_text("TGD1-abc") is True
    assert seen == [(["/usr/bin/wl-copy"], "TGD1-abc")]


def test_open_drive_uses_xdg_open(monkeypatch):
    seen = []
    monkeypatch.setattr(pl, "_spawn", lambda argv: seen.append(argv))
    pl.LinuxPlatform().open_drive("/home/ali/TgDisk")
    assert seen == [["xdg-open", "/home/ali/TgDisk"]]


def test_install_winfsp_is_noop_and_kind(monkeypatch):
    p = pl.LinuxPlatform()
    assert p.kind == "linux" and p.install_winfsp() is False


def test_factory(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    assert isinstance(gp.make_platform(tmp_path), pl.LinuxPlatform)
    monkeypatch.setattr(sys, "platform", "win32")
    p = gp.make_platform(tmp_path)
    assert type(p) is gp.Platform and p.kind == "windows"
