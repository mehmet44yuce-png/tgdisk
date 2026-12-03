"""Kurulum sihirbazının Python tarafı (pencere olmadan, sahte Telegram ile)."""

import asyncio
import inspect
from types import SimpleNamespace

import pytest

from tgdisk import crypto, joinflow
from tgdisk.app import App, write_vault
from tgdisk.backends.base import BackendError
from tgdisk.backends.local import LocalBackend
from tgdisk.config import Config, Paths, load_config, save_config
from tgdisk.gui.wizard import Wizard
from tgdisk.setupcode import make_code

API_HASH = "f00d" * 8
PAROLA = "Gizli-Parola-77"
KOD = "48213"
IKI_ADIM = "iki-adim-sifre"
TELEFON = "0532 123 45 67"
KANAL_ID = 5550001


async def _maybe(v):
    return await v if inspect.isawaitable(v) else v


class FakeTg:
    """Telethon yerine: girişleri geri çağırmalarla ister, kanal işleri yerel klasöre gider."""

    def __init__(self, store, channels, twofa=True, qr="ok"):
        self._local = LocalBackend(store)
        self._channels = channels
        self._twofa = twofa
        self._qr = qr
        self.client = SimpleNamespace(session=SimpleNamespace(save=lambda: "oturum-xyz"))
        self.channel_id = self.channel_access_hash = None
        self.closed = False

    def __getattr__(self, name):
        return getattr(self._local, name)

    async def _ask_twofa(self, password):
        if not self._twofa:
            return
        for _ in range(3):
            if await _maybe(password()) == IKI_ADIM:
                return
        raise ValueError("iki adımlı parola 3 kez yanlış")

    async def login_interactive(self, phone, code, password):
        await _maybe(phone())
        for _ in range(3):
            if await _maybe(code()) == KOD:
                break
        else:
            raise ValueError("kod 3 kez yanlış")
        await self._ask_twofa(password)
        return "Ali"

    async def login_qr(self, show_url, password, timeout=120):
        await _maybe(show_url("tg://login?token=abc"))
        if self._qr == "expire":
            raise BackendError("QR ile giriş zaman aşımına uğradı")
        await asyncio.sleep(0.05)                   # kullanıcı telefonla okutuyor
        await self._ask_twofa(password)
        return "Ali"

    async def owned_channels(self):
        return self._channels

    async def create_channel(self, title):
        self.created = title
        return (9999, 42)

    async def close(self):
        self.closed = True


class FakePlatform:
    def __init__(self, winfsp=True):
        self.winfsp = winfsp
        self.started = 0
        self.opened = []
        self.autostart = "off"
        self.running = False
        self.install_error = None

    def winfsp_installed(self):
        return self.winfsp

    def install_winfsp(self):
        if self.install_error:
            raise self.install_error
        self.winfsp = True
        return True

    def autostart_state(self, paths):
        return self.autostart

    def set_autostart(self, paths, on):
        self.autostart = "on" if on else "off"
        return self.autostart

    def drive_running(self, paths):
        return self.running

    def start_drive(self, paths):
        self.started += 1
        return True

    def drive_ready(self, drive):
        return True

    def open_drive(self, drive):
        self.opened.append(drive)

    def open_url(self, url):
        self.opened.append(url)

    used_letters = ("C:", "D:", "T:")
    copied: list = []
    windows: list = []
    stops = 0

    def free_letters(self, current):
        return [f"{c}:" for c in "DEFGHIJKLMNOPQRSTUVWXYZ"
                if f"{c}:" == current or f"{c}:" not in self.used_letters]

    def stop_drive(self, paths):
        self.stops += 1
        return True

    def copy_text(self, text):
        self.copied = self.copied + [text]
        return True

    def launch_window(self, name, paths):
        self.windows = self.windows + [name]

    present_disks = ("C:", "D:")

    def disks(self):
        return [{"drive": d, "free_gb": 100.0} for d in self.present_disks]

    def disk_present(self, drive):
        return drive.upper() in self.present_disks


