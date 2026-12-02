"""Komut satırı arayüzü.

    tgdisk init                 ilk kurulum (kasa, Telegram girişi, kanal)
    tgdisk join                 başka bilgisayardaki TgDisk'e katıl (aynı dosyalar)
    tgdisk kurulum-kodu         diğer bilgisayarın kurulum sihirbazı için kod
    tgdisk login                Telegram oturumunu yeniden aç
    tgdisk info                 kullanım özeti
    tgdisk mount                T: sürücüsü olarak bağla (Ctrl+C ile kapanır)
    tgdisk remember / forget    bu bilgisayarda parolayı hatırla / unut
    tgdisk status / stop        sürücü durumu / yüklemeler bitince kapat
    tgdisk autostart on|off     Windows açılışında sürücüyü gizli başlat
    tgdisk ls [yol] [-l]        listele
    tgdisk mkdir [-p] yol       klasör oluştur
    tgdisk put [-r] yerel uzak  yükle
    tgdisk get [-r] uzak yerel  indir
    tgdisk mv kaynak hedef      taşı / yeniden adlandır
    tgdisk rm [-r] yol          çöp kutusuna at
    tgdisk trash                çöp kutusunu listele
    tgdisk restore ID           çöpten geri al
    tgdisk empty-trash [ID..]   çöpü kalıcı boşalt (Telegram'dan siler)
    tgdisk verify [--deep]      bütünlük kontrolü
    tgdisk passwd               parolayı değiştir

Parola her çalıştırmada sorulur; otomasyon için TGDISK_PASSWORD ortam
değişkeni kullanılabilir.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from . import __version__, crypto
from .app import App, AppError, read_vault, save_session, write_vault
from .backends.base import BackendError
from .config import Config, Paths, default_home, save_config
from .core import DiskError
from .index import IndexError_, Node, norm_path
from .remember import forget, load_remembered, save_remembered

# -------------------------------------------------------------------- yardımcılar


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def normalize_phone(raw: str) -> str:
    """Telefonu Telegram'ın istediği uluslararası biçime (+905321234567) çevirir.

    Türkiye numaraları ülke kodu olmadan da kabul edilir (0532..., 532..., 90532...,
    0090532...). Başka ülkelerin numaraları '+' ile yazılmalıdır.
    """
    s = raw.strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    if s.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if digits.startswith("00") and 8 <= len(digits) - 2 <= 15:
        return "+" + digits[2:]
    if len(digits) == 12 and digits.startswith("905"):
        return "+" + digits
    if len(digits) == 11 and digits.startswith("05"):
        return "+90" + digits[1:]
    if len(digits) == 10 and digits.startswith("5"):
        return "+90" + digits
    raise ValueError("Numarayı 0532 123 45 67 ya da ülke koduyla (+90...) yazın")


def ask_phone() -> str:
    while True:
        try:
            phone = normalize_phone(input("  Telefon (ör. 0532 123 45 67): "))
        except ValueError as e:
            print(f"  {e}")
            continue
        print(f"  Kullanılacak numara: {phone}")
        return phone


class Progress:
    def __init__(self, label: str):
        self.label = label
        self.t0 = time.monotonic()
        self.last = 0.0

    def __call__(self, done: int, total: int) -> None:
        now = time.monotonic()
        if done >= total:
            if getattr(self, "_finished", False):
                return
            self._finished = True
        elif now - self.last < 0.2:
            return
        self.last = now
        pct = 100 * done / total if total else 100
        speed = done / max(now - self.t0, 1e-6)
        sys.stderr.write(f"\r  {self.label}: {pct:5.1f}%  {human(done)}/{human(total)}"
                         f"  {human(speed)}/s   ")
        sys.stderr.flush()

    def end(self) -> None:
        sys.stderr.write("\n")


def ask_password(confirm: bool = False, prompt: str = "Parola: ") -> str:
    env = os.environ.get("TGDISK_PASSWORD")
    if env:
        return env
    while True:
        p1 = getpass.getpass(prompt)
        if not confirm:
            return p1
        if len(p1) < 10:
            print("Parola en az 10 karakter olmalı.")
            continue
        if getpass.getpass("Parola (tekrar): ") != p1:
            print("Parolalar uyuşmuyor.")
            continue
        return p1


def fmt_time(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


# -------------------------------------------------------------------- komutlar

async def cmd_init(args, paths: Paths) -> None:
    if paths.vault.exists() and not args.force:
        raise AppError(f"Zaten kurulmuş: {paths.home} (yeniden kurmak için --force)")
    paths.ensure()
    cfg = Config(backend=args.backend)
    if args.blocks_per_part:
        cfg.blocks_per_part = args.blocks_per_part
    if args.backend == "local":
        cfg.local_store = str(Path(args.store or (paths.home / "store")).resolve())
    else:
        _ask_api(cfg)

    print("\nTgDisk parolası belirleyin. Bu parola olmadan dosyalarınız açılamaz.")
    password = ask_password(confirm=True)
    print("Anahtar türetiliyor...")
    vault, master, recovery = crypto.create_vault(password)

    print("\n" + "=" * 64)
    print("  KURTARMA ANAHTARI (parolanızı unutursanız tek çareniz bu):\n")
    print("  " + recovery)
    print("\n  Kâğıda yazın ya da şifre yöneticinize kaydedin. Bir daha gösterilmez.")
    print("=" * 64)
    if not args.yes:
        while input("Kaydettiyseniz 'tamam' yazın: ").strip().lower() != "tamam":
            pass

    write_vault(paths, vault)
    save_config(paths, cfg)

    if cfg.backend == "telegram":
        await _telegram_setup(paths, cfg, master, create_channel=True)
    print(f"\nKurulum tamam. Veri klasörü: {paths.home}")


def _ask_api(cfg: Config) -> None:
    from .setupcode import SetupCodeError, validate_api
    print("Telegram API bilgileri (my.telegram.org > API development tools):")
    while True:
        raw = input("  API ID (yalnızca rakam): ").strip()
        try:
            cfg.api_id = validate_api(raw, "0" * 32)[0]
            break
        except SetupCodeError as e:
            print(f"  {e}")
    while True:
        raw = input("  API hash (32 karakter): ").strip()
        try:
            cfg.api_hash = validate_api("0", raw)[1]
            break
        except SetupCodeError as e:
            print(f"  {e} Tekrar deneyin.")


async def cmd_setup_code(args, paths: Paths) -> None:
    """Diğer bilgisayarın kurulum sihirbazına yapıştırılacak kodu gösterir. Dosya yazmaz."""
    from .config import load_config
    from .setupcode import make_code
    cfg = load_config(paths)
    if cfg.backend != "telegram" or not cfg.api_id or not cfg.api_hash:
        raise AppError("Kurulum kodu yalnız Telegram'a bağlı kurulumda alınabilir.")
    print("Kurulum kodu:\n")
    print(f"    {make_code(cfg.api_id, cfg.api_hash, cfg.channel_id)}\n")
    print("Bu kodu diğer bilgisayardaki TgDisk Kurulum Sihirbazı'nda 'Kurulum kodu' "
          "kutusuna yapıştırın.")
    print("Kod API bilgilerinizi içerir; hesabınıza ve dosyalarınıza erişim vermez. "
          "Yalnız kendinize gönderin, kurulumdan sonra silin.")


# -------------------------------------------------------------------- katılma (ikinci bilgisayar)

async def join_from_backend(paths: Paths, cfg: Config, backend, unlock) -> bytes:
    """Var olan kanala katılır: sabitlenmiş kasayı indirir, unlock(kasa) ile ana anahtarı açar,
    dizini anlık görüntüden kurar; en son kasa ve ayarları yazar. Hata olursa hiçbir şey
    bırakmaz. Ana anahtarı döner."""
    import hashlib
    import json
    import uuid
    from .index import Index
    from .sync.engine import VAULT_EXT, Sync, SyncError
    doc = await backend.pinned()
    if doc is None or not doc.name.endswith(VAULT_EXT):
        raise AppError("Bu kanalda TgDisk kasası yok. Önce asıl bilgisayarda TgDisk'in yeni "
                       "sürümünü bir kez açın (tgdisk info yeterli).")
    data = await backend.download(doc.msg_id)
    master = unlock(json.loads(data))          # yanlış parola: WrongPassword, hiçbir şey yazılmadı
    paths.ensure()
    index = Index(paths.index)
    try:
        index.set_meta("sync_device", uuid.uuid4().hex)
        try:
            await Sync(index, backend, master, paths.tmp).bootstrap()
        except SyncError as e:
            raise AppError(str(e)) from e
        index.set_meta("sync_vault_msg", str(doc.msg_id))
        index.set_meta("sync_vault_sha", hashlib.sha256(data).hexdigest())
    except BaseException:
        index.close()
        for suffix in ("", "-wal", "-shm"):
            Path(str(paths.index) + suffix).unlink(missing_ok=True)
        raise
    index.close()
    tmp = paths.vault.with_suffix(".tmp")
    tmp.write_bytes(data)                       # birebir aynı bayt: yeniden yayımlanmasın
    os.replace(tmp, paths.vault)
    save_config(paths, cfg)
    return master


def _unlock_prompt(use_recovery: bool):
    def unlock(vault: dict) -> bytes:
        for attempt in range(3):
            try:
                if use_recovery:
                    return crypto.unlock_vault_with_recovery(vault, input("Kurtarma anahtarı: "))
                return crypto.unlock_vault(
                    vault, getpass.getpass("TgDisk parolası (asıl bilgisayardaki): "))
            except crypto.WrongPassword:
                if attempt == 2:
                    raise
                print("  Yanlış, tekrar deneyin.")
        raise AssertionError("ulaşılmaz")
    return unlock


def _yes(question: str) -> bool:
    return input(question).strip().lower() in ("e", "evet", "y", "yes")


async def cmd_join(args, paths: Paths) -> None:
    if paths.vault.exists() or paths.index.exists():
        raise AppError(f"Bu bilgisayarda TgDisk zaten kurulu: {paths.home}. Katılma yalnızca "
                       "yeni kurulumda yapılır.")
    cfg = Config(backend=args.backend)
    tg = None
    if args.backend == "local":
        if not args.store:
            raise AppError("Yerel denemede --store klasörü gerekli")
        from .backends.local import LocalBackend
        cfg.local_store = str(Path(args.store).resolve())
        backend = LocalBackend(cfg.local_store)
    else:
        from .backends.telegram import TelegramBackend
        print("Başka bir bilgisayardaki TgDisk'e katılma.\n")
        _ask_api(cfg)
        tg = backend = TelegramBackend(cfg.api_id, cfg.api_hash, "")
        print("\nTelegram girişi (asıl bilgisayardaki hesabın aynısı).")
        name = await tg.login_interactive(
            phone=ask_phone,
            code=lambda: input("  Telegram'dan gelen kod: ").strip(),
            password=lambda: getpass.getpass("  İki adımlı doğrulama parolası: "),
        )
        print(f"  Giriş yapıldı: {name}")
    try:
        if tg is not None:
            channels = await tg.owned_channels()
            if not channels:
                raise AppError("Bu hesapta size ait bir kanal bulunamadı.")
            print("\nKanallarınız:")
            for i, (_cid, _ah, title) in enumerate(channels, 1):
                print(f"  {i}) {title}")
            while True:
                raw = input("TgDisk'in kullandığı kanalın numarası: ").strip()
                if raw.isdigit() and 1 <= int(raw) <= len(channels):
                    break
            cid, ah, title = channels[int(raw) - 1]
            cfg.channel_id, cfg.channel_access_hash, cfg.channel_title = cid, ah, title
            tg.channel_id, tg.channel_access_hash = cid, ah
        print("\nKasa indiriliyor...")
        master = await join_from_backend(paths, cfg, backend, _unlock_prompt(args.recovery))
        if tg is not None:
            save_session(paths, master, tg.client.session.save())
    finally:
        if tg is not None:
            await tg.close()
    print(f"\nKatılma tamam. Dosyalar bu bilgisayarda da görünüyor. Veri klasörü: {paths.home}")
    if sys.platform == "win32" and _yes("Bu bilgisayarda parola hatırlansın mı? (e/h): "):
        save_remembered(paths, master, read_vault(paths))
        if paths.home.resolve() != default_home().resolve():
            # Açılış kaydı tek: deneme / ikinci veri klasörü asıl kurulumun T:'sini ezmesin
            print("Not: varsayılan dışı veri klasörü; Windows açılışı ayarına dokunulmadı.")
        elif _yes("T: sürücüsü Windows açılışında kendiliğinden gelsin mi? (e/h): "):
            await cmd_autostart(argparse.Namespace(state="on", now=True), paths)


async def _telegram_setup(paths: Paths, cfg: Config, master: bytes, create_channel: bool) -> None:
    from .backends.telegram import CHANNEL_TITLE, TelegramBackend
    be = TelegramBackend(cfg.api_id, cfg.api_hash, "",
                         channel_id=cfg.channel_id, channel_access_hash=cfg.channel_access_hash,
                         on_session_change=lambda s: save_session(paths, master, s))
    print("\nTelegram girişi (TgDisk için ayrı bir hesap kullanmanız önerilir).")
    name = await be.login_interactive(
        phone=ask_phone,
        code=lambda: input("  Telegram'dan gelen kod: ").strip(),
        password=lambda: getpass.getpass("  İki adımlı doğrulama parolası: "),
    )
    print(f"  Giriş yapıldı: {name}")
    if create_channel and cfg.channel_id is None:
        title = cfg.channel_title or CHANNEL_TITLE
        cid, ah = await be.create_channel(title)
        cfg.channel_id, cfg.channel_access_hash = cid, ah
        save_config(paths, cfg)
        print(f"  Özel kanal oluşturuldu: {title} (adını Telegram'dan değiştirebilirsiniz)")
    await be.close()


async def cmd_login(args, paths: Paths) -> None:
    from .config import load_config
    cfg = load_config(paths)
    if cfg.backend != "telegram":
        raise AppError("Bu kurulum Telegram kullanmıyor")
    master = unlock_master(paths)
    await _telegram_setup(paths, cfg, master, create_channel=cfg.channel_id is None)


async def cmd_passwd(args, paths: Paths) -> None:
    vault = read_vault(paths)
    if args.recovery:
        master = crypto.unlock_vault_with_recovery(vault, input("Kurtarma anahtarı: "))
    else:
        master = crypto.unlock_vault(vault, getpass.getpass("Mevcut parola: "))
    print("Yeni parola:")
    new = ask_password(confirm=True)
    write_vault(paths, crypto.change_password(vault, master, new))
    print("Parola değiştirildi.")


def unlock_master(paths: Paths) -> bytes:
    """Bu bilgisayarda hatırlanan anahtar varsa onu, yoksa parolayı sorup açılan anahtarı döner."""
    vault = read_vault(paths)
    master = load_remembered(paths, vault)
    if master is None:
        master = crypto.unlock_vault(vault, ask_password())
    return master


async def cmd_remember(args, paths: Paths) -> None:
    vault = read_vault(paths)
    master = crypto.unlock_vault(vault, ask_password())
    save_remembered(paths, master, vault)
    print("Tamam. Bu bilgisayarda, bu Windows kullanıcısıyla artık parola sorulmayacak.")
    print("Geri almak için: tgdisk forget")


async def cmd_forget(args, paths: Paths) -> None:
    if forget(paths):
        print("Hatırlanan anahtar silindi; artık her seferinde parola sorulacak.")
    else:
        print("Zaten hatırlanan bir anahtar yoktu.")


async def with_app(paths: Paths, fn):
    app = await App.open(paths, master=unlock_master(paths))
    try:
        return await fn(app)
    finally:
        await app.close()


def _print_nodes(nodes: list[Node], long: bool) -> None:
    for n in nodes:
        name = n.name + ("/" if n.is_dir else "")
        if long:
            size = "-" if n.is_dir else human(n.size)
            print(f"{fmt_time(n.mtime)}  {size:>10}  {name}")
        else:
            print(name)


async def cmd_ls(args, paths: Paths) -> None:
    async def run(app: App):
        _print_nodes(app.disk.ls(args.path), args.long)
    await with_app(paths, run)


async def cmd_mount(args, paths: Paths) -> None:
    from .mount import run_mount
    from .config import load_config
    cfg = load_config(paths)
    if args.drive:
        cfg.mount_drive = args.drive
    if args.cache_dir:
        cfg.mount_cache_dir = args.cache_dir
    if args.drive or args.cache_dir:
        save_config(paths, cfg)

    async def run(app: App):
        await run_mount(app, interactive=not args.background)

    if not args.background:
        await with_app(paths, run)
        return
    await _mount_background(paths, run)


async def _mount_background(paths: Paths, run) -> None:
    """Penceresiz çalışma (Windows açılışı): çıktı mount.log'a, hata olursa yeniden dener."""
    from .app import AlreadyRunning
    log_path = paths.home / "mount.log"
    if log_path.exists() and log_path.stat().st_size > 1024 * 1024:
        log_path.replace(log_path.with_suffix(".log.old"))
    log = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log

    def stamp(msg: str) -> None:
        print(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}")

    stamp("başlatılıyor")
    vault = read_vault(paths)
    master = load_remembered(paths, vault)
    if master is None:
        stamp("Hatırlanan parola yok; pencereli 'tgdisk remember' gerekli. Çıkılıyor.")
        return
    while True:
        try:
            app = await App.open(paths, master=master)
        except AlreadyRunning:
            stamp("Zaten çalışıyor; bu kopya çıkıyor.")
            return
        except Exception as e:  # noqa: BLE001 - ağ henüz hazır olmayabilir
            stamp(f"açılamadı ({e!r}); 30 sn sonra yeniden denenecek")
            await asyncio.sleep(30)
            continue
        try:
            await run(app)
            stamp("durduruldu")
            return
        except Exception as e:  # noqa: BLE001 - sürücü koptu: yeniden bağla
            stamp(f"sürücü durdu ({e!r}); 30 sn sonra yeniden açılacak")
        finally:
            await app.close()
        await asyncio.sleep(30)


