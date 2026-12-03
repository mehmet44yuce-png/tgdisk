"""Tepsi simgesi: menü, simge türü, açılış ve güncelleme davranışı (gerçek simge çizilmez)."""

import asyncio
import json

import pytest

from tgdisk import __version__
from tgdisk.config import Paths
from tgdisk.tray import TrayController, TrayState, icon_kind, menu_items, tooltip
from tgdisk.updater import Release

REL = Release("9.9.9", "https://x/e.exe", "https://x/e.sha256", None)


def actions(state):
    return [a for _, a, _ in menu_items(state)]


def texts(state):
    return " | ".join(t for t, _, _ in menu_items(state))


def test_menu_running_plain():
    st = TrayState(drive="T:", running=True)
    assert actions(st) == ["ac", None, "guncellemeler", "ayarlar", "kapat"]
    assert "T: sürücüsünü aç" in texts(st) and "Durum: hazır" in texts(st)


def test_menu_update_row_packaged_vs_dev():
    st = TrayState(running=True, update=REL, packaged=True)
    assert menu_items(st)[0] == ("Güncelleme var: 9.9.9, yükle", "guncelle", True)
    dev = TrayState(running=True, update=REL, packaged=False)
    text, act, enabled = menu_items(dev)[0]
    assert "9.9.9" in text and "git" in text and act is None and not enabled


def test_menu_limit_row_only_when_limit_active():
    st = TrayState(running=True, limit={"mod": "normal", "bugun_gb": 1.0, "sinir_gb": 20})
    assert "toplu" not in actions(st)
    st.limit = {"mod": "guvenli", "bugun_gb": 12.0, "sinir_gb": 20}
    assert "Toplu yükleme: güvenli hızda (bugün 12 / 20 GB)" in texts(st)
    st.limit = {"mod": "risk", "bugun_gb": 31.5, "sinir_gb": 20}
    assert "toplu" in actions(st) and "31.5" in texts(st)


def test_menu_unread_count_and_pending_status():
    st = TrayState(running=True, pending=3, unread=2)
    assert "Güncellemeler (2 yeni)" in texts(st)
    assert "Durum: 3 dosya yükleniyor" in texts(st)


def test_menu_error_state_has_reason_and_no_drive_rows():
    st = TrayState(running=False, error="Hatırlanan parola yok")
    acts = actions(st)
    assert "ac" not in acts and "kapat" not in acts
    assert "cik" in acts                         # sürücü yokken tepsiyi kapatmanın yolu
    assert "Durum: Hatırlanan parola yok" in texts(st)


def test_icon_kinds_priority():
    assert icon_kind(TrayState(running=True)) == "normal"
    assert icon_kind(TrayState(running=True, update=REL)) == "guncelleme"
    assert icon_kind(TrayState(running=True, update=REL, limit={"mod": "guvenli"})) == "uyari"
    assert icon_kind(TrayState(error="x", update=REL, limit={"mod": "guvenli"})) == "hata"


def test_tooltip_short_and_informative():
    t = tooltip(TrayState(drive="T:", running=True, pending=3))
    assert t == "TgDisk: T: açık, 3 dosya yükleniyor"
    assert len(tooltip(TrayState(error="ç" * 300))) < 128


class FakeTray:
    def __init__(self):
        self.state, self.notes = None, []

    def update(self, state):
        self.state = state

    def notify(self, text):
        self.notes.append(text)


class FakeUpd:
    def __init__(self, rel, packaged=True):
        self.rel, self.packaged, self.calls = rel, packaged, 0

    def check(self, current):
        self.calls += 1
        return self.rel

    def is_packaged(self):
        return self.packaged


def make(tmp_path, rel=REL, packaged=True):
    launched = []
    tray = FakeTray()
    ctl = TrayController(Paths(tmp_path), tray, upd=FakeUpd(rel, packaged),
                         launch=lambda name, paths: launched.append(name),
                         open_drive=lambda d: launched.append("gezgin:" + d))
    return ctl, tray, launched


def test_first_check_opens_new_version_window_once(tmp_path):
    (tmp_path / "guncelleme.json").write_text('{"sonra": "9.9.9"}')   # önceki oturumdan
    ctl, tray, launched = make(tmp_path)
    ctl.startup()
    ctl.check_updates()
    assert launched == ["yeni-surum"]            # yeni oturumda yine sorar
    assert tray.state.update is REL and icon_kind(tray.state) == "guncelleme"
    ctl.check_updates()                          # 6 saat sonra: pencere yok, balon yok
    assert launched == ["yeni-surum"]
    assert not any("9.9.9" in n for n in tray.notes)   # pencere açıldı; balon gereksiz