@pytest.fixture
def store(tmp_path):
    """Asıl bilgisayar: kasası kanala yayımlanmış kurulum."""
    store = tmp_path / "kanal"
    vault, master, _r = crypto.create_vault(PAROLA)
    pa = Paths(tmp_path / "asil")
    write_vault(pa, vault)
    save_config(pa, Config(backend="local", local_store=str(store), blocks_per_part=4))

    async def open_close():
        await (await App.open(pa, master=master, say=lambda m: None)).close()

    asyncio.run(open_close())
    return store


@pytest.fixture
def make(tmp_path, store, monkeypatch):
    made = []
    autostarts = []
    monkeypatch.setattr(joinflow, "enable_autostart",
                        lambda paths, start_now: autostarts.append(paths.home) or "on")

    def _make(channels=((KANAL_ID, 77, "Arşiv"),), twofa=True, qr="ok", winfsp=True,
              home="yeni", default_home=True):
        paths = Paths(tmp_path / home)
        if default_home:
            monkeypatch.setenv("TGDISK_HOME", str(paths.home))
        plat = FakePlatform(winfsp)
        tgs = []

        def factory(cfg):
            tg = FakeTg(store, list(channels), twofa, qr)
            tg.api = (cfg.api_id, cfg.api_hash)
            tgs.append(tg)
            return tg

        w = Wizard(paths, plat, factory)
        w.tgs, w.plat, w.paths_ = tgs, plat, paths
        made.append(w)
        return w

    _make.autostarts = autostarts
    yield _make
    for w in made:
        w._shutdown()


def _login_phone(w):
    assert w.set_code(make_code(123456, API_HASH, KANAL_ID)) == {"ok": True,
                                                                 "preferred_channel": True}
    r = w.phone_start(TELEFON)
    assert r == {"ok": True, "phone": "+905321234567"}
    assert w.phone_code(KOD) == {"ok": True, "status": "password"}
    assert w.twofa(IKI_ADIM) == {"ok": True, "status": "done", "name": "Ali"}


@pytest.mark.windows       # DPAPI ile hatırlama + açılış kaydı varsayar
def test_full_flow_with_phone(make):
    w = make()
    assert w.state()["installed"] is False
    _login_phone(w)
    assert w.tgs[0].api == (123456, API_HASH)
    ch = w.channels()
    assert ch == {"ok": True, "channels": [{"index": 0, "title": "Arşiv"}], "selected": 0}
    assert w.choose_channel(0) == {"ok": True}
    assert w.unlock(PAROLA, False) == {"ok": True}
    r = w.finish(True)
    assert r["ok"] and r["autostart"] == "on" and r["started"] is True and r["drive"] == "T:"
    p = w.paths_
    assert p.vault.exists() and p.index.exists() and p.session.exists()
    assert (p.home / "master.dpapi").exists()
    assert w.plat.started == 1
    cfg = load_config(p)
    assert (cfg.channel_id, cfg.channel_access_hash, cfg.channel_title) == (KANAL_ID, 77, "Arşiv")
    assert w.tgs[0].closed
    assert w.state()["installed"] is True


YENI = "Yepyeni-Parola-2026"


def _login_new(w):
    assert w.set_api("123456", API_HASH)["ok"]
    w.phone_start(TELEFON)
    w.phone_code(KOD)
    assert w.twofa(IKI_ADIM)["status"] == "done"


@pytest.mark.windows
def test_first_time_setup_creates_vault_channel_and_opens(make):
    from tgdisk.app import read_vault
    w = make(channels=())
    assert w.state()["installed"] is False
    _login_new(w)
    r = w.new_vault(YENI, YENI)
    assert r["ok"] and len(r["recovery"]) >= 20
    assert not w.paths_.vault.exists()              # anahtar onaylanmadan hiçbir şey yazılmaz
    assert w.create_new(False)["ok"] is False       # "kaydettim" onayı şart
    assert w.create_new(True) == {"ok": True, "channel": "Arşiv"}
    p = w.paths_
    assert p.vault.exists() and p.session.exists()
    assert w.tgs[0].created == "Arşiv" and w.tgs[0].closed
    cfg = load_config(p)
    assert (cfg.channel_id, cfg.channel_access_hash, cfg.api_id) == (9999, 42, 123456)
    vault = read_vault(p)
    master = crypto.unlock_vault(vault, YENI)
    assert crypto.unlock_vault_with_recovery(vault, r["recovery"]) == master
    f = w.finish(True)
    assert f["ok"] and f["started"] is True and f["autostart"] == "on"
    assert (p.home / "master.dpapi").exists()
    assert w.state()["installed"] is True


