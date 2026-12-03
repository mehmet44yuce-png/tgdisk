"""Linux güncellemesi: .deb seçilir, özet doğrulanır, durdur → apt ile kur → yeniden başlat."""

import hashlib
import sys
import types

import httpx
import pytest
from test_updater import release

from tgdisk import updater
from tgdisk.config import default_home as updater_home

DEB = b"!<arch>\n" + b"paket" * 1000
DEB_SHA = hashlib.sha256(DEB).hexdigest()
BOTH = ["TgDisk-Kurulum-0.4.0.exe", "TgDisk-Kurulum-0.4.0.exe.sha256",
        "tgdisk_0.4.0_amd64.deb", "tgdisk_0.4.0_amd64.deb.sha256", "guncellemeler.json"]


def client(rel):
    def handler(request):
        url = str(request.url)
        if url == updater.API_URL:
            return httpx.Response(200, json=rel)
        if url.endswith(".deb"):
            return httpx.Response(200, content=DEB)
        if url.endswith(".deb.sha256"):
            return httpx.Response(200, text=f"{DEB_SHA}  tgdisk_0.4.0_amd64.deb\n")
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture
def linux(monkeypatch):
    # yalnız updater Linux sanır (pytest'in asyncio eklentisi Windows'ta kalmalı)
    fake = types.SimpleNamespace(platform="linux", executable=sys.executable)
    monkeypatch.setattr(updater, "sys", fake)
    return fake


def test_asset_names_per_os(linux):
    linux.platform = "win32"
    assert updater.asset_names("0.4.0") == ("TgDisk-Kurulum-0.4.0.exe",
                                            "TgDisk-Kurulum-0.4.0.exe.sha256")
    linux.platform = "linux"
    assert updater.asset_names("0.4.0") == ("tgdisk_0.4.0_amd64.deb",
                                            "tgdisk_0.4.0_amd64.deb.sha256")


def test_linux_picks_deb(linux):
    rel = updater.check("0.3.2", client(release("v0.4.0", BOTH)))
    assert rel.exe_url.endswith("tgdisk_0.4.0_amd64.deb")
    assert rel.sha_url.endswith("tgdisk_0.4.0_amd64.deb.sha256")


def test_windows_only_release_is_not_offered_on_linux(linux):
    names = BOTH[:2] + ["guncellemeler.json"]
    assert updater.check("0.3.2", client(release("v0.4.0", names))) is None


def test_download_deb_verified(linux, tmp_path):
    c = client(release("v0.4.0", BOTH))
    rel = updater.check("0.3.2", c)
    p = updater.download(rel, tmp_path, client=c)
    assert p.name == "tgdisk_0.4.0_amd64.deb" and p.read_bytes() == DEB


def test_installer_command_linux(linux, tmp_path):
    deb = tmp_path / "tgdisk_0.4.0_amd64.deb"
    assert updater.installer_command(deb) == ["pkexec", "apt-get", "install", "-y", str(deb)]


def test_run_installer_stops_installs_then_starts(linux, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(updater, "_spawn_detached", lambda argv: seen.append(argv))
    linux.executable = "/opt/tgdisk/TgDisk-Sihirbaz"
    deb = tmp_path / "t.deb"
    updater.run_installer(deb)
    (argv,) = seen
    assert argv[:2] == ["sh", "-c"]
    script = argv[2]
    stop, inst, start = (script.index('"$1" stop'), script.index("pkexec apt-get install -y"),
                         script.index('"$1" mount --background'))
    assert stop < inst < start
    # parola iptal edilse ya da apt kilitli olsa da sürücü yeniden açılır (eski ya da yeni sürüm)
    assert "&&" not in script[inst:start]
    # eski simge süreci tepsi kilidini bırakmadan yenisi başlamaz
    assert script.index('flock "$3" true') < start
    assert argv[3:] == ["tgdisk-guncelle", "/opt/tgdisk/tgdisk", str(deb),
                        str(updater_home() / "tepsi.lock")]
