"""Linux: oturum açılınca sürücüyü başlatan ~/.config/autostart/tgdisk.desktop."""

import sys
from pathlib import Path

import pytest

from tgdisk import autostart, autostart_linux, mount
from tgdisk.config import Paths


@pytest.fixture
def linux(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/opt/tgdisk/TgDisk-Sihirbaz")
    started = []
    monkeypatch.setattr(autostart_linux, "_spawn", lambda argv: started.append(argv))
    paths = Paths(tmp_path / ".local" / "share" / "tgdisk")
    monkeypatch.setattr(autostart, "default_home", lambda: paths.home)
    monkeypatch.setattr(autostart_linux, "default_home", lambda: paths.home)
    monkeypatch.setattr(autostart, "is_running", lambda p: False)   # kilit (fcntl) ayrı testli
    return paths, tmp_path / ".config" / "autostart" / "tgdisk.desktop", started


def test_launch_argv_uses_cli_next_to_wizard(linux):
    assert mount.launch_argv("/opt/tgdisk/TgDisk-Sihirbaz", True) == [
        "/opt/tgdisk/tgdisk", "mount", "--background"]


def test_enable_writes_desktop_file(linux):
    paths, f, started = linux
    assert autostart.enable_autostart(paths, start_now=False) == "on"
    text = f.read_text(encoding="utf-8")
    assert "[Desktop Entry]" in text and "Type=Application" in text
    assert ("Exec=sh -c 'test -x /opt/tgdisk/tgdisk && exec /opt/tgdisk/tgdisk mount "
            "--background'") in text
    assert "X-GNOME-Autostart-enabled=true" in text
    assert autostart.autostart_state(paths) == "on"
    assert started == []


def test_foreign_entry_is_kept(linux):
    paths, f, _ = linux
    f.parent.mkdir(parents=True)
    f.write_text("[Desktop Entry]\nExec=/baska/tgdisk mount --background\n", encoding="utf-8")
    assert autostart.autostart_state(paths) == "foreign"
    assert autostart.enable_autostart(paths, start_now=False) == "skipped-foreign"
    assert autostart.disable_autostart(paths, only_ours=True) is False
    assert f.exists()
    assert autostart.enable_autostart(paths, start_now=False, force=True) == "on"


def test_disable_removes(linux):
    paths, f, _ = linux
    autostart.enable_autostart(paths, start_now=False)
    assert autostart.disable_autostart(paths) is True
    assert not f.exists() and autostart.autostart_state(paths) == "off"


def test_start_background_needs_remembered_key(linux, monkeypatch):
    paths, _, started = linux
    monkeypatch.setattr(autostart, "has_remembered_key", lambda p: False)
    assert autostart.start_background(paths) is False and started == []
    monkeypatch.setattr(autostart, "has_remembered_key", lambda p: True)
    assert autostart.start_background(paths) is True
    assert started == [["/opt/tgdisk/tgdisk", "mount", "--background"]]


def test_enable_start_now_spawns(linux):
    paths, _, started = linux
    autostart.enable_autostart(paths, start_now=True)
    assert started == [["/opt/tgdisk/tgdisk", "mount", "--background"]]