@pytest.mark.parametrize("pw,pw2,msg", [("kisa", "kisa", "10"), (YENI, YENI + "x", "aynı")])
def test_new_vault_rejects_short_or_mismatched(make, pw, pw2, msg):
    w = make(channels=())
    _login_new(w)
    r = w.new_vault(pw, pw2)
    assert r["ok"] is False and msg in r["error"]


def test_first_time_setup_needs_login_and_fresh_home(make):
    w = make(channels=())
    r = w.new_vault(YENI, YENI)
    assert r["ok"] is False                          # önce Telegram girişi
    w2 = make(channels=(), home="dolu")
    _installed_home(w2)
    before = w2.paths_.vault.read_bytes()
    r = w2.set_api("123456", API_HASH)
    assert r["ok"] is False and r["error"]           # var olan kurulumun üstüne kurulmaz
    assert w2.create_new(True)["ok"] is False
    assert w2.paths_.vault.read_bytes() == before


def test_wrong_code_then_right(make):
    w = make(twofa=False)
    w.set_code(make_code(1, API_HASH, None))
    w.phone_start(TELEFON)
    r = w.phone_code("00000")
    assert r["ok"] is False and "Kod yanlış" in r["error"]
    assert w.phone_code(KOD) == {"ok": True, "status": "done", "name": "Ali"}


def test_wrong_twofa_then_right(make):
    w = make()
    w.set_code(make_code(1, API_HASH, None))
    w.phone_start(TELEFON)
    w.phone_code(KOD)
    r = w.twofa("yanlis")
    assert r["ok"] is False and "parola yanlış" in r["error"].lower()
    assert w.twofa(IKI_ADIM)["status"] == "done"


def test_bad_phone_is_rejected_without_telegram(make):
    w = make()
    w.set_code(make_code(1, API_HASH, None))
    r = w.phone_start("12")
    assert r["ok"] is False and "0532" in r["error"]
    assert w.tgs == []


def test_api_fields_instead_of_code(make):
    w = make()
    assert w.set_api("12a", API_HASH)["ok"] is False
    assert w.set_api("777", API_HASH.upper()) == {"ok": True}
    w.phone_start(TELEFON)
    assert w.tgs[0].api == (777, API_HASH)


def test_bad_code_message(make):
    w = make()
    r = w.set_code("TGD1-bozuk")
    assert r["ok"] is False and "Kurulum kodu" in r["error"]


def test_qr_flow_returns_svg_then_done(make):
    w = make(twofa=False)
    w.set_code(make_code(1, API_HASH, None))
    r = w.qr_start()
    assert r["ok"] and r["svg"].lstrip().startswith(("<svg", "<?xml"))
    for _ in range(100):
        st = w.qr_poll()
        if st["status"] != "waiting":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert st == {"ok": True, "status": "done", "name": "Ali"}


def test_qr_with_twofa(make):
    w = make()
    w.set_code(make_code(1, API_HASH, None))
    w.qr_start()
    for _ in range(100):
        st = w.qr_poll()
        if st["status"] != "waiting":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert st["status"] == "password"
    assert w.twofa(IKI_ADIM)["status"] == "done"


def test_qr_expired_message(make):
    w = make(qr="expire")
    w.set_code(make_code(1, API_HASH, None))
    w.qr_start()
    for _ in range(100):
        st = w.qr_poll()
        if st["status"] != "waiting":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert st["ok"] is True and st["status"] == "expired"
    assert w.qr_start()["ok"] is True                      # yeniden denenebilir
    assert len(w.tgs) == 2 and w.tgs[0].closed