async def cmd_status(args, paths: Paths) -> None:
    from .mount import read_status
    st = read_status(paths.home)
    if st is None or not _is_running(paths):
        print("Sürücü kapalı.")
        return
    print(f"{st['drive']} sürücüsü açık.")
    n = st.get("pending", 0)
    print(f"Telegram'a gönderilmeyi bekleyen dosya: {n}" if n
          else "Bekleyen yükleme yok, her şey Telegram'da.")
    wait = st.get("wait_until")
    if wait and wait > time.time():
        from .mount import wait_message
        print(wait_message(wait))
    if "sync_unsent" in st:                      # eşitleme açık
        last = st.get("sync_last")
        print(f"Son eşitleme: {datetime.fromtimestamp(last):%H:%M}" if last
              else "Henüz eşitlenmedi.")
        if st.get("sync_unsent"):
            print(f"Diğer bilgisayarlara gönderilmeyi bekleyen değişiklik: {st['sync_unsent']}")
        if st.get("sync_error"):
            print(f"Eşitleme sorunu: {st['sync_error']} (kendiliğinden yeniden denenecek)")


async def cmd_stop(args, paths: Paths) -> None:
    from .mount import read_status, stop_file
    if read_status(paths.home) is None or not _is_running(paths):
        print("Sürücü zaten kapalı.")
        return
    stop_file(paths.home).touch()
    print("Durdurma isteği gönderildi; bekleyen yüklemeler bitince kapanacak...")
    last = None
    while _is_running(paths):
        st = read_status(paths.home)
        n = st.get("pending", 0) if st else 0
        if n and n != last:
            print(f"  gönderilmeyi bekleyen dosya: {n}")
            last = n
        await asyncio.sleep(1)
    print("Sürücü kapandı.")


