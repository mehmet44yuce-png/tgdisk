"""Tepsinin açtığı pencereler (P-0001..P-0004): sözleşme ve davranış."""

import inspect
import json
import re
import sys
from importlib import resources
from pathlib import Path

import pytest

from tgdisk import surumler
from tgdisk.config import Paths
from tgdisk.gui import windows
from tgdisk.gui.windows import WindowApi
from tgdisk.mount import stop_file
from tgdisk.updater import Release, UpdateError

ASSETS = resources.files("tgdisk.gui") / "assets"


def _html():
    return (ASSETS / "pencere.html").read_text(encoding="utf-8")


def _js():
    return (ASSETS / "pencere.js").read_text(encoding="utf-8")


def _public():
    return {n for n, f in inspect.getmembers(WindowApi, inspect.isfunction) if not n.startswith("_")}


def test_js_and_api_match_both_ways():
    called = set(re.findall(r"api\(\)\.(\w+)\(", _js()))
    assert called == _public(), (called ^ _public())


def test_every_window_and_control_is_on_the_page():
    html = _html()
    for name, (kod, *_rest) in windows.WINDOWS.items():
        assert f'data-pencere="{name}" data-kod="{kod}"' in html, name
    for el in (
        # P-0001 Güncellemeler
        "search", "type-chips", "version-list", "cards", "footer-count", "mark-all", "close",
        # P-0002 Yeni sürüm
        "new-version", "new-notes", "update-now", "later", "update-progress",
        # P-0003 Toplu yükleme
        "bulk-amount", "bulk-eta", "bulk-space", "bulk-safe", "bulk-risk",
        # P-0004 Kapat
        "stop-pending", "stop-confirm", "stop-reopen",
        # her pencerede kod çipi
        "win-kod",
    ):
        assert f'id="{el}"' in html, el
    assert "ayrı bir Telegram hesabı" in html and "başka bir kopyasını" in html
    assert "Başlat menüsünde" in html and "TgDisk" in html          # yeniden açma bilgisi


def test_no_external_urls_in_window_assets():
    for name in ("pencere.html", "pencere.js"):
        text = (ASSETS / name).read_text(encoding="utf-8")
        assert not re.findall(r"https?://", text), name


@pytest.mark.windows
def test_window_command_packaged_and_dev(tmp_path):
    p = Paths(tmp_path)
    packed = windows.window_command("toplu", p, r"C:\Prog\TgDisk\tgdisk.exe", frozen=True)
    assert packed[:3] == [r"C:\Prog\TgDisk\TgDisk-Sihirbaz.exe", "--pencere", "toplu"]
    dev = windows.window_command("toplu", p, r"C:\Py\python.exe", frozen=False)
    assert dev[:5] == [r"C:\Py\pythonw.exe", "-m", "tgdisk.gui", "--pencere", "toplu"]
    assert dev[-2:] == ["--home", str(tmp_path)]


def test_launch_unknown_window_refused(tmp_path):
    with pytest.raises(ValueError):
        windows.launch_window("yok", Paths(tmp_path))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows muteksi")
def test_single_instance_second_request_is_refused():
    name = "deneme-tek-ornek"
    assert windows.single_instance(name) is True
    assert windows.single_instance(name) is False


class FakeUpdater:
    def __init__(self, rel=None, error=None):
        self.rel, self.error, self.ran = rel, error, []

    def check(self, current, client=None):
        return self.rel

    def fetch_notes(self, rel, current, client=None):
        return [{"surum": rel.version, "tarih": "2026-12-10", "maddeler": []}]

    def download(self, rel, dest, client=None, progress=None):
        if self.error:
            raise self.error
        if progress:
            progress(5, 10)
        p = Path(dest) / "k.exe"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return p

    def run_installer(self, path):
        self.ran.append(path)

    def is_packaged(self):
        return True


REL = Release("0.4.0", "https://x/e.exe", "https://x/e.sha256", None)


def api(tmp_path, name, upd=None):
    a = WindowApi(Paths(tmp_path), name, upd or FakeUpdater(REL), download_dir=tmp_path / "dl")
    a._closed = []
    a._close = lambda: a._closed.append(True)
    return a


def test_state_reports_window_and_code(tmp_path):
    s = api(tmp_path, "guncellemeler").state()
    assert s["ok"] and s["kod"] == "P-0001" and s["version"]


def test_changelog_and_mark_read(tmp_path):
    a = api(tmp_path, "guncellemeler")
    r = a.changelog()
    assert r["ok"] and r["items"][0]["surum"] == r["unread"][0]
    assert set(r["turler"]) == set(surumler.TURLER)
    a.mark_read(r["unread"])
    assert a.changelog()["unread"] == []


