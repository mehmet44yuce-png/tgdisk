"""Paketlenmiş (exe) çalışma, gizli başlatıcı VBS, açılış kaydının sahipliği, start/status."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.windows       # Linux: test_autostart_linux.py

from tgdisk import autostart, cli, mount
from tgdisk.config import Paths
from tgdisk.mount import autostart_vbs, find_rclone, launch_command

win_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows'a özgü")


def test_launch_command_frozen():
    cmd = launch_command(r"C:\Program Files\X\TgDisk-Sihirbaz.exe", frozen=True)
    assert cmd == r'"C:\Program Files\X\tgdisk.exe" mount --background'


def test_launch_command_python():
    cmd = launch_command(r"C:\v\Scripts\pythonw.exe", frozen=False)
    assert cmd == r'"C:\v\Scripts\python.exe" -m tgdisk mount --background'


def test_vbs_hidden_and_waits():
    vbs = autostart_vbs(launch_command(r"C:\TgDisk\.venv\Scripts\pythonw.exe", frozen=False))
    assert r'sh.Run("""C:\TgDisk\.venv\Scripts\python.exe"" -m tgdisk mount --background", 0, True)' in vbs
    assert "WScript.Quit rc" in vbs
    assert ".Exec" not in vbs


def test_vbs_unicode_path_survives(tmp_path):
    cmd = launch_command(r"C:\Users\İğő\AppData\Local\Programs\TgDisk\TgDisk-Sihirbaz.exe", True)
    p = tmp_path / "t.vbs"
    autostart.write_vbs(p, autostart_vbs(cmd))
    raw = p.read_bytes()
    assert raw[:2] == b"\xff\xfe"                                  # UTF-16 LE + BOM
    assert "İğő" in raw.decode("utf-16")
    # eski yazım (cp1254) 'ő'yu bozuyordu: bu yüzden değişti
    assert "İğő" not in autostart_vbs(cmd).encode("cp1254", errors="replace").decode("cp1254")


@win_only
def test_wscript_runs_utf16_vbs_from_unicode_folder(tmp_path):
    folder = tmp_path / "İğő klasör"
    folder.mkdir()
    marker = folder / "çalıştı.txt"
    vbs = folder / "deneme.vbs"
    autostart.write_vbs(vbs, 'Set f = CreateObject("Scripting.FileSystemObject")\r\n'
                             f'f.CreateTextFile("{marker}").Close\r\n')
    subprocess.run(["wscript.exe", "//B", "//Nologo", str(vbs)], timeout=60,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    assert marker.exists()


# ------------------------------------------------------------------ açılış kaydı kimin

def _fake_registry(monkeypatch, value):
    store = {"value": value, "writes": 0}
    monkeypatch.setattr(autostart, "current_target", lambda: store["value"])

    def write(cmd):
        store["writes"] += 1
        store["value"] = cmd

    monkeypatch.setattr(autostart, "_write_run", write)
    monkeypatch.setattr(autostart, "_launch_vbs", lambda vbs: None)
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    return store


def test_enable_on_empty_registry(tmp_path, monkeypatch):
    reg = _fake_registry(monkeypatch, None)
    assert autostart.enable_autostart(Paths(tmp_path), start_now=False) == "on"
    assert reg["writes"] == 1 and str(tmp_path / "tgdisk-mount.vbs") in reg["value"]


def test_enable_skips_foreign_target(tmp_path, monkeypatch):
    reg = _fake_registry(monkeypatch, r'wscript.exe //B //Nologo "C:\baska\tgdisk-mount.vbs"')
    assert autostart.enable_autostart(Paths(tmp_path), start_now=True) == "skipped-foreign"
    assert reg["writes"] == 0
    assert not (tmp_path / "tgdisk-mount.vbs").exists()


def test_enable_skips_same_vbs_running_other_program(tmp_path, monkeypatch):
    """Kayıt bu veri klasörünün VBS'ini gösteriyor ama VBS başka bir programı (ör. geliştirme
    kurulumunun python.exe'sini) başlatıyor: kurulu sürüm onu ezmez."""
    vbs = tmp_path / "tgdisk-mount.vbs"
    vbs.write_bytes(autostart_vbs('"C:\\dev\\python.exe" -m tgdisk mount --background')
                    .encode("cp1254"))
    reg = _fake_registry(monkeypatch, f'wscript.exe //B //Nologo "{vbs}"')
    monkeypatch.setattr(autostart.sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart.sys, "executable", r"C:\P\TgDisk\TgDisk-Sihirbaz.exe")
    assert autostart.enable_autostart(Paths(tmp_path), start_now=False) == "skipped-foreign"
    assert reg["writes"] == 0
    # açık komutla (tgdisk autostart on) kullanıcı bilerek değiştirebilir
    assert autostart.enable_autostart(Paths(tmp_path), start_now=False, force=True) == "on"
    assert "TgDisk\\tgdisk.exe" in vbs.read_bytes().decode("utf-16")


def test_enable_refreshes_own_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart.sys, "executable", r"C:\P\TgDisk\TgDisk-Sihirbaz.exe")
    reg = _fake_registry(monkeypatch, None)
    assert autostart.enable_autostart(Paths(tmp_path), start_now=False) == "on"
    assert autostart.enable_autostart(Paths(tmp_path), start_now=False) == "on"
    assert reg["writes"] == 2