def _is_running(paths: Paths) -> bool:
    from .app import AlreadyRunning, InstanceLock
    lock = InstanceLock(paths.home / "tgdisk.lock")
    try:
        lock.acquire()
    except AlreadyRunning:
        return True
    lock.release()
    return False


async def cmd_autostart(args, paths: Paths) -> None:
    if sys.platform != "win32":
        raise AppError("Otomatik başlatma yalnızca Windows'ta")
    import subprocess
    import winreg
    from .mount import autostart_vbs
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    vbs = paths.home / "tgdisk-mount.vbs"
    if args.state == "off":
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as k:
            try:
                winreg.DeleteValue(k, "TgDisk")
            except FileNotFoundError:
                pass
        vbs.unlink(missing_ok=True)
        print("Otomatik başlatma kapatıldı. Açık sürücüyü kapatmak için: tgdisk stop")
        return
    vbs_text = autostart_vbs(sys.executable)
    vbs.write_bytes(vbs_text.encode("cp1254", errors="replace"))
    command = f'wscript.exe //B //Nologo "{vbs}"'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "TgDisk", 0, winreg.REG_SZ, command)
    print("Otomatik başlatma açıldı: Windows açılınca sürücü pencere açmadan hazır olur.")
    if args.now and not _is_running(paths):
        # Başlatan terminal/oturum kapansa da yaşasın: mümkünse iş nesnesinden ayrıl.
        # (DETACHED_PROCESS kullanılmaz: alt süreçler pencere açardı.)
        base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(["wscript.exe", "//B", "//Nologo", str(vbs)],
                             creationflags=base | subprocess.CREATE_BREAKAWAY_FROM_JOB)
        except OSError:
            subprocess.Popen(["wscript.exe", "//B", "//Nologo", str(vbs)], creationflags=base)
        print("Sürücü şimdi de arka planda başlatıldı (birkaç saniye içinde görünür).")


