"""GitHub sürümlerinden doğrulanmış güncelleme (ağ sahte: httpx.MockTransport)."""

import hashlib
import json

import httpx
import pytest

pytestmark = pytest.mark.windows       # exe varlıkları; Linux: test_updater_linux.py

from tgdisk import updater

EXE = b"MZ" + b"kurulum" * 1000
SHA = hashlib.sha256(EXE).hexdigest()
NOTES = [{"surum": "0.4.0", "tarih": "2026-12-10", "maddeler": [
    {"tur": "yeni", "metin": "Yeni bir özellik geldi, şöyle çalışır."}]},
    {"surum": "0.3.0", "tarih": "2026-12-03", "maddeler": [
        {"tur": "yeni", "metin": "Eski sürümün maddesi burada duruyor."}]}]


def release(tag="v0.4.0", assets=None, prerelease=False, draft=False):
    v = tag.lstrip("v")
    names = assets if assets is not None else [
        f"TgDisk-Kurulum-{v}.exe", f"TgDisk-Kurulum-{v}.exe.sha256", "guncellemeler.json"]
    return {"tag_name": tag, "prerelease": prerelease, "draft": draft,
            "assets": [{"name": n, "browser_download_url": f"https://dl.example/{n}"}
                       for n in names]}


def client(rel=None, exe=EXE, sha=SHA, fail=False):
    def handler(request: httpx.Request) -> httpx.Response:
        if fail:
            raise httpx.ConnectError("ağ yok", request=request)
        url = str(request.url)
        if url == updater.API_URL:
            return httpx.Response(200, json=rel)
        if url.endswith(".exe"):
            return httpx.Response(200, content=exe)
        if url.endswith(".sha256"):
            return httpx.Response(200, text=f"{sha}  TgDisk-Kurulum.exe\n")
        if url.endswith("guncellemeler.json"):
            return httpx.Response(200, content=json.dumps(NOTES).encode("utf-8"))
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_newer_release_is_found():
    rel = updater.check("0.3.0", client(release()))
    assert rel is not None and rel.version == "0.4.0"
    assert rel.exe_url.endswith("TgDisk-Kurulum-0.4.0.exe")


@pytest.mark.parametrize("current", ["0.4.0", "0.5.0", "0.10.0"])
def test_same_or_older_release_is_ignored(current):
    assert updater.check(current, client(release())) is None


def test_numeric_compare_not_text():
    assert updater.check("0.9.0", client(release("v0.10.0"))).version == "0.10.0"


@pytest.mark.parametrize("rel", [
    release(prerelease=True), release(draft=True), release(tag="v0.4.0-beta"),
    release(assets=["TgDisk-Kurulum-0.4.0.exe"]),             # özet dosyası yok
    release(assets=["TgDisk-Kurulum-0.4.0.exe.sha256", "guncellemeler.json"]),
])
def test_incomplete_or_prerelease_is_ignored(rel):
    assert updater.check("0.3.0", client(rel)) is None


def test_network_error_returns_none():
    assert updater.check("0.3.0", client(fail=True)) is None


def test_download_verifies_digest(tmp_path):
    c = client(release())
    rel = updater.check("0.3.0", c)
    path = updater.download(rel, tmp_path, c)
    assert path.read_bytes() == EXE and path.name == "TgDisk-Kurulum-0.4.0.exe"


def test_corrupt_download_is_deleted_and_refused(tmp_path):
    bad = bytearray(EXE)
    bad[100] ^= 0xFF                                    # yolda bozulmuş bir bayt
    c = client(release(), exe=bytes(bad))
    rel = updater.check("0.3.0", c)
    with pytest.raises(updater.UpdateError, match="bozuk"):
        updater.download(rel, tmp_path, c)
    assert list(tmp_path.iterdir()) == []


def test_download_network_error_is_update_error(tmp_path):
    rel = updater.check("0.3.0", client(release()))
    with pytest.raises(updater.UpdateError):
        updater.download(rel, tmp_path, client(fail=True))
    assert list(tmp_path.iterdir()) == []


def test_notes_only_newer_than_current():
    c = client(release())
    rel = updater.check("0.3.0", c)
    notes = updater.fetch_notes(rel, "0.3.0", c)
    assert [n["surum"] for n in notes] == ["0.4.0"]
    assert updater.fetch_notes(rel, "0.3.0", client(fail=True)) == []


def test_env_overrides_api_url(monkeypatch):
    monkeypatch.setenv("TGDISK_GUNCELLEME_URL", "http://127.0.0.1:9/latest")
    assert updater.api_url() == "http://127.0.0.1:9/latest"
    monkeypatch.delenv("TGDISK_GUNCELLEME_URL")
    assert updater.api_url() == updater.API_URL


def test_installer_args_are_silent(tmp_path):
    exe = tmp_path / "k.exe"
    assert updater.installer_command(exe) == [str(exe), "/SILENT", "/SUPPRESSMSGBOXES",
                                              "/NORESTART"]
