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
    assert pages == ["baslangic", "kod", "giris", "kanal", "parola", "yeniparola", "anahtar",
                     "kurulum", "bitti"]


def test_first_time_path_has_seven_steps_and_explains_api():
    js = _js()
    flows = re.search(r"const FLOWS = \{(.*?)\};", js, re.S).group(1)
    join = re.search(r"join:\s*\[([^\]]*)\]", flows).group(1)
    new = re.search(r"new:\s*\[([^\]]*)\]", flows).group(1)
    assert re.findall(r'"(\w+)"', join) == ["baslangic", "kod", "giris", "kanal", "parola",
                                            "kurulum", "bitti"]
    assert re.findall(r'"(\w+)"', new) == ["baslangic", "kod", "giris", "yeniparola", "anahtar",
                                           "kurulum", "bitti"]
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert 'id="mode-new"' in html and 'id="mode-join"' in html
    guide = re.search(r'<ol id="api-guide".*?</ol>', html, re.S).group(0)
    for step in ("my.telegram.org", "API development tools", "Desktop", "api_id", "api_hash"):
        assert step in guide, step
    assert 'id="rk-saved"' in html
    kodlar = (ASSETS / "kodlar.json").read_text(encoding="utf-8")
    assert '"S-0009"' in kodlar and '"S-0010"' in kodlar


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


def test_linux_texts_cover_every_windows_only_element():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    js = _js()
    keys = set(re.findall(r'data-os-text="([\w-]+)"', html))
    assert {"glyph", "join-intro", "drive-label", "drive-save", "autostart-label",
            "autostart-foreign", "remember-note"} <= keys
    linux = re.search(r"linux:\s*\{(.*?)\n  \},", re.search(
        r"const OS_TEXT = \{(.*?)\n\};", js, re.S).group(1), re.S).group(1)
    for k in keys:
        assert re.search(rf'"{k}":', linux), k
    # Linux metinlerinde Windows'a özgü sözcük kalmasın
    assert not re.search(r"Windows|Gezgin|WinFsp|sürücü harfi", linux)
    # JS içindeki "sürücüsü" / "Gezgin" cümleleri sisteme göre seçilir
    assert "Gezgin'de" not in re.sub(r"const OS_WORDS = \{.*?\n\};", "", js, flags=re.S)
    assert 'id="drive-folder"' in html


def test_installed_view_tells_when_tray_icon_is_missing():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    note = re.search(r'<p[^>]*id="tray-note"[^>]*>(.*?)</p>', html, re.S)
    assert note and "menü" in note.group(1)
    body = re.search(r"function renderInstalled\(r\) \{(.*?)\n\}", _js(), re.S).group(1)
    assert '$("tray-note").hidden = r.tray_ok !== false' in body


def test_installed_view_does_not_pretend_to_be_step_one():
    js = _js()
    body = re.search(r"function renderInstalled\(r\) \{(.*?)\n\}", js, re.S).group(1)
    assert 'document.querySelector(".progress").hidden = true' in body
    assert '$("band-step").textContent = "Kurulu: ayarlar"' in body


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
