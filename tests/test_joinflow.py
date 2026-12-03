"""Katılma adımları: komut satırı ve kurulum sihirbazı aynı fonksiyonları kullanır."""

import asyncio

import pytest
from telethon import errors
from telethon.tl import types

from tgdisk import crypto, joinflow
from tgdisk.app import App, AppError, load_session, write_vault
from tgdisk.backends.local import LocalBackend
from tgdisk.config import Config, Paths, save_config
from tgdisk.joinflow import (Channel, FinishResult, check_fresh, finish_join, join_from_backend,
                             list_channels, preferred_index, use_channel)

PAROLA = "parola-j"


@pytest.fixture
def published(tmp_path):
    """Asıl bilgisayar: kasası kanala yayımlanmış kurulum."""
    store = tmp_path / "kanal"
    vault, master, _r = crypto.create_vault(PAROLA)
    pa = Paths(tmp_path / "a")
    write_vault(pa, vault)
    save_config(pa, Config(backend="local", local_store=str(store), blocks_per_part=4))

    async def open_close():
        await (await App.open(pa, master=master, say=lambda m: None)).close()

    asyncio.run(open_close())
    return store, master


def _join(tmp_path, store, home="b", session=None):
    pb = Paths(tmp_path / home)
    cfg = Config(backend="local", local_store=str(store), blocks_per_part=4)
    master = asyncio.run(join_from_backend(pb, cfg, LocalBackend(store),
                                           lambda v: crypto.unlock_vault(v, PAROLA),
                                           session=session))
    return pb, master


# ------------------------------------------------------------------ check_fresh

def test_check_fresh(tmp_path):
    p = Paths(tmp_path / "x")
    check_fresh(p)                                    # klasör yok: geçer
    p.ensure()
    check_fresh(p)                                    # boş klasör: geçer
    p.vault.write_text("{}")
    with pytest.raises(AppError, match="zaten kurulu"):
        check_fresh(p)
    p.vault.unlink()
    p.index.write_bytes(b"")
    with pytest.raises(AppError, match="zaten kurulu"):
        check_fresh(p)


# ------------------------------------------------------------------ kanallar

class _FakeTg:
    def __init__(self, chans):
        self._chans = chans
        self.channel_id = self.channel_access_hash = None

    async def owned_channels(self):
        return self._chans


def test_list_and_choose_channel():
    tg = _FakeTg([(11, 111, "Arşiv"), (22, 222, "Başka")])
    chans = asyncio.run(list_channels(tg))
    assert chans == [Channel(11, 111, "Arşiv"), Channel(22, 222, "Başka")]
    assert preferred_index(chans, 22) == 1
    assert preferred_index(chans, 99) is None
    assert preferred_index(chans, None) is None
    assert preferred_index(chans[:1], None) == 0
    assert preferred_index(chans[:1], 99) == 0
    assert preferred_index([], None) is None
    cfg = Config()
    use_channel(cfg, tg, chans[1])
    assert (cfg.channel_id, cfg.channel_access_hash, cfg.channel_title) == (22, 222, "Başka")
    assert (tg.channel_id, tg.channel_access_hash) == (22, 222)


# ------------------------------------------------------------------ katılma + oturum

def test_join_saves_session_right_away(tmp_path, published):
    store, master = published
    pb, got = _join(tmp_path, store, session="oturum-dizgesi")
    assert got == master
    assert load_session(pb, master) == "oturum-dizgesi"


def test_join_without_session_writes_none(tmp_path, published):
    store, _m = published
    pb, _ = _join(tmp_path, store)
    assert not pb.session.exists()


# ------------------------------------------------------------------ bitiş: hatırla / açılış

@pytest.fixture
def calls(monkeypatch):
    seen = {"remember": 0, "autostart": []}

    def fake_remember(paths, master, vault):
        seen["remember"] += 1

    def fake_enable(paths, start_now):
        seen["autostart"].append(start_now)
        return "on"

    monkeypatch.setattr(joinflow, "save_remembered", fake_remember)
    monkeypatch.setattr(joinflow, "enable_autostart", fake_enable)
    monkeypatch.setattr(joinflow.sys, "platform", "win32")
    return seen