def test_autostart_off_only_ours_leaves_foreign_entry(tmp_path, monkeypatch, capsys):
    reg = _fake_registry(monkeypatch, r'wscript.exe //B //Nologo "C:\baska\tgdisk-mount.vbs"')
    deleted = []
    monkeypatch.setattr(autostart, "_delete_run", lambda: deleted.append(1))
    cli.main(["--home", str(tmp_path), "autostart", "off", "--only-ours"])
    assert deleted == [] and reg["value"].endswith('tgdisk-mount.vbs"')
    assert "dokunulmadı" in capsys.readouterr().out
    cli.main(["--home", str(tmp_path), "autostart", "off"])          # açık istek: siler
    assert deleted == [1]


def test_autostart_off_only_ours_removes_own_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart.sys, "executable", r"C:\P\TgDisk\tgdisk.exe")
    _fake_registry(monkeypatch, None)
    autostart.enable_autostart(Paths(tmp_path), start_now=False)
    deleted = []
    monkeypatch.setattr(autostart, "_delete_run", lambda: deleted.append(1))
    assert autostart.disable_autostart(Paths(tmp_path), only_ours=True) is True
    assert deleted == [1] and not (tmp_path / "tgdisk-mount.vbs").exists()


def test_stop_only_ours_leaves_foreign_drive(tmp_path, monkeypatch, capsys):
    """Kaldırıcı/güncelleme, başka kurulumun (geliştirme) açtığı sürücüyü kapatmaz: çıkış 4."""
    _fake_registry(monkeypatch, r'wscript.exe //B //Nologo "C:\baska\tgdisk-mount.vbs"')
    (tmp_path / "mount.status.json").write_text('{"drive": "T:", "pending": 0}')
    monkeypatch.setattr(cli, "_is_running", lambda paths: True)
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(tmp_path), "stop", "--only-ours"])
    assert e.value.code == 4
    assert not (tmp_path / "mount.stop").exists()
    assert "dokunulmadı" in capsys.readouterr().out


def test_stop_only_ours_stops_own_drive(tmp_path, monkeypatch):
    _fake_registry(monkeypatch, None)
    (tmp_path / "mount.status.json").write_text('{"drive": "T:", "pending": 0}')
    states = iter([True, True, False])
    monkeypatch.setattr(cli, "_is_running", lambda paths: next(states))
    cli.main(["--home", str(tmp_path), "stop", "--only-ours"])
    assert (tmp_path / "mount.stop").exists()


def test_own_vbs_from_older_version_still_counts_as_ours(tmp_path, monkeypatch):
    """Gelecek sürüm VBS'teki açıklama satırlarını değiştirse de komut aynıysa kayıt bizimdir."""
    monkeypatch.setattr(autostart.sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart.sys, "executable", r"C:\P\TgDisk\TgDisk-Sihirbaz.exe")
    vbs = tmp_path / "tgdisk-mount.vbs"
    old = ("' eski sürümün açıklaması\r\nDim sh, rc\r\nSet sh = CreateObject(\"WScript.Shell\")\r\n"
           'rc = sh.Run("""C:\\P\\TgDisk\\tgdisk.exe"" mount --background", 0, True)\r\n'
           "WScript.Quit rc\r\n")
    autostart.write_vbs(vbs, old)
    _fake_registry(monkeypatch, f'wscript.exe //B //Nologo "{vbs}"')
    assert autostart.is_ours(Paths(tmp_path)) is True
    vbs.write_bytes(old.replace("C:\\P\\TgDisk", "C:\\dev").encode("cp1254"))
    assert autostart.is_ours(Paths(tmp_path)) is False