async def cmd_info(args, paths: Paths) -> None:
    async def run(app: App):
        u = app.index.usage()
        print(f"Arka uç     : {app.cfg.backend}")
        print(f"Dosya       : {u['files']}  ({human(u['bytes'])})")
        print(f"Klasör      : {u['dirs']}")
        print(f"Çöp kutusu  : {u['trash_files']} dosya ({human(u['trash_bytes'])})")
        print(f"Parça boyutu: {human(app.cfg.part_size)}")
        print(f"Veri klasörü: {paths.home}")
    await with_app(paths, run)


async def cmd_mkdir(args, paths: Paths) -> None:
    async def run(app: App):
        await app.disk.mkdir(args.path, parents=args.parents)
    await with_app(paths, run)


async def cmd_put(args, paths: Paths) -> None:
    async def run(app: App):
        src = Path(args.local)
        dest = norm_path(args.remote)
        target = app.index.try_resolve(dest)
        if target is not None and target.is_dir:
            dest = norm_path(f"{dest}/{src.name}")
        if src.is_dir():
            if not args.recursive:
                raise AppError(f"{src} bir klasör (klasör için -r)")
            await _put_tree(app, src, dest)
        else:
            await _put_one(app, src, dest)
    await with_app(paths, run)


async def _put_one(app: App, src: Path, dest: str) -> None:
    p = Progress(src.name)
    try:
        await app.disk.put(src, dest, progress=p)
    finally:
        p.end()