def test_no_channels(make):
    w = make(channels=())
    _login_phone(w)
    r = w.channels()
    assert r["ok"] is False and "Bu hesapta TgDisk kanalı yok" in r["error"]


def test_many_channels_preselects_code_channel(make):
    w = make(channels=((1, 1, "Başka"), (KANAL_ID, 77, "Arşiv"), (3, 3, "Üçüncü")))
    _login_phone(w)
    assert w.channels()["selected"] == 1
    assert w.choose_channel(5)["ok"] is False


def test_wrong_password_writes_nothing(make):
    w = make()
    _login_phone(w)
    w.channels()
    w.choose_channel(0)
    r = w.unlock("yanlis", False)
    assert r == {"ok": False, "error": "Parola yanlış. Tekrar deneyin."}
    assert not w.paths_.vault.exists() and not w.paths_.index.exists()
    assert w.unlock(PAROLA, False) == {"ok": True}


def test_cancel_before_unlock_leaves_clean_home(make):
    w = make()
    _login_phone(w)
    assert w.cancel() == {"ok": True}
    assert w.tgs[0].closed
    left = {p.name for p in w.paths_.home.rglob("*") if p.is_file()}
    assert left <= {"kurulum.log"}
    w2 = make()
    assert w2.state()["installed"] is False


def test_already_installed(make):
    w = make()
    w.paths_.ensure()
    w.paths_.vault.write_text("{}")
    assert w.state()["installed"] is True
    r = w.set_code(make_code(1, API_HASH, None))
    assert r["ok"] is False and "zaten kurulu" in r["error"]


def test_winfsp_missing_finish_warns(make):
    w = make(winfsp=False)
    _login_phone(w)
    w.channels()
    w.choose_channel(0)
    w.unlock(PAROLA, False)
    r = w.finish(True)
    assert r["ok"] and r["started"] is False and "WinFsp eksik" in r["warning"]
    assert w.plat.started == 0
    assert w.paths_.vault.exists() and w.paths_.session.exists()
    assert w.install_winfsp() == {"ok": True, "winfsp": True}


@pytest.mark.windows
def test_custom_home_does_not_touch_autostart_or_drive(make):
    w = make(default_home=False)
    assert w.state()["default_home"] is False
    _login_phone(w)
    w.channels()
    w.choose_channel(0)
    w.unlock(PAROLA, False)
    r = w.finish(True)
    assert r["autostart"] == "skipped-home" and r["started"] is False
    assert "deneme" in r["warning"]
    assert w.plat.started == 0 and make.autostarts == []


def test_open_url_only_telegram_site(make):
    w = make()
    assert w.open_url("https://my.telegram.org")["ok"] is True
    assert w.open_url("https://kotu.example")["ok"] is False
    assert w.plat.opened == ["https://my.telegram.org"]


def test_finish_before_unlock_is_refused(make):
    w = make()
    assert w.finish(True)["ok"] is False


# ------------------------------------------------------------------ kurulu bilgisayar paneli

def _installed_home(w, api_id=7, channel=-1005):
    """Bu bilgisayar zaten katılmış: kasa + Telegram ayarı var."""
    vault, master, rk = crypto.create_vault(PAROLA)
    write_vault(w.paths_, vault)
    save_config(w.paths_, Config(api_id=api_id, api_hash=API_HASH, channel_id=channel))
    return master, rk


@pytest.mark.windows
def test_installed_state_reports_drive_autostart_and_remembered(make):
    w = make()
    _installed_home(w)
    w.plat.autostart, w.plat.running = "foreign", True
    s = w.state()
    assert s["installed"] is True and s["remembered"] is False
    assert s["autostart"] == "foreign" and s["running"] is True
    (w.paths_.home / "master.dpapi").write_bytes(b"x")
    assert w.state()["remembered"] is True


@pytest.mark.windows
def test_installed_start_now(make):
    w = make()
    _installed_home(w)
    r = w.start_now()
    assert r["ok"] is False and "parola" in r["error"]           # hatırlanmamış: önce parola
    (w.paths_.home / "master.dpapi").write_bytes(b"x")
    assert w.start_now() == {"ok": True, "started": True, "drive": "T:"}
    assert w.plat.started == 1
    w.plat.winfsp = False
    r = w.start_now()
    assert r["ok"] is False and "WinFsp" in r["error"]


