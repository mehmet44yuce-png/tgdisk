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


def test_human_steps_are_told_on_screen():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert "tgdisk kurulum-kodu" in html                     # asıl bilgisayarda ne yazılacak
    assert "Masaüstü cihazı bağla" in html                   # QR'ı telefonda nerede okutacak
    assert "ayrı bir Telegram hesabı" in html                # güvenlik hatırlatması
    assert "başka bir kopyasını" in html
