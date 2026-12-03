"""`tgdisk mount`: yerel WebDAV sunucusu + rclone mount ile Windows sürücüsü.

Akış:
  1. Kasa açılır (App), WebDAV sunucusu 127.0.0.1'de rastgele bir porta ve
     rastgele bir jetona bağlanır (aynı asyncio döngüsünde, Telethon ile birlikte).
  2. rclone pencere açmadan başlatılır (CREATE_NO_WINDOW). Jeton ve rc parolası
     komut satırına değil ortam değişkenlerine yazılır.
  3. rclone, yazılanları önce yerel ön belleğe alır ve arkada sunucuya PUT eder.
  4. Ctrl+C: bekleyen yükleme varsa bitmesi beklenir (ikinci Ctrl+C hemen kapatır;
     kalanlar rclone ön belleğinde durur ve sonraki açılışta gönderilir), sonra
     rclone kapatılır, sunucu durdurulur.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import glob
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx
import uvicorn

from .app import App
from .webdav import create_app


class MountError(Exception):
    pass


# ---------------------------------------------------------------- saf yardımcılar


def find_rclone(explicit: str | None) -> str:
    if explicit:
        if Path(explicit).is_file():
            return explicit
        raise MountError(f"rclone bulunamadı: {explicit}")
    if getattr(sys, "frozen", False):            # kurulum paketi: rclone.exe yanında gelir
        bundled = Path(sys.executable).with_name(
            "rclone.exe" if sys.platform == "win32" else "rclone")
        if bundled.is_file():
            return str(bundled)
    found = shutil.which("rclone")
    if found:
        return found
    base = os.environ.get("LOCALAPPDATA", "")
    hits = sorted(glob.glob(os.path.join(
        base, "Microsoft", "WinGet", "Packages", "Rclone.Rclone_*", "*", "rclone.exe")))
    if hits:
        return hits[-1]
    raise MountError("rclone kurulu değil. Kurmak için: winget install Rclone.Rclone")


def winfsp_installed() -> bool:
    if sys.platform != "win32":
        return True
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and Path(base, "WinFsp", "bin").exists():
            return True
    return False


def _recovered_name(index, remote: str) -> str:
    """'/k/a.txt' → '/k/a (kurtarılan).txt' (o da varsa sayı eklenir)."""
    parent, name = remote.rsplit("/", 1)
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext, dot = name, "", ""
    n = 1
    while True:
        tag = " (kurtarılan)" if n == 1 else f" (kurtarılan {n})"
        cand = f"{parent}/{stem}{tag}{dot}{ext}"
        if index.try_resolve(cand) is None:
            return cand
        n += 1


async def recover_stranded(cache_dir: Path, disk, say=print, limiter=None,
                           home: Path | None = None) -> list[str]:
    """rclone başlamadan önce çağrılır. rclone her oturumda yeni bir ön bellek klasörü
    (`:webdav{xxxx}`) açar; kapanırken Telegram'a gönderilmemiş dosyalar eski klasörde
    sahipsiz kalır ve eski klasörler ön bellek sınırına sayılmadan büyür. Bu yüzden: her
    eski klasördeki yüklenmemiş dosyayı Telegram'a yükler (aynı adlı dosya varsa yeni sürüm
    olur, eskisi çöp kutusuna gider), sonra klasörü siler. Dönüş: kurtarılan yollar."""
    meta_root = Path(cache_dir) / "vfsMeta"
    if not meta_root.is_dir():
        return []
    done: list[str] = []
    for ns in sorted(meta_root.iterdir()):
        if not ns.is_dir():
            continue
        keep = False                      # okunamayan kayıt varsa klasör silinmez
        for meta in sorted(p for p in ns.rglob("*") if p.is_file()):
            try:
                info = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                keep = True
                continue
            if not info.get("Dirty"):
                continue
            rel = meta.relative_to(ns)
            data = Path(cache_dir) / "vfs" / ns.name / rel
            if not data.is_file():
                continue
            if home is not None and stop_file(home).exists():
                return done               # kapatma istendi: kalanlar yerinde kalır
            if limiter is not None and limiter.allow(data.stat().st_size) > 0:
                keep = True               # günlük sınır dolu: sonraki açılışta sırası gelir
                continue
            remote = "/" + rel.as_posix()
            current = disk.index.try_resolve(remote)
            if current is not None and (current.is_dir
                                        or current.mtime >= data.stat().st_mtime):
                # o arada daha yeni bir kopya kaydedilmiş: üstüne geçme, yanına koy
                remote = _recovered_name(disk.index, remote)
            parent = remote.rsplit("/", 1)[0] or "/"
            if parent != "/":
                await disk.mkdir(parent, parents=True)
            with open(data, "rb") as f:
                await disk.put_stream(f, data.stat().st_size, remote, data.stat().st_mtime)
            data.unlink(missing_ok=True)
            meta.unlink(missing_ok=True)
            done.append(remote)
            say(f"Kurtarıldı (önceki oturumdan yüklenmemiş kalmıştı): {remote}")
        if not keep:                      # eski oturumun ön belleği: yer açılsın
            shutil.rmtree(Path(cache_dir) / "vfs" / ns.name, ignore_errors=True)
            shutil.rmtree(ns, ignore_errors=True)
    return done


def cache_dir_for(cfg, home: Path) -> Path:
    """Geçici dosya klasörü; seçilen disk takılı değilse anlaşılır bir hata (tepsi ilk
    satırı gösterir)."""
    if sys.platform != "win32":
        return _cache_dir_linux(cfg)
    if not cfg.mount_cache_dir:
        d = Path(home) / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d
    d = Path(cfg.mount_cache_dir)
    root = d.anchor or str(d)
    if not os.path.isdir(root):
        raise MountError(f"Geçici dosya diski {root.rstrip(chr(92))} yok; takın ya da "
                         "Ayarlar'dan başka disk seçin")
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise MountError(f"Geçici dosya klasörü açılamadı ({d}); Ayarlar'dan başka disk "
                         "seçin") from e
    return d


def _cache_dir_linux(cfg) -> Path:
    if not cfg.mount_cache_dir:
        base = os.environ.get("XDG_CACHE_HOME")
        d = (Path(base) if base else Path.home() / ".cache") / "tgdisk"
    else:
        d = Path(cfg.mount_cache_dir)
        if not d.parent.is_dir():            # seçilen disk (/media/...) takılı değil
            raise MountError(f"Geçici dosya diski {d.parent} yok; takın ya da Ayarlar'dan "
                             "başka disk seçin")
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise MountError(f"Geçici dosya klasörü açılamadı ({d}); Ayarlar'dan başka disk "
                         "seçin") from e
    return d


def queued_bytes(cache_dir: Path) -> tuple[int, int]:
    """rclone ön belleğinde Telegram'a henüz gönderilmemiş (Dirty) dosyaların toplamı."""
    meta_root = Path(cache_dir) / "vfsMeta"
    total = files = 0
    if not meta_root.is_dir():
        return 0, 0
    for meta in meta_root.rglob("*"):
        try:
            if not meta.is_file():
                continue
            info = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(info, dict) and info.get("Dirty"):
            total += int(info.get("Size") or 0)
            files += 1
    return total, files