def test_refresh_rewrites_only_existing_own_entry(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart.sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart.sys, "executable", r"C:\P\TgDisk\tgdisk.exe")
    reg = _fake_registry(monkeypatch, None)
    assert autostart.refresh_autostart(Paths(tmp_path)) is False      # kapalı: açmaz
    assert reg["writes"] == 0
    autostart.enable_autostart(Paths(tmp_path), start_now=False)
    assert autostart.refresh_autostart(Paths(tmp_path)) is True
    assert reg["writes"] == 2
    reg["value"] = r'wscript.exe //B //Nologo "C:\baska\tgdisk-mount.vbs"'
    assert autostart.refresh_autostart(Paths(tmp_path)) is False      # başkasının: dokunmaz
    assert reg["writes"] == 2


def test_autostart_state(tmp_path, monkeypatch):
    reg = _fake_registry(monkeypatch, None)
    assert autostart.autostart_state(Paths(tmp_path)) == "off"
    autostart.enable_autostart(Paths(tmp_path), start_now=False)
    assert autostart.autostart_state(Paths(tmp_path)) == "on"
    reg["value"] = r'wscript.exe //B //Nologo "C:\baska\tgdisk-mount.vbs"'
    assert autostart.autostart_state(Paths(tmp_path)) == "foreign"


def test_cli_autostart_refresh(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(autostart, "refresh_autostart", lambda paths: called.append(paths.home))
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    cli.main(["--home", str(tmp_path), "autostart", "refresh"])
    assert called == [tmp_path]


# ------------------------------------------------------------------ rclone yanında

def test_find_rclone_next_to_frozen_exe(tmp_path, monkeypatch):
    exe = tmp_path / "tgdisk.exe"
    exe.write_bytes(b"")
    (tmp_path / "rclone.exe").write_bytes(b"")
    monkeypatch.setattr(mount.sys, "frozen", True, raising=False)
    monkeypatch.setattr(mount.sys, "executable", str(exe))
    monkeypatch.setattr(mount.shutil, "which", lambda name: r"C:\elsewhere\rclone.exe")
    assert Path(find_rclone(None)) == tmp_path / "rclone.exe"


# ------------------------------------------------------------------ start / status --quiet

def test_status_quiet_exit_codes(tmp_path, capsys, monkeypatch):
    with pytest.raises(SystemExit) as e:
        cli.main(["--home", str(tmp_path), "status", "--quiet"])
    assert e.value.code == 3
    assert capsys.readouterr().out == ""
    (tmp_path / "mount.status.json").write_text('{"drive": "T:", "pending": 0}')
    monkeypatch.setattr(cli, "_is_running", lambda paths: True)
    cli.main(["--home", str(tmp_path), "status", "--quiet"])         # 0: istisna yok
    assert capsys.readouterr().out == ""


def test_start_background(tmp_path, monkeypatch, capsys):
    launched = []
    monkeypatch.setattr(autostart, "_launch_vbs", launched.append)
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setenv("TGDISK_HOME", str(tmp_path))
    (tmp_path / "master.dpapi").write_bytes(b"x")
    cli.main(["--home", str(tmp_path), "start"])
    assert launched == [tmp_path / "tgdisk-start.vbs"]
    assert "başlatıldı" in capsys.readouterr().out
    monkeypatch.setattr(autostart, "is_running", lambda paths: True)
    assert autostart.start_background(Paths(tmp_path)) is False
    assert len(launched) == 1


def test_start_refuses_without_remembered_key_or_custom_home(tmp_path, monkeypatch):
    monkeypatch.setattr(autostart, "_launch_vbs", lambda vbs: pytest.fail("başlatılmamalı"))
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setenv("TGDISK_HOME", str(tmp_path))
    with pytest.raises(SystemExit):
        cli.main(["--home", str(tmp_path), "start"])                # anahtar hatırlanmamış
    (tmp_path / "master.dpapi").write_bytes(b"x")
    monkeypatch.setenv("TGDISK_HOME", str(tmp_path / "baska"))
    assert autostart.start_background(Paths(tmp_path)) is False      # deneme klasörü