async def _put_tree(app: App, src: Path, dest: str) -> None:
    await app.disk.mkdir(dest, parents=True)
    for root, dirs, files in os.walk(src):
        rel = Path(root).relative_to(src).as_posix()
        rdir = dest if rel == "." else norm_path(f"{dest}/{rel}")
        for d in dirs:
            await app.disk.mkdir(f"{rdir}/{d}", parents=True)
        for f in files:
            await _put_one(app, Path(root) / f, f"{rdir}/{f}")


async def cmd_get(args, paths: Paths) -> None:
    async def run(app: App):
        node = app.disk.stat(args.remote)
        dst = Path(args.local)
        if node.is_dir:
            if not args.recursive:
                raise AppError(f"{norm_path(args.remote)} bir klasör (klasör için -r)")
            if dst.exists() and dst.is_dir():
                dst = dst / (node.name or "TgDisk")
            await _get_tree(app, norm_path(args.remote), dst)
        else:
            if dst.is_dir():
                dst = dst / node.name
            await _get_one(app, norm_path(args.remote), dst)
    await with_app(paths, run)


async def _get_one(app: App, remote: str, dst: Path) -> None:
    p = Progress(Path(remote).name)
    try:
        await app.disk.get(remote, dst, progress=p)
    finally:
        p.end()