def rclone_args(rclone: str, drive: str, cache_dir: Path, cache_size: str,
                rc_port: int, log_file: Path) -> list[str]:
    if sys.platform == "win32":
        # Gezgin çöp kutusu / gereksiz taramalar yok
        vol = ["--network-mode", "--volname", r"\\TgDisk\TgDisk"]
    else:
        vol = ["--volname", "TgDisk"]
    return [
        # rclone ön bellek klasörünü bağlantı ayarlarından (port, jeton) türetir: her oturumda
        # yeni bir klasör açılır. Eski oturumlarda yüklenmemiş kalanları recover_stranded alır.
        rclone, "mount", ":webdav:", drive,
        "--vfs-cache-mode", "full",          # yazılanlar önce yerel ön belleğe
        "--vfs-cache-max-size", cache_size,
        "--vfs-cache-max-age", "720h",
        "--vfs-write-back", "10s",
        "--cache-dir", str(cache_dir),
        *vol,
        "--transfers", "1",                 # Telegram'a tek tek yükle (hesap güvenliği)
        "--checkers", "2",
        "--timeout", "6h",                   # PUT cevabı, Telegram yüklemesi bitince gelir
        "--contimeout", "30s",
        "--dir-cache-time", "10s",           # Çöp Kutusu gibi sunucuda değişen listeler için
                                             # (sunucu yerel, listeleme ucuz)
        "--rc", "--rc-addr", f"127.0.0.1:{rc_port}",
        "--log-file", str(log_file), "--log-level", "NOTICE",
    ]