def test_update_found_while_running_balloons_once(tmp_path):
    ctl, tray, launched = make(tmp_path, rel=None)
    ctl.startup()
    ctl.check_updates()                          # açılışta yok
    ctl.upd.rel = REL
    ctl.check_updates()
    ctl.check_updates()
    assert launched == []                        # çalışırken pencere açılmaz
    assert sum("9.9.9" in n for n in tray.notes) == 1


def test_later_in_this_session_is_respected(tmp_path):
    ctl, tray, launched = make(tmp_path)
    ctl.startup()
    (tmp_path / "guncelleme.json").write_text('{"sonra": "9.9.9"}')   # pencerede "Sonra"
    ctl.check_updates()
    assert launched == []
    assert "guncelle" in actions(tray.state)     # menüde kalır


def test_dev_install_never_opens_window(tmp_path):
    ctl, tray, launched = make(tmp_path, packaged=False)
    ctl.startup()
    ctl.check_updates()
    assert launched == [] and tray.state.update is REL


def test_network_failure_keeps_tray_quiet(tmp_path):
    ctl, tray, launched = make(tmp_path, rel=None)
    ctl.startup()
    ctl.check_updates()
    assert launched == [] and tray.state.update is None


def test_updated_balloon_when_version_changed(tmp_path):
    (tmp_path / "son-surum.txt").write_text("0.2.0")
    ctl, tray, _ = make(tmp_path, rel=None)
    ctl.startup()
    assert any(f"{__version__} sürümüne güncellendi" in n for n in tray.notes)
    assert (tmp_path / "son-surum.txt").read_text() == __version__
    ctl2, tray2, _ = make(tmp_path, rel=None)
    ctl2.startup()
    assert tray2.notes == []


def test_first_install_has_no_updated_balloon(tmp_path):
    ctl, tray, _ = make(tmp_path, rel=None)
    ctl.startup()
    assert tray.notes == []


def test_status_feed_and_bulk_prompt(tmp_path):
    ctl, tray, launched = make(tmp_path, rel=None)
    ctl.startup()
    ctl.on_status({"drive": "T:", "pending": 4, "limit": {"mod": "guvenli", "bugun_gb": 20.5,
                                                         "sinir_gb": 20}, "toplu_sor": True})
    assert launched == ["toplu"]
    assert tray.state.running and tray.state.pending == 4
    assert icon_kind(tray.state) == "uyari"
    assert any("Toplu yükleme" in n for n in tray.notes)


def test_actions_dispatch(tmp_path):
    ctl, tray, launched = make(tmp_path, rel=None)
    ctl.startup()
    ctl.on_status({"drive": "T:", "pending": 0})
    for a in ("ac", "guncellemeler", "kapat", "toplu", "guncelle"):
        ctl.action(a)
    assert launched == ["gezgin:T:", "guncellemeler", "kapat", "toplu", "yeni-surum"]


def test_double_click_opens_drive_or_wizard(tmp_path):
    ctl, tray, launched = make(tmp_path, rel=None)
    opened = []
    ctl._open_wizard = lambda: opened.append("sihirbaz")
    ctl.startup()
    ctl.set_error("Hatırlanan parola yok")
    ctl.action("varsayilan")
    assert opened == ["sihirbaz"]
    ctl.on_status({"drive": "T:", "pending": 0})
    assert tray.state.error is None
    ctl.action("varsayilan")
    assert launched == ["gezgin:T:"]


def test_quit_action_requests_stop(tmp_path):
    ctl, tray, _ = make(tmp_path, rel=None)
    ctl.startup()
    ctl.set_error("x")
    ctl.action("cik")
    assert (tmp_path / "mount.stop").exists() and ctl.quit.is_set()


def _no_key(monkeypatch, fakes):
    from tgdisk import cli
    monkeypatch.setattr(cli, "read_vault", lambda p: {"v": 1})
    monkeypatch.setattr(cli, "load_remembered", lambda p, v: None)

    def make(paths, on_action):
        fakes.append(FakeTray())
        return fakes[-1]
    monkeypatch.setattr(cli, "make_tray", make)
    monkeypatch.setattr(cli, "KEY_RETRY_SECONDS", 0.01)
    monkeypatch.setattr("tgdisk.updater.check", lambda current, client=None: None)


