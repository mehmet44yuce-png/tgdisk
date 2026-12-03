import asyncio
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


@pytest.mark.windows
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


def _cache_entry(cache, ns, rel, data, dirty):
    f = cache / "vfs" / ns / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    m = cache / "vfsMeta" / ns / rel
    m.parent.mkdir(parents=True, exist_ok=True)
    m.write_text('{\n\t"ModTime": "2026-12-03T08:19:09.0408372+03:00",\n\t"Size": %d,\n'
                 '\t"Dirty": %s\n}' % (len(data), "true" if dirty else "false"), encoding="utf-8")
    return f, m


async def test_stranded_uploads_from_old_cache_namespace_are_recovered(tmp_path, disk):
    """rclone her oturumda yeni bir ön bellek klasörü açar: kapanırken yüklenmemiş kalan
    dosyalar eskisinde sahipsiz kalıyordu. Açılışta (rclone başlamadan) Telegram'a yüklenir,
    eski klasörler silinir (ön bellek sınırına sayılmadan büyüyorlardı)."""
    from tgdisk.mount import recover_stranded
    cache = tmp_path / "cache"
    old = "：webdav{8ZPkM}"
    _cache_entry(cache, old, "klasor/kayip.bin", b"kurtarilacak" * 1000, dirty=True)
    _cache_entry(cache, old, "temiz.bin", b"zaten-yuklu", dirty=False)
    _cache_entry(cache, "：webdav{Br7ur}", "ikinci.bin", b"baska-oturum", dirty=True)
    await disk.mkdir("/klasor")
    got = await recover_stranded(cache, disk)
    assert sorted(got) == ["/ikinci.bin", "/klasor/kayip.bin"]
    out = tmp_path / "geri.bin"
    await disk.get("/klasor/kayip.bin", out)
    assert out.read_bytes() == b"kurtarilacak" * 1000
    assert "temiz.bin" not in [n.name for n in disk.ls("/")]   # temiz girdi zaten Telegram'da
    assert list((cache / "vfs").iterdir()) == [] and list((cache / "vfsMeta").iterdir()) == []


async def test_stranded_namespace_with_unreadable_meta_is_kept(tmp_path, disk):
    from tgdisk.mount import recover_stranded
    cache = tmp_path / "cache"
    ns = "：webdav{BOZUK}"
    _cache_entry(cache, ns, "iyi.bin", b"iyi-dosya", dirty=True)
    f, m = _cache_entry(cache, ns, "bilinmez.bin", b"belki-yuklenmemis", dirty=True)
    m.write_text("{bozuk", encoding="utf-8")
    assert await recover_stranded(cache, disk) == ["/iyi.bin"]
    assert f.exists() and m.exists()                    # okunamayan kayıt: silinmez


async def test_stranded_recovery_failure_keeps_entries(tmp_path, disk, monkeypatch):
    from tgdisk.mount import recover_stranded
    cache = tmp_path / "cache"
    f, m = _cache_entry(cache, "：webdav{X}", "a.bin", b"veri" * 10, dirty=True)

    async def boom(*a, **k):
        raise ConnectionError("telegram yok")
    monkeypatch.setattr(disk, "put_stream", boom)
    with pytest.raises(ConnectionError):
        await recover_stranded(cache, disk)
    assert f.exists() and m.exists()                    # sonraki açılışta yeniden denenir


async def test_stranded_recovery_creates_missing_folders_and_keeps_versions(tmp_path, disk):
    from tgdisk.mount import recover_stranded
    cache = tmp_path / "cache"
    old = "：webdav{AAAA}"
    await disk.mkdir("/a")
    src = tmp_path / "eski.txt"
    src.write_bytes(b"eski")
    await disk.put(src, "/a/dosya.txt")
    _cache_entry(cache, old, "a/dosya.txt", b"yeni-surum", dirty=True)
    _cache_entry(cache, old, "yeni/alt/x.txt", b"x" * 20, dirty=True)
    got = await recover_stranded(cache, disk)
    assert sorted(got) == ["/a/dosya.txt", "/yeni/alt/x.txt"]
    out = tmp_path / "o"
    await disk.get("/a/dosya.txt", out)
    assert out.read_bytes() == b"yeni-surum"            # eski sürüm çöp kutusunda kalır


async def test_stranded_recovery_with_no_cache_is_noop(tmp_path, disk):
    from tgdisk.mount import recover_stranded
    assert await recover_stranded(tmp_path / "yok", disk) == []


async def test_stranded_recovery_respects_daily_limit(tmp_path, disk):
    """Kapanışta kuyrukta kalanlar açılışta toptan gönderilmesin: sınır doluysa kayıt kalır."""
    import time as _t
    from tgdisk.config import Config
    from tgdisk.limit import Limiter
    from tgdisk.mount import recover_stranded
    lim = Limiter(disk.index, Config(gunluk_sinir_gb=1, gunluk_sinir_dosya=2000), tmp_path,
                  cache_dir=tmp_path)
    disk.index.record_upload(_t.time() - 60, 1024 ** 3)      # bugünkü sınır dolu
    cache = tmp_path / "cache"
    f, m = _cache_entry(cache, "：webdav{L}", "bekle.bin", b"v" * 100, dirty=True)
    assert await recover_stranded(cache, disk, limiter=lim) == []
    assert f.exists() and m.exists()
    (tmp_path / "toplu.json").write_text('{"secim": "risk", "zaman": %f}' % _t.time())
    assert await recover_stranded(cache, disk, limiter=lim) == ["/bekle.bin"]