def rclone_env(base: dict, port: int, token: str, rc_user: str, rc_pass: str,
               config_file: Path) -> dict:
    env = dict(base)
    env.update({
        "RCLONE_CONFIG": str(config_file),
        "RCLONE_WEBDAV_URL": f"http://127.0.0.1:{port}",
        "RCLONE_WEBDAV_VENDOR": "other",
        "RCLONE_WEBDAV_BEARER_TOKEN": token,
        "RCLONE_RC_USER": rc_user,
        "RCLONE_RC_PASS": rc_pass,
    })
    return env


def stop_file(home: Path) -> Path:
    return home / "mount.stop"


def status_file(home: Path) -> Path:
    return home / "mount.status.json"


def read_status(home: Path) -> dict | None:
    try:
        return json.loads(status_file(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_status(home: Path, drive: str, pending: int, extra: dict | None = None) -> None:
    """Durum dosyası (`tgdisk status` okur). extra: eşitleme durumu (Sync.status())."""
    data = {"drive": drive, "pending": pending, "updated": time.time(), **(extra or {})}
    tmp = status_file(home).with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, status_file(home))


def launch_command(executable: str, frozen: bool) -> str:
    """Arka plan sürücüsünü başlatan komut satırı. Paketlenmiş kurulumda (exe) çalışan
    program sihirbaz olsa da komut yanındaki konsol programı tgdisk.exe'dir; geliştirme
    kurulumunda python.exe (pythonw değil: gizli konsol alt süreçlere miras kalır)."""
    if frozen:
        return f'"{Path(executable).with_name("tgdisk.exe")}" mount --background'
    exe = executable
    if exe.lower().endswith("pythonw.exe"):
        exe = exe[: -len("pythonw.exe")] + "python.exe"
    return f'"{exe}" -m tgdisk mount --background'


def launch_argv(executable: str, frozen: bool) -> list[str]:
    """Linux: arka plan sürücüsünü başlatan argümanlar (paketlenmişse yandaki tgdisk)."""
    if frozen:
        import posixpath
        return [posixpath.join(posixpath.dirname(executable), "tgdisk"), "mount", "--background"]
    return [executable, "-m", "tgdisk", "mount", "--background"]


def autostart_vbs(command: str) -> str:
    """Gizli başlatıcı (wscript + Run ..., 0, True; pencere açmaz). command: launch_command."""
    cmd = command.replace('"', '""')
    return ("' TgDisk: T: sürücüsünü Windows açılışında gizli başlatır.\r\n"
            "' Oluşturan: tgdisk autostart on   Kaldırmak için: tgdisk autostart off\r\n"
            "Option Explicit\r\n"
            "Dim sh, rc\r\n"
            'Set sh = CreateObject("WScript.Shell")\r\n'
            f'rc = sh.Run("{cmd}", 0, True)\r\n'
            "WScript.Quit rc\r\n")


def pending_uploads(stats: dict) -> int:
    dc = stats.get("diskCache") or {}
    return int(dc.get("uploadsInProgress", 0)) + int(dc.get("uploadsQueued", 0))


def bind_to_parent(proc: subprocess.Popen):
    """Windows: proc'u 'iş nesnesi'ne koyar; bu süreç nasıl kapanırsa kapansın (pencere
    çarpıyla kapatılsa bile) proc da kapanır. Dönen tutamaç açık tutulmalıdır."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _IO),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                            wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and \
        k32.AssignProcessToJobObject(job, int(proc._handle))
    return job if ok else None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Server(uvicorn.Server):
    """Ctrl+C'yi uvicorn değil biz yönetelim (önce bekleyen yüklemeler biter)."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


# ---------------------------------------------------------------- çalıştırma


async def run_mount(app: App, say=print, interactive: bool = True, on_status=None,
                    quit_event=None) -> None:
    cfg = app.cfg
    linux = sys.platform != "win32"
    if linux:
        from . import mount_linux
        from .config import mount_target
        if not mount_linux.fuse_installed():
            raise MountError("FUSE bulunamadı. TgDisk'i yeniden kurun (fuse3 paketi gerekir)")
        rclone = find_rclone(cfg.rclone_path)
        drive = mount_target(cfg)
        mount_linux.prepare_target(drive)
    else:
        if not winfsp_installed():
            raise MountError("WinFsp kurulu değil. Kurmak için: winget install WinFsp.WinFsp")
        rclone = find_rclone(cfg.rclone_path)
        drive = cfg.mount_drive.rstrip("\\/")
        if os.path.exists(drive + "\\"):
            raise MountError(f"{drive} sürücüsü zaten kullanımda")
    cache_dir = cache_dir_for(cfg, app.paths.home)
    from .limit import Limiter
    limiter = Limiter(app.index, cfg, app.paths.home, cache_dir=cache_dir)
    try:
        await recover_stranded(cache_dir, app.disk, say, limiter=limiter, home=app.paths.home)
    except Exception as e:  # noqa: BLE001 - girdiler yerinde kalır, sonraki açılışta yeniden
        say(f"Uyarı: önceki oturumdan kalan yüklemeler şimdi gönderilemedi ({e}); "
            "sonraki açılışta yeniden denenecek.")
    log_file = app.paths.home / "rclone.log"
    conf = app.paths.home / "rclone.conf"
    conf.touch(exist_ok=True)

    token = secrets.token_urlsafe(32)
    rc_user, rc_pass = "tgdisk", secrets.token_urlsafe(24)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    rc_port = _free_port()

    dav = create_app(app.disk, token, quota_total=cfg.mount_quota_gb * 1024 ** 3,
                     limiter=limiter)
    server = _Server(uvicorn.Config(dav, log_level="warning", access_log=False, lifespan="off"))
    server_task = asyncio.create_task(server.serve(sockets=[sock]))
    while not server.started:
        if server_task.done():
            server_task.result()
            raise MountError("WebDAV sunucusu başlamadı")
        await asyncio.sleep(0.05)

    flags = 0
    extra = {}
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        fn = mount_linux.die_with_parent_fn()               # TgDisk ölürse rclone da
        if fn is not None:
            extra["preexec_fn"] = fn
    proc = subprocess.Popen(
        rclone_args(rclone, drive, cache_dir, cfg.mount_cache_size, rc_port, log_file),
        env=rclone_env(os.environ, port, token, rc_user, rc_pass, conf),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags, **extra)
    atexit.register(_kill, proc)   # ikinci Ctrl+C ya da beklenmedik çıkışta sürücü kalmasın
    job = bind_to_parent(proc)     # pencere çarpıyla kapatılsa da rclone kalmasın
    if job is None and sys.platform == "win32":
        say("Uyarı: pencere çarpıyla kapatılırsa sürücü askıda kalabilir; Ctrl+C kullanın.")

    home = app.paths.home
    # eski durdurma isteği süreç başında silinir (cli); burada silinirse açılış sırasında
    # gelen gerçek istek kaybolurdu
    rc = httpx.AsyncClient(base_url=f"http://127.0.0.1:{rc_port}", auth=(rc_user, rc_pass),
                           timeout=10)
    sync_stop = asyncio.Event()
    sync_task = None

    def status() -> dict:
        return {**app.sync.status(), "wait_until": app.backend.wait_until()}

    try:
        await _wait_drive(proc, drive, log_file)
        _write_status(home, drive, 0, status())
        if app.index.sync_enabled:
            # Diğer bilgisayarlarla eşitleme: aynı döngüde, sürücüyü durdurmadan
            sync_task = asyncio.create_task(
                app.sync.run_forever(sync_stop, app.disk.flush_orphans))
        if interactive and linux:
            say(f"\n{drive} hazır. Dosya yöneticisinde açabilirsiniz.")
            say("Kapatmak için Ctrl+C'ye basın.\n")
        elif interactive:
            say(f"\n{drive} sürücüsü hazır. Dosya Gezgini'nde açabilirsiniz.")
            say("Kapatmak için bu pencerede Ctrl+C'ye basın (pencereyi kapatmayın).\n")
        else:
            say(f"{drive} sürücüsü hazır.")
        try:
            await _watch(proc, rc, say, home, drive, status, limiter=limiter,
                         cache_dir=cache_dir, on_status=on_status, quit_event=quit_event)
        except asyncio.CancelledError:
            pass
        await _drain(proc, rc, say, home, drive, status)
    finally:
        say("Sürücü kapatılıyor...")
        await _stop_rclone(proc, rc)
        if sync_task is not None:
            sync_stop.set()            # yüklemeler bitti: son değişiklikler de gitsin
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(sync_task, 30)
        await rc.aclose()
        server.should_exit = True
        with contextlib.suppress(Exception, asyncio.CancelledError):
            await asyncio.wait_for(server_task, 10)
        status_file(home).unlink(missing_ok=True)
        stop_file(home).unlink(missing_ok=True)
        if linux:
            if mount_linux.stale_or_ready(drive):   # rclone düzgün sökmediyse
                mount_linux.unmount(drive, lazy=True)
        else:
            notify_drive_removed(drive)
        say("Kapandı.")


def wait_message(until: float) -> str:
    """Telegram hız sınırı cezası için kullanıcıya gösterilen satır."""
    when = datetime.fromtimestamp(until)
    at = f"{when:%H:%M}" if when.date() == datetime.now().date() else f"{when:%d.%m %H:%M}"
    mins = max(1, round((until - time.time()) / 60))
    return (f"Telegram yüklemeyi {at}'e kadar bekletiyor (~{mins} dk): kısa sürede çok "
            "dosya gönderildi. Bekleme bitince kendiliğinden sürer; sık tekrarlanırsa hesap "
            "kısıtlanabilir, çok sayıda küçük dosyayı paketleyip yükleyin.")


async def _wait_drive(proc: subprocess.Popen, drive: str, log_file: Path) -> None:
    t0 = time.monotonic()
    if sys.platform == "win32":
        def up() -> bool:
            return os.path.exists(drive + "\\")
    else:
        from .mount_linux import ready

        def up() -> bool:
            return ready(drive)
    while not up():
        if proc.poll() is not None:
            raise MountError("rclone başlamadı:\n" + _log_tail(log_file))
        if time.monotonic() - t0 > 60:
            raise MountError(f"{drive} 60 sn içinde görünmedi:\n" + _log_tail(log_file))
        await asyncio.sleep(0.5)


async def _stats(rc: httpx.AsyncClient) -> dict | None:
    try:
        r = await rc.post("/vfs/stats")
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


WATCH_SECONDS = 2
QUEUE_SCAN_EVERY = 15          # ön bellek taraması ~30 sn'de bir (her turda değil)


async def _watch(proc: subprocess.Popen, rc: httpx.AsyncClient, say, home: Path,
                 drive: str, sync_status=lambda: {}, limiter=None, cache_dir: Path | None = None,
                 on_status=None, quit_event=None) -> None:
    """Sürücü açıkken: bekleyen yüklemeleri ve Telegram'ın bekletmesini gösterir;
    `tgdisk stop` isteği gelince döner. limiter verilirse rclone kuyruğu günlük sınıra
    beslenir; on_status (tepsi) her turda durum sözlüğünü alır."""
    last, told_wait, turn, queued = 0, 0.0, 0, (0, 0)
    while proc.poll() is None:
        if stop_file(home).exists() or (quit_event is not None and quit_event.is_set()):
            stop_file(home).unlink(missing_ok=True)
            say("Durdurma isteği alındı.")
            return
        st = await _stats(rc)
        if st is not None:
            n = pending_uploads(st)
            if n != last:
                say(f"  Telegram'a gönderilmeyi bekleyen dosya: {n}" if n
                    else "  Bekleyen yükleme yok, her şey Telegram'da.")
                last = n
        extra = sync_status()
        wait = extra.get("wait_until")
        if wait and wait > told_wait + 60:       # yeni ya da uzayan bekletme: bir kez söyle
            say(f"  {wait_message(wait)}")
            told_wait = wait
        if limiter is not None:
            if cache_dir is not None and turn % QUEUE_SCAN_EVERY == 0:
                queued = await asyncio.to_thread(queued_bytes, cache_dir)
            limiter.set_queue(queued[0], max(queued[1], last))
            extra = {**extra, "limit": limiter.state()}
            if limiter.should_prompt():
                extra["toplu_sor"] = True
                if on_status is None:
                    lim = extra["limit"]
                    say(f"  Toplu yükleme: {lim['bekleyen_gb']} GB / {lim['bekleyen_dosya']} "
                        f"dosya bekliyor. Güvenli hızda günde en çok {lim['sinir_gb']} GB "
                        f"yüklenir (yaklaşık {lim['tahmini_gun']} gün).")
        turn += 1
        _write_status(home, drive, last, {k: v for k, v in extra.items() if k != "toplu_sor"})
        if on_status is not None:
            with contextlib.suppress(Exception):          # tepsi hatası sürücüyü düşürmesin
                on_status({"drive": drive, "pending": last, **extra})
        await asyncio.sleep(WATCH_SECONDS)
    raise MountError("rclone beklenmedik şekilde kapandı; ayrıntı: rclone.log")


async def _drain(proc: subprocess.Popen, rc: httpx.AsyncClient, say, home: Path,
                 drive: str, sync_status=lambda: {}) -> None:
    """Şu anda Telegram'a gönderilmekte olan dosya bitene kadar bekler; kuyrukta bekleyenler
    ön bellekte kalır ve sonraki açılışta (günlük sınıra uyarak) gönderilir
    (`recover_stranded`). Ctrl+C ya da ikinci `tgdisk stop` vazgeçirir."""
    told = False
    try:
        while proc.poll() is None:
            if stop_file(home).exists():
                return
            st = await _stats(rc)
            n = int(((st or {}).get("diskCache") or {}).get("uploadsInProgress") or 0)
            _write_status(home, drive, pending_uploads(st) if st else 0, sync_status())
            if n == 0:
                return
            if not told:
                say(f"\n{n} dosya şu anda Telegram'a gönderiliyor; bitince kapanacak.")
                say("Hemen kapatmak için Ctrl+C'ye tekrar basın "
                    "(kalanlar sonraki açılışta gönderilir).")
                told = True
            await asyncio.sleep(2)
    except asyncio.CancelledError:
        return


async def _stop_rclone(proc: subprocess.Popen, rc: httpx.AsyncClient) -> None:
    if proc.poll() is None:
        with contextlib.suppress(httpx.HTTPError):
            await rc.post("/core/quit")
        for _ in range(30):
            if proc.poll() is not None:
                return
            await asyncio.sleep(0.5)
    _kill(proc)


def notify_drive_removed(drive: str) -> None:
    """Gezgin'e sürücünün kalktığını bildirir; yoksa 'bağlantısı kopmuş' simgesi kalır."""
    root = drive.rstrip("\\/") + "\\"
    if sys.platform != "win32" or os.path.exists(root):
        return
    import ctypes
    with contextlib.suppress(OSError, AttributeError):
        shell32 = ctypes.WinDLL("shell32")
        shell32.SHChangeNotify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p,
                                           ctypes.c_void_p]
        # SHCNE_DRIVEREMOVED, SHCNE_MEDIAREMOVED, SHCNE_NETUNSHARE; SHCNF_PATHW | SHCNF_FLUSH
        for ev in (0x80, 0x40, 0x400):
            shell32.SHChangeNotify(ev, 0x0005 | 0x1000, root, None)


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
        with contextlib.suppress(Exception):
            proc.wait(10)


def _log_tail(log_file: Path, n: int = 15) -> str:
    try:
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "(rclone.log okunamadı)"
    return "\n".join(lines[-n:])