def test_installed_start_now_refused_for_trial_folder(make):
    w = make(default_home=False)
    _installed_home(w)
    (w.paths_.home / "master.dpapi").write_bytes(b"x")
    r = w.start_now()
    assert r["ok"] is False and "deneme" in r["error"] and w.plat.started == 0


@pytest.mark.windows
def test_installed_set_autostart(make):
    w = make()
    _installed_home(w)
    r = w.set_autostart(True)
    assert r["ok"] is False and "parola" in r["error"] and w.plat.autostart == "off"
    (w.paths_.home / "master.dpapi").write_bytes(b"x")
    assert w.set_autostart(True) == {"ok": True, "autostart": "on"}
    assert w.set_autostart(False) == {"ok": True, "autostart": "off"}


def test_installed_remember_password(make, monkeypatch):
    import tgdisk.gui.wizard as wz
    saved = []
    monkeypatch.setattr(wz, "save_remembered", lambda paths, master, vault: saved.append(master))
    w = make()
    master, rk = _installed_home(w)
    r = w.remember_password("yanlis-parola", False)
    assert r["ok"] is False and "Parola yanlış" in r["error"] and saved == []
    assert w.remember_password(PAROLA, False) == {"ok": True}
    assert w.remember_password(rk, True) == {"ok": True}
    assert saved == [master, master]
    log = (w.paths_.home / "kurulum.log").read_text(encoding="utf-8")
    assert "remember_password" in log and PAROLA not in log and rk not in log


def test_installed_panel_refused_before_join(make):
    w = make()
    for r in (w.start_now(), w.set_autostart(True), w.remember_password(PAROLA, False),
              w.show_code()):
        assert r["ok"] is False and "kurulu değil" in r["error"]


def test_show_code_on_installed_pc(make):
    from tgdisk.setupcode import SetupCode, parse_code
    w = make()
    _installed_home(w)
    r = w.show_code()
    assert r["ok"] is True and parse_code(r["code"]) == SetupCode(7, API_HASH, -1005)
    log = (w.paths_.home / "kurulum.log").read_text(encoding="utf-8")
    assert "show_code ok" in log and r["code"] not in log and API_HASH not in log


def test_show_code_refused_for_local_backend(make):
    w = make()
    w.paths_.ensure()
    w.paths_.vault.write_text("{}")
    save_config(w.paths_, Config(backend="local", local_store="x"))
    r = w.show_code()
    assert r["ok"] is False and "Telegram" in r["error"]


# ------------------------------------------------------------------ mesajlar

def test_wrong_twofa_from_telegram_has_a_clear_message():
    from telethon import errors
    from tgdisk.gui.wizard import user_message
    assert "parola yanlış" in user_message(errors.PasswordHashInvalidError(request=None))


def test_wizard_telegram_does_not_wait_silently_on_flood():
    from tgdisk.gui.__main__ import _telegram
    tg = _telegram(Config(api_id=1, api_hash="0" * 32))
    assert tg.client.flood_sleep_threshold == 60          # uzun bekletme: mesajla söylenir


def test_winfsp_download_failure_message(make):
    w = make(winfsp=False)
    w.plat.install_error = OSError("ağ yok")
    r = w.install_winfsp()
    assert r["ok"] is False and "WinFsp indirilemedi" in r["error"]


def test_log_never_contains_secrets(make):
    w = make()
    code = make_code(123456, API_HASH, KANAL_ID)
    w.set_code(code)
    w.phone_start(TELEFON)
    w.phone_code("00000")
    w.phone_code(KOD)
    w.twofa("yanlis-iki")
    w.twofa(IKI_ADIM)
    w.channels()
    w.choose_channel(0)
    w.unlock("yanlis-parola", False)
    w.unlock(PAROLA, False)
    w.finish(True)
    log = (w.paths_.home / "kurulum.log").read_text(encoding="utf-8")
    # pozitif kontrol: günlük gerçekten yazılıyor ve adımları içeriyor
    for step in ("set_code", "phone_start", "phone_code", "twofa", "unlock", "finish"):
        assert step in log
    assert "hata:" in log                                    # yanlış girişler de kayıtta
    secrets = [API_HASH, code, code[5:], "123456", "5321234567", KOD, "00000", IKI_ADIM,
               "yanlis-iki", PAROLA, "yanlis-parola", "oturum-xyz"]
    for s in secrets:
        assert s not in log, s


