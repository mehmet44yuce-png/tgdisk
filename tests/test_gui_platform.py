"""Sihirbazın Windows katmanı: yan etkisiz kısımlar."""

import hashlib

import pytest

from tgdisk.gui.platform import Platform


def _fake_winfsp_release(tmp_path, monkeypatch, content=b"msi-icerik", sha=None):
    from tgdisk import thirdparty
    src = tmp_path / "yayin" / "winfsp.msi"
    src.parent.mkdir()
    src.write_bytes(content)
    monkeypatch.setattr(thirdparty, "WINFSP_MSI_URL", src.as_uri())
    monkeypatch.setattr(thirdparty, "WINFSP_MSI_SHA256",
                        sha or hashlib.sha256(content).hexdigest())


def test_install_winfsp_downloads_when_installer_left_none(tmp_path, monkeypatch):
    """Kurulum programı WinFsp'i indiremediyse sihirbazın düğmesi kendisi indirir."""
    import tgdisk.gui.platform as gp
    _fake_winfsp_release(tmp_path, monkeypatch)
    ran = []
    monkeypatch.setattr(gp, "_run_elevated_and_wait", lambda exe, params: ran.append((exe, params)))
    monkeypatch.setattr(Platform, "winfsp_installed", lambda self: True)
    dl = tmp_path / "indir"
    assert Platform(tmp_path / "app", download_dir=dl).install_winfsp() is True
    assert (dl / "winfsp.msi").read_bytes() == b"msi-icerik"
    assert ran == [("msiexec.exe", f'/i "{dl / "winfsp.msi"}" /qb')]


def test_install_winfsp_refuses_download_with_wrong_digest(tmp_path, monkeypatch):
    import tgdisk.gui.platform as gp
    from tgdisk.thirdparty import DownloadError
    _fake_winfsp_release(tmp_path, monkeypatch, sha="0" * 64)
    monkeypatch.setattr(gp, "_run_elevated_and_wait",
                        lambda *a: (_ for _ in ()).throw(AssertionError("çalıştırılmamalı")))
    dl = tmp_path / "indir"
    with pytest.raises(DownloadError):
        Platform(tmp_path / "app", download_dir=dl).install_winfsp()
    assert not dl.exists() or not list(dl.iterdir())          # yarım / yanlış dosya kalmaz


def test_packaging_pins_the_same_winfsp_as_the_program():
    import importlib.util
    from pathlib import Path

    from tgdisk import thirdparty
    path = Path(__file__).resolve().parent.parent / "packaging" / "versions.py"
    spec = importlib.util.spec_from_file_location("versions_t", path)
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    assert (v.WINFSP_MSI_URL, v.WINFSP_MSI_SHA256) == (thirdparty.WINFSP_MSI_URL,
                                                       thirdparty.WINFSP_MSI_SHA256)


def test_install_winfsp_runs_msi_from_app_dir(tmp_path, monkeypatch):
    import tgdisk.gui.platform as gp
    (tmp_path / "winfsp.msi").write_bytes(b"")
    ran = []
    monkeypatch.setattr(gp, "_run_elevated_and_wait", lambda exe, params: ran.append((exe, params)))
    monkeypatch.setattr(Platform, "winfsp_installed", lambda self: True)
    assert Platform(tmp_path).install_winfsp() is True
    assert ran == [("msiexec.exe", f'/i "{tmp_path / "winfsp.msi"}" /qb')]


def test_set_autostart_never_overrides_foreign_entry(tmp_path, monkeypatch):
    from tgdisk import autostart
    calls = []
    monkeypatch.setattr(autostart, "enable_autostart",
                        lambda paths, start_now, force=False: calls.append(("on", force))
                        or "skipped-foreign")
    monkeypatch.setattr(autostart, "disable_autostart",
                        lambda paths, only_ours=False: calls.append(("off", only_ours)) or False)
    p = Platform(tmp_path)
    assert p.set_autostart(None, True) == "foreign"
    assert p.set_autostart(None, False) == "foreign"
    assert calls == [("on", False), ("off", True)]
    monkeypatch.setattr(autostart, "enable_autostart", lambda paths, start_now, force=False: "on")
    monkeypatch.setattr(autostart, "disable_autostart", lambda paths, only_ours=False: True)
    assert p.set_autostart(None, True) == "on" and p.set_autostart(None, False) == "off"


def test_drive_ready(tmp_path):
    assert Platform(tmp_path).drive_ready("Q:\\olmayan-sürücü-yok") is False