async def test_waiting_tray_is_single_and_stoppable(tmp_path, monkeypatch):
    """Simge-yalnız süreç (sürücü açılamadı) kilit tutar: ikinci kopya çıkar, `tgdisk stop`
    kapatır, `status --quiet` açık sayar (kurulum programı onu kapatıp yeniden başlatsın)."""
    import argparse
    import sys
    from tgdisk import cli
    paths = Paths(tmp_path)
    fakes = []
    _no_key(monkeypatch, fakes)
    out, err = sys.stdout, sys.stderr
    try:
        first = asyncio.create_task(cli._mount_background(paths, run=None))
        for _ in range(100):
            if fakes and fakes[0].state is not None and fakes[0].state.error:
                break
            await asyncio.sleep(0.02)
        await asyncio.wait_for(cli._mount_background(paths, run=None), 5)   # ikinci kopya
        assert len(fakes) == 1 and not first.done()
        await cli.cmd_status(argparse.Namespace(quiet=True), paths)          # çıkış 3 değil
        await asyncio.wait_for(cli.cmd_stop(argparse.Namespace(only_ours=False), paths), 10)
        await asyncio.wait_for(first, 5)
    finally:
        sys.stdout, sys.stderr = out, err
    assert not (tmp_path / "mount.stop").exists()       # sonraki açılışı durdurmasın


async def test_stop_does_not_claim_closed_while_process_lives(tmp_path, monkeypatch, capsys):
    """Açılış kurtarması sürerken süreç durmazsa `stop` 'kapandı' demez, isteği silmez."""
    import argparse
    from tgdisk import cli
    from tgdisk.app import InstanceLock
    monkeypatch.setattr(cli, "STOP_WAIT_SECONDS", 0.3)
    lock = InstanceLock(tmp_path / "tepsi.lock")
    lock.acquire()
    try:
        with pytest.raises(SystemExit):
            await cli.cmd_stop(argparse.Namespace(only_ours=False), Paths(tmp_path))
    finally:
        lock.release()
    assert "kapandı" not in capsys.readouterr().out.replace("kapanmadı", "")
    assert (tmp_path / "mount.stop").exists()


async def test_stale_stop_request_from_last_boot_is_ignored(tmp_path, monkeypatch):
    import sys
    from tgdisk import cli
    (tmp_path / "mount.stop").write_text("")            # önceki oturumdan kalmış
    fakes, calls = [], []
    _no_key(monkeypatch, fakes)
    monkeypatch.setattr(cli, "load_remembered", lambda p, v: calls.append(1))
    out, err = sys.stdout, sys.stderr

    async def stop_soon():
        await asyncio.sleep(0.3)
        (tmp_path / "mount.stop").write_text("")

    try:
        await asyncio.gather(cli._mount_background(Paths(tmp_path), run=None), stop_soon())
    finally:
        sys.stdout, sys.stderr = out, err
    assert len(calls) > 1                               # hemen çıkmadı


async def test_background_without_remembered_key_shows_error_in_tray(tmp_path, monkeypatch):
    """Review Focus 4: hatırlanan anahtar yokken tepsi yine gelir ve nedeni söyler."""
    from tgdisk import cli
    paths = Paths(tmp_path)
    fake = FakeTray()
    monkeypatch.setattr(cli, "read_vault", lambda p: {"v": 1})
    monkeypatch.setattr(cli, "load_remembered", lambda p, v: None)
    monkeypatch.setattr(cli, "make_tray", lambda paths, on_action: fake)
    monkeypatch.setattr(cli, "KEY_RETRY_SECONDS", 0.01)
    monkeypatch.setattr("tgdisk.updater.check", lambda current, client=None: None)
    import sys
    out, err = sys.stdout, sys.stderr

    async def stop_soon():
        await asyncio.sleep(0.3)
        (tmp_path / "mount.stop").write_text("")

    try:
        await asyncio.gather(cli._mount_background(paths, run=None), stop_soon())
    finally:
        sys.stdout, sys.stderr = out, err
    assert fake.state is not None and "parola" in fake.state.error
    assert "cik" in actions(fake.state)
    assert "parola" in (tmp_path / "mount.log").read_text(encoding="utf-8")