# ------------------------------------------------------------------ sürücü harfi, kodlar, pencereler

@pytest.mark.windows
def test_installed_state_lists_free_letters_with_current(make):
    w = make()
    _installed_home(w)
    s = w.state()
    assert s["drive"] == "T:"
    assert "T:" in s["free_letters"]                      # kendi harfi kullanımda ama seçilebilir
    assert "C:" not in s["free_letters"] and "D:" not in s["free_letters"]
    assert "E:" in s["free_letters"]


def test_set_drive_letter_saves_and_restarts_running_drive(make):
    w = make()
    _installed_home(w)
    w.plat.running = True
    r = w.set_drive_letter("e:")
    assert r == {"ok": True, "drive": "E:", "restart": True}
    assert load_config(w.paths_).mount_drive == "E:"
    assert w.plat.stops == 1                              # açık sürücü kapanıp yeni harfle açılacak


def test_state_reports_cache_disk_and_missing_disk(make):
    w = make()
    _installed_home(w)
    s = w.state()
    assert s["cache_disk"] == "" and s["cache_ok"] is True
    assert [d["drive"] for d in s["disks"]] == ["C:", "D:"]
    cfg = load_config(w.paths_)
    cfg.mount_cache_dir = "M:\\TgDisk-cache"
    save_config(w.paths_, cfg)
    s = w.state()
    assert s["cache_disk"] == "M:" and s["cache_ok"] is False


def test_set_cache_disk_saves_and_restarts_running_drive(make):
    w = make()
    _installed_home(w)
    r = w.set_cache_disk("d:")
    assert r == {"ok": True, "cache_disk": "D:", "restart": False}
    assert load_config(w.paths_).mount_cache_dir == "D:\\TgDisk-cache"
    w.plat.running = True
    r = w.set_cache_disk("")                         # varsayılan: TgDisk veri klasörü
    assert r["restart"] is True and w.plat.stops == 1
    assert not load_config(w.paths_).mount_cache_dir


@pytest.mark.parametrize("bad", ["M:", "C", "TgDisk", "Z:\\x"])
def test_set_cache_disk_refuses_missing_or_invalid(make, bad):
    w = make()
    _installed_home(w)
    r = w.set_cache_disk(bad)
    assert r["ok"] is False and r["error"]
    assert not load_config(w.paths_).mount_cache_dir


def test_set_drive_letter_when_closed_only_saves(make):
    w = make()
    _installed_home(w)
    r = w.set_drive_letter("X:")
    assert r["ok"] is True and r["restart"] is False and w.plat.stops == 0
    assert load_config(w.paths_).mount_drive == "X:"


@pytest.mark.parametrize("bad", ["D:", "C:", "A:", "TT:", "1:", ""])
def test_set_drive_letter_refuses_used_or_invalid(make, bad):
    w = make()
    _installed_home(w)
    r = w.set_drive_letter(bad)
    assert r["ok"] is False and r["error"]
    assert load_config(w.paths_).mount_drive == "T:"


def test_set_drive_letter_refused_before_join(make):
    w = make()
    assert w.set_drive_letter("E:")["ok"] is False


def test_copy_text_and_open_updates_window(make):
    w = make()
    assert w.copy_text("S-0003")["ok"] is True
    assert w.plat.copied == ["S-0003"]
    assert w.copy_text("x" * 500)["ok"] is False           # yalnız kısa kodlar kopyalanır
    assert w.open_window("guncellemeler")["ok"] is True
    assert w.plat.windows == ["guncellemeler"]
    assert w.open_window("bilinmeyen")["ok"] is False
