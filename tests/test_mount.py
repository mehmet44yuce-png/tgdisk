from pathlib import Path

import pytest

from tgdisk import cli
from tgdisk.mount import (MountError, autostart_vbs, find_rclone, pending_uploads, rclone_args,
                          rclone_env, read_status)


def test_autostart_vbs_runs_hidden_and_waits():
    from tgdisk.mount import launch_command
    vbs = autostart_vbs(launch_command(r"C:\TgDisk\.venv\Scripts\pythonw.exe", frozen=False))
    # pythonw yerine python (gizli konsol alt süreçlere miras kalır), pencere 0, bekle True
    assert r'sh.Run("""C:\TgDisk\.venv\Scripts\python.exe"" -m tgdisk mount --background", 0, True)' in vbs
    assert "WScript.Quit rc" in vbs
    assert ".Exec" not in vbs


def test_status_and_stop_when_not_running(tmp_path, capsys):
    cli.main(["--home", str(tmp_path), "status"])
    assert "kapalı" in capsys.readouterr().out
    cli.main(["--home", str(tmp_path), "stop"])
    assert "zaten kapalı" in capsys.readouterr().out
    assert read_status(tmp_path) is None


def test_stale_status_file_is_reported_closed(tmp_path, capsys):
    (tmp_path / "mount.status.json").write_text('{"drive": "T:", "pending": 2}')
    cli.main(["--home", str(tmp_path), "status"])
    assert "kapalı" in capsys.readouterr().out


def test_status_prints_sync_lines(tmp_path, capsys, monkeypatch):
    import json
    import time
    (tmp_path / "mount.status.json").write_text(json.dumps(
        {"drive": "T:", "pending": 0, "sync_last": time.time(), "sync_unsent": 2,
         "sync_waiting": 0, "sync_error": None}))
    monkeypatch.setattr(cli, "_is_running", lambda paths: True)
    cli.main(["--home", str(tmp_path), "status"])
    out = capsys.readouterr().out
    assert "T: sürücüsü açık" in out
    assert "Son eşitleme:" in out
    assert "gönderilmeyi bekleyen değişiklik: 2" in out


def test_status_prints_sync_error(tmp_path, capsys, monkeypatch):
    import json
    (tmp_path / "mount.status.json").write_text(json.dumps(
        {"drive": "T:", "pending": 0, "sync_last": None, "sync_unsent": 0,
         "sync_waiting": 0, "sync_error": "ağ yok"}))
    monkeypatch.setattr(cli, "_is_running", lambda paths: True)
    cli.main(["--home", str(tmp_path), "status"])
    out = capsys.readouterr().out
    assert "Henüz eşitlenmedi" in out
    assert "Eşitleme sorunu: ağ yok" in out


def test_write_status_includes_extra(tmp_path):
    from tgdisk.mount import _write_status
    _write_status(tmp_path, "T:", 1, {"sync_unsent": 3})
    st = read_status(tmp_path)
    assert st["pending"] == 1 and st["sync_unsent"] == 3


def test_rclone_args_core_flags(tmp_path):
    args = rclone_args("C:/x/rclone.exe", drive="T:", cache_dir=tmp_path / "cache",
                       cache_size="20G", rc_port=5555, log_file=tmp_path / "r.log")
    assert args[:4] == ["C:/x/rclone.exe", "mount", ":webdav:", "T:"]
    joined = " ".join(args)
    assert "--vfs-cache-mode full" in joined
    assert "--vfs-cache-max-size 20G" in joined
    assert f"--cache-dir {tmp_path / 'cache'}" in joined
    assert "--rc-addr 127.0.0.1:5555" in joined
    assert "--network-mode" in args
    assert "--transfers 1" in joined
    # Telegram'a yükleme uzun sürer; rclone PUT cevabını beklerken zaman aşımına düşmemeli
    i = args.index("--timeout")
    assert args[i + 1].endswith("h")


def test_rclone_env_keeps_secrets_out_of_args(tmp_path):
    env = rclone_env({"PATH": "x"}, port=1234, token="gizli-jeton", rc_user="u", rc_pass="p",
                     config_file=tmp_path / "rclone.conf")
    assert env["RCLONE_WEBDAV_URL"] == "http://127.0.0.1:1234"
    assert env["RCLONE_WEBDAV_VENDOR"] == "other"
    assert env["RCLONE_WEBDAV_BEARER_TOKEN"] == "gizli-jeton"
    assert env["RCLONE_RC_USER"] == "u" and env["RCLONE_RC_PASS"] == "p"
    assert env["PATH"] == "x"
    args = rclone_args("r", drive="T:", cache_dir=tmp_path, cache_size="1G", rc_port=1,
                       log_file=tmp_path / "l")
    assert not any("gizli-jeton" in a for a in args)


def test_pending_uploads_from_vfs_stats():
    assert pending_uploads({"diskCache": {"uploadsInProgress": 1, "uploadsQueued": 2}}) == 3
    assert pending_uploads({"diskCache": {}}) == 0
    assert pending_uploads({}) == 0


def test_find_rclone_explicit_path(tmp_path):
    exe = tmp_path / "rclone.exe"
    exe.write_bytes(b"")
    assert find_rclone(str(exe)) == str(exe)
    with pytest.raises(MountError):
        find_rclone(str(tmp_path / "yok.exe"))


def test_find_rclone_winget_folder(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    pkg = tmp_path / "Microsoft" / "WinGet" / "Packages" / "Rclone.Rclone_x" / "rclone-v1-windows"
    pkg.mkdir(parents=True)
    (pkg / "rclone.exe").write_bytes(b"")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert Path(find_rclone(None)) == pkg / "rclone.exe"
