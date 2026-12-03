"""Sürüm kaydı (Güncellemeler penceresi) ve sayfa/pencere kodları."""

import json
import re
from importlib import resources

import pytest

from tgdisk import __version__, surumler

ASSETS = resources.files("tgdisk.gui") / "assets"


def test_parse_version_orders_numerically():
    assert surumler.parse_version("0.10.0") > surumler.parse_version("0.9.0")
    assert surumler.parse_version("v0.3.0") == (0, 3, 0)


@pytest.mark.parametrize("bad", ["0.3", "0.3.0-beta", "v0.3.0rc1", "", "x.y.z"])
def test_parse_version_rejects_prerelease_and_garbage(bad):
    with pytest.raises(ValueError):
        surumler.parse_version(bad)


def test_shipped_changelog_is_valid_and_covers_current_version():
    data = surumler.load_changelog()
    assert surumler.validate_changelog(data, set(surumler.load_codes())) == []
    assert data[0]["surum"] == __version__
    assert {"0.1.0", "0.2.0", "0.3.0"} <= {r["surum"] for r in data}


def test_validate_reports_each_problem():
    codes = {"P-0001"}
    data = [
        {"surum": "0.2.0", "tarih": "2026-12-02", "maddeler": [
            {"tur": "yeni", "metin": "Yeterince uzun bir açıklama metni", "kod": "P-0001"}]},
        {"surum": "0.3.0", "tarih": "2026-12-03", "maddeler": [
            {"tur": "harika", "metin": "kısa", "kod": "P-9999"}]},
        {"surum": "0.3.0", "tarih": "2026-12-03", "maddeler": []},
    ]
    errors = " | ".join(surumler.validate_changelog(data, codes))
    assert "sıra" in errors            # yeniden eskiye değil
    assert "harika" in errors          # bilinmeyen tür
    assert "kısa" in errors            # metin < 15
    assert "P-9999" in errors          # kayıtlı olmayan kod
    assert "tekrar" in errors          # aynı sürüm iki kez
    assert "madde yok" in errors


def test_codes_registry_unique_and_well_formed():
    raw = json.loads((ASSETS / "kodlar.json").read_text(encoding="utf-8"))
    codes = [r["kod"] for r in raw]
    assert len(codes) == len(set(codes))
    assert all(re.fullmatch(r"[SP]-\d{4}", c) for c in codes)
    expected = {"S-0001": "Başlangıç", "S-0002": "Kurulum kodu", "S-0003": "Telegram girişi",
                "S-0004": "Kanal", "S-0005": "Parola", "S-0006": "Ayarlar", "S-0007": "Bitti",
                "S-0008": "Kurulu bilgisayar", "P-0001": "Güncellemeler", "P-0002": "Yeni sürüm",
                "P-0003": "Toplu yükleme uyarısı", "P-0004": "Sürücüyü kapat"}
    assert {k: v for k, v in surumler.load_codes().items() if k in expected} == expected


def test_every_wizard_page_shows_its_registered_code():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    codes = surumler.load_codes()
    pages = re.findall(r'data-page="(\w+)" data-name="([^"]+)" data-kod="([SP]-\d{4})"', html)
    assert len(pages) == 9                                    # 7 katılma + 2 ilk kurulum
    for _page, name, kod in pages:
        assert codes[kod] == name, (kod, name)
    assert 'id="installed-panel"' in html and 'data-kod="S-0008"' in html


def test_unread_and_mark_read(tmp_path):
    log = [{"surum": "0.3.0"}, {"surum": "0.2.0"}, {"surum": "0.1.0"}]
    assert surumler.unread(tmp_path, log) == ["0.3.0"]           # ilk açılış: yalnız güncel
    surumler.mark_read(tmp_path, ["0.3.0"])
    assert surumler.unread(tmp_path, log) == []
    log.insert(0, {"surum": "0.4.0"})
    assert surumler.unread(tmp_path, log) == ["0.4.0"]
