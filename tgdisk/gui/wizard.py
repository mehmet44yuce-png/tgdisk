"""Kurulum sihirbazının Python tarafı: pencereden (JavaScript) çağrılan adımlar.

Her genel metot JSON'a çevrilebilir bir sözlük döner ve istisna fırlatmaz; hata
``{"ok": False, "error": "<Türkçe mesaj>"}`` olur. Telegram işleri arka plandaki tek bir
asyncio döngüsünde koşar; giriş sırasında Telegram'ın istediği kod ve parolalar
geri çağırmalarla sorulur ve pencereden gelen yanıtla devam eder.

Günlük (<veri klasörü>/kurulum.log) yalnız adım adını ve sonucu (ok / hata:<tür>) tutar;
kurulum kodu, API bilgisi, telefon, kod ve parolalar hiçbir zaman yazılmaz.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import os
import posixpath
import queue
import re
import threading
from datetime import datetime
from typing import Any, Callable

from .. import __version__, crypto
from .. import tray as _tray
from ..app import AppError, read_vault
from ..autostart import has_remembered_key
from ..backends.base import BackendError
from ..config import Config, Paths, load_config, mount_target, save_config
from ..joinflow import (Channel, check_fresh, finish_join, is_default_home, join_from_backend,
                        list_channels, preferred_index, use_channel)
from ..remember import available as remember_available
from ..remember import save_remembered
from ..setupcode import SetupCodeError, make_code, parse_code, validate_api

EVENT_TIMEOUT = 120.0          # Telegram'ın bir sonraki isteği için en uzun bekleme (sn)
TELEGRAM_SITE = "https://my.telegram.org"


class WizardError(Exception):
    """Kullanıcıya olduğu gibi gösterilecek mesaj."""


def user_message(e: BaseException) -> str:
    if isinstance(e, (WizardError, SetupCodeError, AppError, BackendError)):
        return str(e)
    if isinstance(e, crypto.WrongPassword):
        return "Parola yanlış. Tekrar deneyin."
    name = type(e).__name__
    if name == "FloodWaitError":
        minutes = max(1, int(getattr(e, "seconds", 60)) // 60)
        return (f"Telegram çok fazla deneme yüzünden bekletiyor; yaklaşık {minutes} dk sonra "
                "yeniden deneyin.")
    known = {
        "PhoneNumberInvalidError": "Telefon numarası geçersiz.",
        "PhoneNumberBannedError": "Bu numara Telegram tarafından engellenmiş.",
        "ApiIdInvalidError": ("API bilgileri geçersiz. Asıl bilgisayarda kurulum kodunu "
                              "yeniden alın."),
        "PhoneCodeExpiredError": "Kodun süresi doldu. Telefonla girişi baştan yapın.",
        "PasswordHashInvalidError": ("İki adımlı doğrulama: parola yanlış (3 deneme bitti). "
                                     "Girişi baştan yapın."),
        "AuthKeyUnregisteredError": "Telegram oturumu kapandı. Girişi baştan yapın.",
    }
    if name in known:
        return known[name]
    if isinstance(e, (ConnectionError, OSError, asyncio.TimeoutError)):
        return "Telegram'a bağlanılamadı. İnternet bağlantısını kontrol edip yeniden deneyin."
    return f"Beklenmedik hata ({name}). Pencereyi kapatıp yeniden deneyin."


def qr_svg(url: str) -> str:
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2)
    out = img.to_string()
    return out.decode("utf-8") if isinstance(out, bytes) else out


class LoopRunner:
    """Arka plan iş parçacığında tek asyncio döngüsü."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, daemon=True,
                                        name="tgdisk-sihirbaz")
        self._thread.start()

    def submit(self, coro) -> concurrent.futures.Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def run(self, coro, timeout: float | None = None) -> Any:
        return self.submit(coro).result(timeout)

    def call(self, fn: Callable, *args) -> None:
        self.loop.call_soon_threadsafe(fn, *args)

    def stop(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(5)


def _step(fn):
    """Adımı günlüğe yazar (yalnız ad ve sonuç türü) ve istisnayı Türkçe mesaja çevirir."""
    name = fn.__name__

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            result = fn(self, *args, **kwargs)
        except Exception as e:  # noqa: BLE001 - pencereye her durumda yanıt dönmeli
            self._log(name, f"hata:{type(e).__name__}")
            return {"ok": False, "error": user_message(e)}
        self._log(name, "ok")
        return result
    return wrapper


class Wizard:
    def __init__(self, paths: Paths, platform, backend_factory: Callable[[Config], Any],
                 loop_runner: LoopRunner | None = None):
        self._paths = paths
        self._plat = platform
        self._factory = backend_factory
        self._runner = loop_runner or LoopRunner()
        self._cfg = Config()
        self._code_channel: int | None = None
        self._tg = None
        self._login: concurrent.futures.Future | None = None
        self._events: queue.Queue = queue.Queue()
        self._waiting: asyncio.Future | None = None
        self._svg = ""
        self._logged_in = False
        self._channels: list[Channel] = []
        self._master: bytes | None = None
        self._log_lock = threading.Lock()

    # ------------------------------------------------------------ iç yardımcılar

    def _log(self, step: str, result: str) -> None:
        try:
            with self._log_lock:
                self._paths.home.mkdir(parents=True, exist_ok=True)
                with open(self._paths.home / "kurulum.log", "a", encoding="utf-8") as f:
                    f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {step} {result}\n")
        except OSError:
            pass

    def _installed(self) -> bool:
        return self._paths.vault.exists() or self._paths.index.exists()

    def _require_api(self) -> None:
        if not self._cfg.api_id or not self._cfg.api_hash:
            raise WizardError("Önce kurulum kodunu girin.")

    def _end_login(self) -> None:
        if self._login is not None and not self._login.done():
            self._login.cancel()
        self._login = None
        self._waiting = None
        self._logged_in = False
        tg, self._tg = self._tg, None
        if tg is not None:
            try:
                self._runner.run(tg.close(), timeout=15)
            except Exception:  # noqa: BLE001 - kapanırken hata önemsiz
                pass

    def _begin_login(self, start: Callable[[Any], Any]) -> None:
        self._end_login()
        self._events = queue.Queue()
        self._tg = tg = self._factory(self._cfg)
        self._login = self._runner.submit(self._login_task(start(tg), self._events))

    async def _login_task(self, coro, events: queue.Queue) -> None:
        try:
            name = await coro
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - pencereye iletilir
            events.put(("error", e))
            return
        events.put(("done", name))

    def _asker(self, kind: str):
        async def ask():
            fut = asyncio.get_running_loop().create_future()
            self._waiting = fut
            self._events.put(("need", kind))
            return await fut
        return ask

    def _show_qr(self, url: str) -> None:
        self._svg = qr_svg(url)
        self._events.put(("qr", self._svg))

    def _next_event(self) -> tuple[str, Any]:
        try:
            return self._events.get(timeout=EVENT_TIMEOUT)
        except queue.Empty:
            raise WizardError("Telegram yanıt vermedi. İnternet bağlantısını kontrol edip "
                              "yeniden deneyin.") from None

    def _answer(self, value: str) -> None:
        fut, self._waiting = self._waiting, None
        if fut is None or fut.done():
            raise WizardError("Şu an Telegram bir yanıt beklemiyor. Girişi baştan yapın.")
        self._runner.call(fut.set_result, value)

    def _outcome(self, event: tuple[str, Any], retry_kind: str | None = None,
                 retry_msg: str = "") -> dict:
        kind, val = event
        if kind == "error":
            raise val
        if kind == "done":
            self._logged_in = True
            return {"ok": True, "status": "done", "name": val}
        if kind == "need" and val == retry_kind:
            raise WizardError(retry_msg)
        if kind == "need":
            return {"ok": True, "status": val}
        raise WizardError("Beklenmedik giriş adımı. Girişi baştan yapın.")

    def _shutdown(self) -> None:
        try:
            self._end_login()
        finally:
            self._runner.stop()

    # ------------------------------------------------------------ pencere adımları

    @_step
    def state(self) -> dict:
        installed = self._installed()
        out = {"ok": True, "installed": installed, "os": self._os(),
               "winfsp": bool(self._plat.winfsp_installed()), "version": __version__,
               "default_home": is_default_home(self._paths),
               "remembered": has_remembered_key(self._paths), "autostart": "off",
               "remember_ok": bool(remember_available()), "running": False,
               "tray_ok": bool(_tray.available())}
        if installed:
            out["autostart"] = self._plat.autostart_state(self._paths)
            out["running"] = bool(self._plat.drive_running(self._paths))
            out["drive"] = self._target()
            out["free_letters"] = self._plat.free_letters(out["drive"])
            try:
                cache = load_config(self._paths).mount_cache_dir or ""
            except (OSError, ValueError):
                cache = ""
            disk = self._cache_disk_of(cache)
            out["cache_disk"] = disk
            out["cache_dir"] = cache
            out["cache_ok"] = not disk or bool(self._plat.disk_present(disk))
        out["disks"] = self._plat.disks()
        return out

    @_step
    def set_cache_disk(self, disk: str) -> dict:
        """Geçici dosyaların (rclone ön belleği) duracağı disk. "" = TgDisk veri klasörü.
        Açık sürücü kapanıp yeniden açılır (pencere `restart` görünce bekler). Kurulumun son
        ayar sayfasında da (kasa yazılmadan önce) çağrılır."""
        self._require_default_home()
        if self._os() == "linux":
            disk = (disk or "").strip()
            if disk and disk not in {d["drive"] for d in self._plat.disks()}:
                raise WizardError(f"{disk} bu bilgisayarda bulunamadı. Başka bir disk seçin.")
            new = posixpath.join(disk, "TgDisk-cache") if disk else None
        else:
            disk = (disk or "").strip().upper()
            if disk and not re.fullmatch(r"[C-Z]:", disk):
                raise WizardError("Geçerli bir disk seçin.")
            if disk and not self._plat.disk_present(disk):
                raise WizardError(f"{disk} diski bu bilgisayarda bulunamadı. Başka bir disk "
                                  "seçin.")
            new = f"{disk}\\TgDisk-cache" if disk else None
        cfg = load_config(self._paths)
        running = (new or "") != (cfg.mount_cache_dir or "") and bool(
            self._plat.drive_running(self._paths))
        cfg.mount_cache_dir = new
        save_config(self._paths, cfg)
        if running:
            self._plat.stop_drive(self._paths)
        return {"ok": True, "cache_disk": disk, "restart": running}

    @_step
    def set_drive_letter(self, letter: str) -> dict:
        """Sürücü harfini değiştirir. Açık sürücü kapanır (bekleyen yüklemeler bitince);
        pencere `restart` görünce kapanmasını bekleyip yeni harfle açar."""
        self._require_installed()
        self._require_default_home()
        if self._os() == "linux":
            return self._set_folder(letter)
        drive = (letter or "").strip().upper()
        if not re.fullmatch(r"[D-Z]:", drive):
            raise WizardError("Geçerli bir sürücü harfi seçin (D: ile Z: arası).")
        cfg = load_config(self._paths)
        if drive not in self._plat.free_letters(cfg.mount_drive):
            raise WizardError(f"{drive} bu bilgisayarda kullanımda. Başka bir harf seçin.")
        running = drive != cfg.mount_drive and bool(self._plat.drive_running(self._paths))
        cfg.mount_drive = drive
        save_config(self._paths, cfg)
        if running:
            self._plat.stop_drive(self._paths)
        return {"ok": True, "drive": drive, "restart": running}

    def _os(self) -> str:
        return getattr(self._plat, "kind", "windows")

    def _target(self) -> str:
        """Sürücü harfi (Windows) ya da bağlama klasörü (Linux)."""
        try:
            cfg = load_config(self._paths)
        except (OSError, ValueError):       # yarım kurulum: ayar dosyası yok / bozuk
            cfg = Config()
        return mount_target(cfg)

    def _cache_disk_of(self, cache: str) -> str:
        if not cache:
            return ""
        if self._os() == "linux":
            return posixpath.dirname(cache.rstrip("/")) or "/"
        return cache[:2].upper()

    def _set_folder(self, raw: str) -> dict:
        raw = (raw or "").strip()
        if not raw.startswith(("/", "~")):
            raise WizardError("Klasörü tam yoluyla yazın (ör. ~/TgDisk).")
        cfg = load_config(self._paths)
        old = mount_target(cfg)
        cfg.mount_drive = raw
        new = mount_target(cfg)
        if new != old and os.path.isdir(new) and os.listdir(new):
            raise WizardError(f"{new} klasörü boş değil. Boş ya da yeni bir klasör seçin.")
        running = new != old and bool(self._plat.drive_running(self._paths))
        cfg.mount_drive = new
        save_config(self._paths, cfg)
        if running:
            self._plat.stop_drive(self._paths)
        return {"ok": True, "drive": new, "restart": running}

    @_step
    def copy_text(self, text: str) -> dict:
        """Sayfa/pencere kodunu panoya kopyalar."""
        if not isinstance(text, str) or not 0 < len(text) <= 64:
            raise WizardError("Kopyalanacak kod geçersiz.")
        if not self._plat.copy_text(text):
            raise WizardError("Panoya kopyalanamadı.")
        return {"ok": True}

    @_step
    def open_window(self, name: str) -> dict:
        from .windows import WINDOWS
        if name not in WINDOWS:
            raise WizardError("Bilinmeyen pencere.")
        self._plat.launch_window(name, self._paths)
        return {"ok": True}

    @_step
    def set_code(self, code: str) -> dict:
        check_fresh(self._paths)
        sc = parse_code(code)
        self._cfg.api_id, self._cfg.api_hash = sc.api_id, sc.api_hash
        self._code_channel = sc.channel_id
        return {"ok": True, "preferred_channel": sc.channel_id is not None}

    @_step
    def set_api(self, api_id: str, api_hash: str) -> dict:
        check_fresh(self._paths)
        self._cfg.api_id, self._cfg.api_hash = validate_api(api_id, api_hash)
        self._code_channel = None
        return {"ok": True}

    @_step
    def qr_start(self) -> dict:
        self._require_api()
        check_fresh(self._paths)
        self._svg = ""
        self._begin_login(lambda tg: tg.login_qr(show_url=self._show_qr,
                                                 password=self._asker("password")))
        kind, val = self._next_event()
        if kind == "qr":
            return {"ok": True, "svg": val}
        if kind == "error":
            raise val
        raise WizardError("QR kodu alınamadı. Yeniden deneyin.")

    @_step
    def qr_poll(self) -> dict:
        try:
            kind, val = self._events.get_nowait()
        except queue.Empty:
            return {"ok": True, "status": "waiting", "svg": self._svg}
        if kind == "qr":
            return {"ok": True, "status": "waiting", "svg": val}
        if kind == "error" and isinstance(val, BackendError) and "zaman aşımı" in str(val):
            return {"ok": True, "status": "expired"}
        return self._outcome((kind, val))

    @_step
    def phone_start(self, phone: str) -> dict:
        from ..cli import normalize_phone
        self._require_api()
        check_fresh(self._paths)
        try:
            number = normalize_phone(str(phone))
        except ValueError as e:
            raise WizardError(str(e)) from None
        self._begin_login(lambda tg: tg.login_interactive(
            phone=lambda: number, code=self._asker("code"), password=self._asker("password")))
        event = self._next_event()
        if event == ("need", "code"):
            return {"ok": True, "phone": number}
        return self._outcome(event)

    @_step
    def phone_code(self, code: str) -> dict:
        self._answer("".join(str(code).split()))
        return self._outcome(self._next_event(), "code",
                             "Kod yanlış. Telegram'dan gelen kodu yeniden yazın.")

    @_step
    def twofa(self, password: str) -> dict:
        self._answer(str(password))
        return self._outcome(self._next_event(), "password",
                             "İki adımlı doğrulama: parola yanlış. Tekrar deneyin.")

    @_step
    def channels(self) -> dict:
        if not self._logged_in or self._tg is None:
            raise WizardError("Önce Telegram'a giriş yapın.")
        chans = self._runner.run(list_channels(self._tg), timeout=EVENT_TIMEOUT)
        if not chans:
            raise WizardError("Bu hesapta TgDisk kanalı yok. Asıl bilgisayarda kullandığınız "
                              "Telegram hesabıyla girdiğinizden emin olun.")
        self._channels = chans
        return {"ok": True,
                "channels": [{"index": i, "title": c.title} for i, c in enumerate(chans)],
                "selected": preferred_index(chans, self._code_channel)}

    @_step
    def choose_channel(self, index: int) -> dict:
        if self._tg is None or not isinstance(index, int) or isinstance(index, bool) \
                or not 0 <= index < len(self._channels):
            raise WizardError("Listeden bir kanal seçin.")
        use_channel(self._cfg, self._tg, self._channels[index])
        return {"ok": True}

    @_step
    def unlock(self, secret: str, recovery: bool) -> dict:
        if self._tg is None or not self._logged_in or self._cfg.channel_id is None:
            raise WizardError("Önce kanalı seçin.")
        check_fresh(self._paths)
        secret = str(secret)

        def opener(vault: dict) -> bytes:
            if not recovery:
                return crypto.unlock_vault(vault, secret)
            try:
                return crypto.unlock_vault_with_recovery(vault, secret)
            except (crypto.CryptoError, ValueError):
                raise WizardError("Kurtarma anahtarı yanlış. Tekrar deneyin.") from None

        session = self._tg.client.session.save()
        self._master = self._runner.run(
            join_from_backend(self._paths, self._cfg, self._tg, opener, session=session))
        tg, self._tg = self._tg, None
        self._logged_in = False
        try:
            self._runner.run(tg.close(), timeout=15)
        except Exception:  # noqa: BLE001 - kayıtlar yazıldı; kapanış hatası önemsiz
            pass
        return {"ok": True}

    # ------------------------------------------------------------ ilk kurulum (yeni kasa)

    @_step
    def new_vault(self, password: str, password2: str) -> dict:
        """İlk kez kuran kullanıcı: parolayı belirler, kurtarma anahtarı üretilir. Hiçbir şey
        yazılmaz; kullanıcı anahtarı kaydettiğini onaylayınca `create_new` yazar."""
        if self._tg is None or not self._logged_in:
            raise WizardError("Önce Telegram'a giriş yapın.")
        password, password2 = str(password), str(password2)
        if len(password) < 10:
            raise WizardError("Parola en az 10 karakter olmalı.")
        if password != password2:
            raise WizardError("İki parola aynı değil. Yeniden yazın.")
        check_fresh(self._paths)
        vault, master, recovery = crypto.create_vault(password)
        self._new = (vault, master)
        return {"ok": True, "recovery": recovery}

    @_step
    def create_new(self, saved: bool) -> dict:
        """Kurtarma anahtarı kaydedildi: kasayı, ayarları ve oturumu yazar, özel kanalı açar.
        Kasanın kanala konması ilk sürücü açılışında olur (App.open)."""
        from ..app import save_session, write_vault
        if not saved:
            raise WizardError("Kurtarma anahtarını kaydettiğinizi onaylayın; parolayı unutursanız "
                              "dosyalarınızı açmanın tek yolu bu.")
        new = getattr(self, "_new", None)
        if new is None or self._tg is None or not self._logged_in:
            raise WizardError("Önce parolayı belirleyin.")
        check_fresh(self._paths)
        vault, master = new
        title = self._cfg.channel_title or "Arşiv"
        cid, ah = self._runner.run(self._tg.create_channel(title), timeout=EVENT_TIMEOUT)
        self._cfg.channel_id, self._cfg.channel_access_hash = cid, ah
        self._paths.ensure()
        write_vault(self._paths, vault)
        save_config(self._paths, self._cfg)
        save_session(self._paths, master, self._tg.client.session.save())
        self._master, self._new = master, None
        tg, self._tg = self._tg, None
        self._logged_in = False
        try:
            self._runner.run(tg.close(), timeout=15)
        except Exception:  # noqa: BLE001 - kayıtlar yazıldı; kapanış hatası önemsiz
            pass
        return {"ok": True, "channel": title}

    @_step
    def finish(self, autostart: bool) -> dict:
        if self._master is None:
            raise WizardError("Önce parolayı girin.")
        r = finish_join(self._paths, self._master, remember=True, autostart=bool(autostart),
                        start_now=False)
        drive = self._target()
        out: dict = {"ok": True, "autostart": r.autostart, "started": False, "drive": drive}
        notes = []
        if not is_default_home(self._paths):
            notes.append(f"Bu bir deneme klasörü: {self._boot()} ayarına ve "
                         f"{drive} konumuna dokunulmadı." if self._os() == "linux" else
                         "Bu bir deneme klasörü: Windows açılışı ayarına ve "
                         f"{drive} sürücüsüne dokunulmadı.")
        elif not self._plat.winfsp_installed():
            notes.append(self._no_driver(drive))
        else:
            out["started"] = bool(self._plat.start_drive(self._paths))
        if r.autostart == "skipped-foreign":
            notes.append(f"{self._boot()} başka bir TgDisk kurulumunu başlatıyor; "
                         "değiştirilmedi.")
        if notes:
            out["warning"] = " ".join(notes)
        return out

    @_step
    def cancel(self) -> dict:
        self._end_login()
        return {"ok": True}

    @_step
    def drive_ready(self) -> dict:
        drive = self._target()
        return {"ok": True, "ready": bool(self._plat.drive_ready(drive))}

    @_step
    def open_drive(self) -> dict:
        self._plat.open_drive(self._target())
        return {"ok": True}

    @_step
    def open_url(self, url: str) -> dict:
        if url != TELEGRAM_SITE:
            raise WizardError("Bu adres açılamaz.")
        self._plat.open_url(url)
        return {"ok": True}

    @_step
    def install_winfsp(self) -> dict:
        try:
            ok = self._plat.install_winfsp()
        except OSError:
            raise WizardError("WinFsp indirilemedi. İnternet bağlantısını kontrol edip "
                              "yeniden deneyin.") from None
        return {"ok": True, "winfsp": bool(ok)}

    # ------------------------------------------------------------ kurulu bilgisayar paneli

    def _require_installed(self) -> None:
        if not self._installed():
            raise WizardError("TgDisk bu bilgisayarda henüz kurulu değil.")

    def _require_default_home(self) -> None:
        if not is_default_home(self._paths):
            raise WizardError(f"Bu bir deneme klasörü: {self._boot()} ayarına ve sürücüye "
                              "buradan dokunulmaz.")

    def _boot(self) -> str:
        return "Oturum açılışı" if self._os() == "linux" else "Windows açılışı"

    def _no_driver(self, drive: str) -> str:
        if self._os() == "linux":
            return (f"{drive} açılamadı: FUSE bileşeni eksik. TgDisk'i yeniden kurun "
                    "(fuse3 paketi gerekir).")
        return f"{drive} açılamadı: WinFsp eksik. 'WinFsp'i kur' ile kurup yeniden deneyin."

    @_step
    def start_now(self) -> dict:
        self._require_installed()
        self._require_default_home()
        if not has_remembered_key(self._paths):
            raise WizardError("Önce parolanızı bu bilgisayarda hatırlatın (aşağıda).")
        drive = self._target()
        if not self._plat.winfsp_installed():
            raise WizardError(self._no_driver(drive))
        return {"ok": True, "started": bool(self._plat.start_drive(self._paths)), "drive": drive}

    @_step
    def set_autostart(self, on: bool) -> dict:
        self._require_installed()
        self._require_default_home()
        if on and not has_remembered_key(self._paths):
            raise WizardError("Önce parolanızı bu bilgisayarda hatırlatın: "
                              f"{self._boot().lower()}nda parola sorulamaz.")
        return {"ok": True, "autostart": self._plat.set_autostart(self._paths, bool(on))}

    @_step
    def remember_password(self, secret: str, recovery: bool) -> dict:
        self._require_installed()
        vault = read_vault(self._paths)
        if recovery:
            try:
                master = crypto.unlock_vault_with_recovery(vault, str(secret))
            except (crypto.CryptoError, ValueError):
                raise WizardError("Kurtarma anahtarı yanlış. Tekrar deneyin.") from None
        else:
            master = crypto.unlock_vault(vault, str(secret))
        try:
            save_remembered(self._paths, master, vault)
        except OSError:
            raise WizardError("Parola bu bilgisayarda hatırlanamadı: sistemin parola kasası "
                              "(Anahtarlık) açık değil. Oturumu kapatıp açın ya da TgDisk'i her "
                              "açılışta parolayla başlatın.") from None
        return {"ok": True}

    @_step
    def show_code(self) -> dict:
        """Asıl bilgisayarda: diğer bilgisayara yapıştırılacak kurulum kodu (günlüğe yazılmaz)."""
        self._require_installed()
        cfg = load_config(self._paths)
        if cfg.backend != "telegram" or not cfg.api_id or not cfg.api_hash:
            raise WizardError("Kurulum kodu yalnız Telegram'a bağlı kurulumda alınabilir.")
        return {"ok": True, "code": make_code(cfg.api_id, cfg.api_hash, cfg.channel_id)}

    @_step
    def close_window(self) -> dict:
        window = getattr(self, "_window", None)      # __main__ pencereyi buraya bağlar
        if window is not None:
            window.destroy()
        return {"ok": True}
