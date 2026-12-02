"""Sihirbazın Windows katmanı: yan etkisiz kısımlar."""

from tgdisk.gui.platform import Platform


def test_install_winfsp_without_msi_returns_false(tmp_path, monkeypatch):
    import tgdisk.gui.platform as gp
    monkeypatch.setattr(gp, "_run_elevated_and_wait",
                        lambda *a: (_ for _ in ()).throw(AssertionError("çalıştırılmamalı")))
    assert Platform(tmp_path).install_winfsp() is False


def test_install_winfsp_runs_msi_from_app_dir(tmp_path, monkeypatch):
    import tgdisk.gui.platform as gp
    (tmp_path / "winfsp.msi").write_bytes(b"")
    ran = []
    monkeypatch.setattr(gp, "_run_elevated_and_wait", lambda exe, params: ran.append((exe, params)))
    monkeypatch.setattr(Platform, "winfsp_installed", lambda self: True)
    assert Platform(tmp_path).install_winfsp() is True
    assert ran == [("msiexec.exe", f'/i "{tmp_path / "winfsp.msi"}" /qb')]


def test_drive_ready(tmp_path):
    assert Platform(tmp_path).drive_ready("Q:\\olmayan-sürücü-yok") is False