async def test_recovered_file_never_replaces_a_newer_copy(tmp_path, disk):
    """Bekletilen eski kopya, kullanıcının sonradan kaydettiği yeni sürümün üstüne geçmez."""
    import os as _os
    from tgdisk.mount import recover_stranded
    cache = tmp_path / "cache"
    f, _ = _cache_entry(cache, "：webdav{N}", "a.txt", b"eski-icerik", dirty=True)
    _os.utime(f, (1_000_000, 1_000_000))                     # önbellekteki kopya eski
    src = tmp_path / "yeni.txt"
    src.write_bytes(b"yeni-icerik")
    await disk.put(src, "/a.txt")
    got = await recover_stranded(cache, disk)
    assert got == ["/a (kurtarılan).txt"]
    out = tmp_path / "o"
    await disk.get("/a.txt", out)
    assert out.read_bytes() == b"yeni-icerik"
    await disk.get("/a (kurtarılan).txt", out)
    assert out.read_bytes() == b"eski-icerik"


async def test_recovery_stops_between_files_on_stop_request(tmp_path, disk):
    from tgdisk.mount import recover_stranded, stop_file
    cache = tmp_path / "cache"
    f, m = _cache_entry(cache, "：webdav{S}", "x.bin", b"x" * 10, dirty=True)
    stop_file(tmp_path).write_text("")
    assert await recover_stranded(cache, disk, home=tmp_path) == []
    assert f.exists() and m.exists()


async def test_watch_returns_when_tray_quits(tmp_path, monkeypatch):
    import threading
    from tgdisk import mount

    async def stats(rc):
        return {"diskCache": {}}
    monkeypatch.setattr(mount, "_stats", stats)
    monkeypatch.setattr(mount, "WATCH_SECONDS", 0.01)
    quit_ev = threading.Event()
    quit_ev.set()

    class Proc:
        def poll(self):
            return None
    await asyncio.wait_for(mount._watch(Proc(), None, lambda m: None, tmp_path, "T:",
                                        quit_event=quit_ev), 3)


async def test_drain_waits_only_for_file_in_progress(tmp_path, monkeypatch):
    from tgdisk import mount

    async def stats(rc):
        return {"diskCache": {"uploadsInProgress": 0, "uploadsQueued": 40}}
    monkeypatch.setattr(mount, "_stats", stats)

    class Proc:
        def poll(self):
            return None
    import time as _t
    t0 = _t.monotonic()
    # _drain iptali yutar; wait_for zaman aşımı da "döndü" gibi görünür: süreyi ölç
    await asyncio.wait_for(mount._drain(Proc(), None, lambda m: None, tmp_path, "T:"), 3)
    assert _t.monotonic() - t0 < 1.5


@pytest.mark.windows
def test_missing_cache_disk_gives_clear_error(tmp_path, monkeypatch):
    from tgdisk.config import Config
    from tgdisk.mount import cache_dir_for
    cfg = Config(mount_cache_dir="Q:\\TgDisk-cache")
    monkeypatch.setattr("os.path.isdir", lambda p: False)
    with pytest.raises(MountError) as e:
        cache_dir_for(cfg, tmp_path)
    msg = str(e.value).splitlines()[0]
    assert "Q:" in msg and "Ayarlar" in msg and len(msg) <= 90


@pytest.mark.windows
def test_default_cache_dir_is_created(tmp_path):
    from tgdisk.config import Config
    from tgdisk.mount import cache_dir_for
    d = cache_dir_for(Config(mount_cache_dir=""), tmp_path)
    assert d == tmp_path / "cache" and d.is_dir()


def test_queued_bytes_counts_dirty_cache_entries(tmp_path):
    from tgdisk.mount import queued_bytes
    cache = tmp_path / "cache"
    assert queued_bytes(cache) == (0, 0)
    _cache_entry(cache, "：webdav{A}", "a/b.bin", b"x" * 1000, dirty=True)
    _cache_entry(cache, "：webdav{A}", "c.bin", b"y" * 50, dirty=True)
    _cache_entry(cache, "：webdav{A}", "temiz.bin", b"z" * 999, dirty=False)
    f, m = _cache_entry(cache, "：webdav{A}", "bozuk.bin", b"q", dirty=True)
    m.write_text("{bozuk", encoding="utf-8")
    assert queued_bytes(cache) == (1050, 2)


async def test_watch_feeds_limiter_and_reports_bulk_prompt_once(tmp_path, monkeypatch):
    from tgdisk import mount
    from tgdisk.config import Config
    from tgdisk.index import Index
    from tgdisk.limit import Limiter
    idx = Index(tmp_path / "i.db")
    lim = Limiter(idx, Config(gunluk_sinir_gb=1, gunluk_sinir_dosya=2000), tmp_path,
                  cache_dir=tmp_path)
    cache = tmp_path / "cache"
    _cache_entry(cache, "：webdav{A}", "buyuk.bin", b"x" * 10, dirty=True)
    monkeypatch.setattr(mount, "queued_bytes", lambda c: (3 * 1024 ** 3, 1))

    async def stats(rc):
        return {"diskCache": {"uploadsQueued": 1}}
    monkeypatch.setattr(mount, "_stats", stats)
    monkeypatch.setattr(mount, "WATCH_SECONDS", 0)
    seen = []

    def on_status(st):
        seen.append(st)
        if len(seen) == 3:
            mount.stop_file(tmp_path).write_text("")

    class Proc:
        def poll(self):
            return None
    await mount._watch(Proc(), None, lambda m: None, tmp_path, "T:", lambda: {},
                       limiter=lim, cache_dir=cache, on_status=on_status)
    idx.close()
    assert lim.queue_bytes == 3 * 1024 ** 3 and lim.queue_files == 1
    assert [s.get("toplu_sor", False) for s in seen] == [True, False, False]
    assert seen[0]["limit"]["mod"] == "guvenli" and seen[0]["pending"] == 1
    assert mount.read_status(tmp_path)["limit"]["mod"] == "guvenli"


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