async def _get_tree(app: App, remote: str, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for n in app.disk.ls(remote):
        child = f"{remote.rstrip('/')}/{n.name}"
        if n.is_dir:
            await _get_tree(app, child, dst / n.name)
        else:
            await _get_one(app, child, dst / n.name)


async def cmd_mv(args, paths: Paths) -> None:
    async def run(app: App):
        await app.disk.mv(args.src, args.dst, overwrite=args.force)
    await with_app(paths, run)


async def cmd_rm(args, paths: Paths) -> None:
    async def run(app: App):
        for p in args.paths:
            await app.disk.rm(p, recursive=args.recursive)
    await with_app(paths, run)


async def cmd_trash(args, paths: Paths) -> None:
    async def run(app: App):
        items = app.index.trash()
        if not items:
            print("Çöp kutusu boş.")
            return
        print(f"{'ID':>6}  {'Silinme':16}  {'Boyut':>10}  Yol")
        for n in items:
            size = "-" if n.is_dir else human(n.size)
            print(f"{n.id:>6}  {fmt_time(n.deleted_at)}  {size:>10}  {app.index.path_of(n.id)}"
                  + ("/" if n.is_dir else ""))
    await with_app(paths, run)


async def cmd_restore(args, paths: Paths) -> None:
    async def run(app: App):
        for i in args.ids:
            n = await app.disk.restore(i)
            print(f"Geri alındı: {app.index.path_of(n.id)}")
    await with_app(paths, run)


async def cmd_empty_trash(args, paths: Paths) -> None:
    async def run(app: App):
        if not args.yes:
            what = "seçilen kayıtlar" if args.ids else "tüm çöp kutusu"
            if input(f"{what} Telegram'dan kalıcı silinecek. Emin misiniz? (evet/hayır) ").strip().lower() != "evet":
                print("Vazgeçildi.")
                return
        n = await app.disk.empty_trash(args.ids or None)
        print(f"{n} parça kalıcı silindi.")
    await with_app(paths, run)


async def cmd_verify(args, paths: Paths) -> None:
    async def run(app: App):
        probs = await app.disk.verify(deep=args.deep,
                                      progress=lambda p: sys.stderr.write(f"\r  denetleniyor: {p[:60]:60}"))
        sys.stderr.write("\n")
        if not probs:
            print("Sorun yok.")
            return
        for pr in probs:
            where = f" (parça {pr.part})" if pr.part is not None else ""
            print(f"HATA {pr.path}{where}: {pr.problem}")
        sys.exit(2)
    await with_app(paths, run)


# -------------------------------------------------------------------- giriş noktası

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tgdisk", description="Telegram tabanlı şifreli disk")
    ap.add_argument("--version", action="version", version=f"tgdisk {__version__}")
    ap.add_argument("--home", help="veri klasörü (varsayılan: %%LOCALAPPDATA%%\\TgDisk)")
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("init", help="ilk kurulum")
    p.add_argument("--backend", choices=["telegram", "local"], default="telegram")
    p.add_argument("--store", help="local arka uç için depolama klasörü")
    p.add_argument("--blocks-per-part", type=int, help=argparse.SUPPRESS)
    p.add_argument("--force", action="store_true")
    p.add_argument("--yes", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_init)

    p = sp.add_parser("join", help="başka bilgisayardaki TgDisk'e katıl (aynı dosyalar)")
    p.add_argument("--backend", choices=["telegram", "local"], default="telegram")
    p.add_argument("--store", help="local arka uç için depolama klasörü")
    p.add_argument("--recovery", action="store_true", help="parola yerine kurtarma anahtarıyla")
    p.set_defaults(fn=cmd_join)

    sp.add_parser("kurulum-kodu", help="diğer bilgisayarın kurulum sihirbazı için kod göster"
                  ).set_defaults(fn=cmd_setup_code)
    sp.add_parser("login", help="Telegram oturumunu yeniden aç").set_defaults(fn=cmd_login)

    p = sp.add_parser("passwd", help="parolayı değiştir")
    p.add_argument("--recovery", action="store_true", help="kurtarma anahtarıyla")
    p.set_defaults(fn=cmd_passwd)

    sp.add_parser("info", help="kullanım özeti").set_defaults(fn=cmd_info)
    sp.add_parser("remember", help="bu bilgisayarda parolayı hatırla (Windows DPAPI)"
                  ).set_defaults(fn=cmd_remember)
    sp.add_parser("forget", help="hatırlanan parolayı sil").set_defaults(fn=cmd_forget)

    p = sp.add_parser("mount", help="Windows sürücüsü olarak bağla (rclone + WinFsp)")
    p.add_argument("--drive", help="sürücü harfi, ör. T: (kaydedilir)")
    p.add_argument("--cache-dir", help="yerel ön bellek klasörü (kaydedilir)")
    p.add_argument("--background", action="store_true",
                   help="penceresiz çalış (Windows açılışı için), çıktı mount.log'a")
    p.set_defaults(fn=cmd_mount)
    sp.add_parser("status", help="sürücü açık mı, bekleyen yükleme var mı").set_defaults(
        fn=cmd_status)
    sp.add_parser("stop", help="sürücüyü yüklemeler bitince kapat").set_defaults(fn=cmd_stop)
    p = sp.add_parser("autostart", help="Windows açılışında sürücüyü gizli başlat")
    p.add_argument("state", choices=["on", "off"])
    p.add_argument("--now", action="store_true", help="şimdi de başlat")
    p.set_defaults(fn=cmd_autostart)

    p = sp.add_parser("ls", help="listele")
    p.add_argument("path", nargs="?", default="/")
    p.add_argument("-l", "--long", action="store_true")
    p.set_defaults(fn=cmd_ls)

    p = sp.add_parser("mkdir", help="klasör oluştur")
    p.add_argument("path")
    p.add_argument("-p", "--parents", action="store_true")
    p.set_defaults(fn=cmd_mkdir)

    p = sp.add_parser("put", help="yükle")
    p.add_argument("local")
    p.add_argument("remote")
    p.add_argument("-r", "--recursive", action="store_true")
    p.set_defaults(fn=cmd_put)

    p = sp.add_parser("get", help="indir")
    p.add_argument("remote")
    p.add_argument("local")
    p.add_argument("-r", "--recursive", action="store_true")
    p.set_defaults(fn=cmd_get)

    p = sp.add_parser("mv", help="taşı / yeniden adlandır")
    p.add_argument("src")
    p.add_argument("dst")
    p.add_argument("-f", "--force", action="store_true", help="hedefin üzerine yaz")
    p.set_defaults(fn=cmd_mv)

    p = sp.add_parser("rm", help="çöp kutusuna at")
    p.add_argument("paths", nargs="+")
    p.add_argument("-r", "--recursive", action="store_true")
    p.set_defaults(fn=cmd_rm)

    sp.add_parser("trash", help="çöp kutusunu listele").set_defaults(fn=cmd_trash)

    p = sp.add_parser("restore", help="çöpten geri al")
    p.add_argument("ids", nargs="+", type=int)
    p.set_defaults(fn=cmd_restore)

    p = sp.add_parser("empty-trash", help="çöpü kalıcı boşalt")
    p.add_argument("ids", nargs="*", type=int)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(fn=cmd_empty_trash)

    p = sp.add_parser("verify", help="bütünlük kontrolü")
    p.add_argument("--deep", action="store_true", help="her dosyayı indirip SHA-256 karşılaştır")
    p.set_defaults(fn=cmd_verify)
    return ap


def main(argv: list[str] | None = None) -> None:
    from .mount import MountError
    args = build_parser().parse_args(argv)
    paths = Paths(Path(args.home) if args.home else None)
    try:
        asyncio.run(args.fn(args, paths))
    except KeyboardInterrupt:
        if args.fn is not cmd_mount:   # mount kendi kapanışını zaten yazdı
            print("\nİptal edildi.", file=sys.stderr)
        sys.exit(130)
    except (AppError, IndexError_, DiskError, BackendError, crypto.CryptoError,
            FileNotFoundError, MountError) as e:
        print(f"Hata: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