def test_finish_remember_and_autostart_on_default_home(tmp_path, published, calls, monkeypatch):
    store, _m = published
    pb, master = _join(tmp_path, store)
    monkeypatch.setenv("TGDISK_HOME", str(pb.home))   # bu veri klasörü varsayılan
    r = finish_join(pb, master, remember=True, autostart=True, start_now=True)
    assert r == FinishResult(remembered=True, autostart="on", started=True)
    assert calls == {"remember": 1, "autostart": [True]}


def test_finish_custom_home_never_touches_autostart(tmp_path, published, calls, monkeypatch):
    store, _m = published
    pb, master = _join(tmp_path, store)
    monkeypatch.setenv("TGDISK_HOME", str(tmp_path / "baska"))
    r = finish_join(pb, master, remember=True, autostart=True, start_now=True)
    assert r == FinishResult(remembered=True, autostart="skipped-home", started=False)
    assert calls["autostart"] == []


def test_finish_without_remember_cannot_autostart(tmp_path, published, calls, monkeypatch):
    store, _m = published
    pb, master = _join(tmp_path, store)
    monkeypatch.setenv("TGDISK_HOME", str(pb.home))
    r = finish_join(pb, master, remember=False, autostart=True, start_now=True)
    assert r == FinishResult(remembered=False, autostart="off", started=False)
    assert calls == {"remember": 0, "autostart": []}


def test_finish_foreign_autostart_reported(tmp_path, published, calls, monkeypatch):
    store, _m = published
    pb, master = _join(tmp_path, store)
    monkeypatch.setenv("TGDISK_HOME", str(pb.home))
    monkeypatch.setattr(joinflow, "enable_autostart", lambda paths, start_now: "skipped-foreign")
    r = finish_join(pb, master, remember=True, autostart=True, start_now=True)
    assert r == FinishResult(remembered=True, autostart="skipped-foreign", started=False)


# ------------------------------------------------------------------ QR: eşzamansız iki adımlı parola

class _FakeQr:
    url = "tg://login?token=x"

    async def wait(self, timeout=None):
        raise errors.SessionPasswordNeededError(request=None)

    async def recreate(self):
        pass


class _FakeClient:
    def __init__(self):
        self.signed = None

    async def connect(self):
        pass

    async def qr_login(self):
        return _FakeQr()

    async def sign_in(self, password=None):
        self.signed = password

    async def get_me(self):
        return types.User(id=1, first_name="Ali")


class _Fake2FAClient(_FakeClient):
    async def sign_in(self, password=None):
        if password != "dogru":
            raise errors.PasswordHashInvalidError(request=None)
        self.signed = password


def test_login_qr_asks_again_after_wrong_twofa():
    from tgdisk.backends.telegram import TelegramBackend
    tg = TelegramBackend(1, "0" * 32, "")
    tg.client = _Fake2FAClient()
    answers = iter(["yanlis", "dogru"])
    name = asyncio.run(tg.login_qr(show_url=lambda u: None, password=lambda: next(answers)))
    assert name == "Ali" and tg.client.signed == "dogru"


def test_login_qr_gives_up_after_three_wrong_twofa():
    from tgdisk.backends.telegram import TelegramBackend
    tg = TelegramBackend(1, "0" * 32, "")
    tg.client = _Fake2FAClient()
    with pytest.raises(errors.PasswordHashInvalidError):
        asyncio.run(tg.login_qr(show_url=lambda u: None, password=lambda: "yanlis"))


def test_login_qr_awaits_async_password():
    from tgdisk.backends.telegram import TelegramBackend
    tg = TelegramBackend(1, "0" * 32, "")
    tg.client = _FakeClient()
    shown = []

    async def password():
        await asyncio.sleep(0)
        return "iki-adim"

    name = asyncio.run(tg.login_qr(show_url=shown.append, password=password))
    assert name == "Ali" and tg.client.signed == "iki-adim" and shown == [_FakeQr.url]