def test_new_version_state_and_update_now_runs_verified_installer(tmp_path):
    upd = FakeUpdater(REL)
    a = api(tmp_path, "yeni-surum", upd)
    s = a.state()
    assert s["update"]["version"] == "0.4.0" and s["update"]["notes"][0]["surum"] == "0.4.0"
    r = a.update_now()
    assert r["ok"] and upd.ran and a._closed                 # kurulum başladı, pencere kapandı
    assert a.progress()["text"]


def test_update_now_shows_corrupt_download_error(tmp_path):
    upd = FakeUpdater(REL, error=UpdateError("İndirilen dosya bozuk, yeniden deneyin."))
    a = api(tmp_path, "yeni-surum", upd)
    r = a.update_now()
    assert r == {"ok": False, "error": "İndirilen dosya bozuk, yeniden deneyin."}
    assert not upd.ran and not a._closed


def test_update_now_when_no_release(tmp_path):
    a = api(tmp_path, "yeni-surum", FakeUpdater(None))
    assert a.state()["update"] is None
    assert a.update_now()["ok"] is False


def test_later_remembers_version_until_restart(tmp_path):
    a = api(tmp_path, "yeni-surum")
    a.state()
    assert a.later()["ok"] and a._closed
    assert json.loads((tmp_path / "guncelleme.json").read_text(encoding="utf-8"))["sonra"] == "0.4.0"


def test_bulk_choice_written_for_drive(tmp_path):
    a = api(tmp_path, "toplu")
    assert a.choose("risk")["ok"] and a._closed
    assert json.loads((tmp_path / "toplu.json").read_text(encoding="utf-8"))["secim"] == "risk"
    assert a.choose("baska")["ok"] is False


def test_choosing_safe_speed_does_not_reopen_the_question(tmp_path):
    """Sürücü pencereyi açarken 'soruldu' yazar; seçim bunu silerse pencere 2 sn'de bir açılır."""
    from tgdisk.config import Config
    from tgdisk.index import Index
    from tgdisk.limit import Limiter
    idx = Index(tmp_path / "i.db")
    lim = Limiter(idx, Config(gunluk_sinir_gb=1), tmp_path, cache_dir=tmp_path)
    lim.set_queue(5 * 1024 ** 3, 3)
    assert lim.should_prompt()
    assert api(tmp_path, "toplu").choose("guvenli")["ok"]
    assert not lim.should_prompt()
    idx.close()


def test_bulk_state_comes_from_drive_status(tmp_path):
    (tmp_path / "mount.status.json").write_text(json.dumps(
        {"drive": "T:", "pending": 3, "limit": {"mod": "guvenli", "bekleyen_gb": 85.0}}),
        encoding="utf-8")
    s = api(tmp_path, "toplu").state()
    assert s["limit"]["bekleyen_gb"] == 85.0 and s["drive"]["pending"] == 3


@pytest.mark.parametrize("running,remembered,want", [
    (True, True, "acik"), (False, True, "baslatildi"), (False, False, "sihirbaz")])
def test_start_shortcut_branches(tmp_path, monkeypatch, running, remembered, want):
    from tgdisk import autostart
    from tgdisk.config import Config, save_config
    from tgdisk.gui.__main__ import start_drive_or_wizard
    p = Paths(tmp_path)
    save_config(p, Config(mount_drive="Q:"))
    started = []
    monkeypatch.setattr(autostart, "is_running", lambda paths: running)
    monkeypatch.setattr(autostart, "has_remembered_key", lambda paths: remembered)
    monkeypatch.setattr(autostart, "start_background", lambda paths: started.append(1) or True)
    assert start_drive_or_wizard(p) == want
    assert started == ([1] if want == "baslatildi" else [])


def test_start_shortcut_without_config_opens_wizard(tmp_path):
    from tgdisk.gui.__main__ import start_drive_or_wizard
    assert start_drive_or_wizard(Paths(tmp_path)) == "sihirbaz"


@pytest.mark.skipif(sys.platform != "win32", reason="WebView2 penceresi")
@pytest.mark.parametrize("name", list(windows.WINDOWS))
def test_window_opens_hidden_and_shows_code(tmp_path, name):
    import subprocess
    out = tmp_path / "smoke.json"
    subprocess.run([sys.executable, "-m", "tgdisk.gui", "--home", str(tmp_path / "h"),
                    "--pencere", name, "--smoke", str(out)], timeout=120,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert json.loads(out.read_text(encoding="utf-8")) == {"kod": windows.WINDOWS[name][0]}


def test_stop_drive_requests_stop(tmp_path):
    a = api(tmp_path, "kapat")
    assert a.stop_drive()["ok"] and a._closed
    assert stop_file(tmp_path).exists()
