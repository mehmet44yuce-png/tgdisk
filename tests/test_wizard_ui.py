"""Sihirbaz arayüzü ile Python tarafının sözleşmesi."""

import inspect
import json
import re
import subprocess
import sys
from importlib import resources

import pytest

from tgdisk.gui.wizard import Wizard

ASSETS = resources.files("tgdisk.gui") / "assets"


def _js():
    return (ASSETS / "app.js").read_text(encoding="utf-8")


def _public_methods():
    return {n for n, f in inspect.getmembers(Wizard, inspect.isfunction) if not n.startswith("_")}


def test_js_calls_only_existing_methods():
    called = set(re.findall(r"api\(\)\.(\w+)\(", _js()))
    assert called, "app.js hiç Python çağırmıyor"
    assert called <= _public_methods(), called - _public_methods()


def test_every_wizard_method_is_used():
    called = set(re.findall(r"api\(\)\.(\w+)\(", _js()))
    assert _public_methods() <= called, _public_methods() - called


def test_assets_are_packaged():
    for name in ("index.html", "style.css", "app.js", "tgdisk.ico"):
        assert (ASSETS / name).is_file(), name


def test_pages_in_spec_order():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    pages = re.findall(r'data-page="(\w+)"', html)
    assert pages == ["baslangic", "kod", "giris", "kanal", "parola", "kurulum", "bitti"]


def test_no_external_urls():
    for name in ("index.html", "style.css", "app.js"):
        text = (ASSETS / name).read_text(encoding="utf-8")
        urls = set(re.findall(r"https?://[^\s\"'<>)]+", text))
        assert urls <= {"https://my.telegram.org"}, (name, urls)


@pytest.mark.skipif(sys.platform != "win32", reason="WebView2 penceresi")
def test_smoke_opens_hidden_window_and_reaches_python(tmp_path):
    out = tmp_path / "smoke.json"
    subprocess.run([sys.executable, "-m", "tgdisk.gui", "--home", str(tmp_path / "h"),
                    "--smoke", str(out)], timeout=120,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result == {"band": "Adım 1 / 7: Başlangıç", "api": "function"}
    assert "state ok" in (tmp_path / "h" / "kurulum.log").read_text(encoding="utf-8")


def test_hidden_rows_really_hide():
    """label.check (display:flex) hidden özniteliğini ezmesin: başka kurulumun açılış kaydı
    varken ve deneme klasöründe 'Windows açılışında' kutusu görünmemeli."""
    css = (ASSETS / "style.css").read_text(encoding="utf-8")
    assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important;?\s*\}", css)
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<label class="check" id="autostart-installed-row"', html)


def test_channel_page_can_go_back_and_retry():
    js = _js()
    back = re.search(r"const prev = \{([^}]*)\}", js).group(1)
    assert re.search(r'kanal:\s*"giris"', back)               # yanlış hesap: girişe dön
    visible = re.search(r'\$\("back"\)\.hidden = !\[([^\]]*)\]', js).group(1)
    assert '"kanal"' in visible
    assert "Yeniden dene" in js                                # kanal listesi alınamadıysa


def test_installed_panel_offers_actions():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    for el in ("installed-panel", "start-now", "autostart-installed", "remember-box",
               "remember-pw", "show-code", "code-out"):
        assert f'id="{el}"' in html, el
    js = _js()
    for fn in ("start_now", "set_autostart", "remember_password", "show_code"):
        assert f"api().{fn}(" in js, fn


def test_human_steps_are_told_on_screen():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert "Kurulum kodunu göster" in html                   # asıl bilgisayarda sihirbazla
    assert "tgdisk kurulum-kodu" in html                     # asıl bilgisayarda ne yazılacak
    assert "Masaüstü cihazı bağla" in html                   # QR'ı telefonda nerede okutacak
    assert "ayrı bir Telegram hesabı" in html                # güvenlik hatırlatması
    assert "başka bir kopyasını" in html
