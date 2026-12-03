"""Paketleme betikleri: indirme doğrulaması, exe adları, kurulum programı kuralları."""

import hashlib
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "packaging"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, PKG / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_download_rejects_wrong_sha(tmp_path):
    build = _load("build")
    src = tmp_path / "kaynak.bin"
    src.write_bytes(b"icerik")
    dest = tmp_path / "out" / "hedef.bin"
    with pytest.raises(SystemExit, match="SHA-256"):
        build.fetch(src.as_uri(), "0" * 64, dest)
    assert not dest.exists()
    assert not list((tmp_path / "out").glob("*"))           # yarım dosya da kalmaz


def test_download_accepts_right_sha_and_reuses(tmp_path):
    build = _load("build")
    src = tmp_path / "kaynak.bin"
    src.write_bytes(b"icerik")
    sha = hashlib.sha256(b"icerik").hexdigest()
    dest = tmp_path / "hedef.bin"
    assert build.fetch(src.as_uri(), sha, dest) == dest
    src.unlink()                                             # önbellekten: yeniden indirmez
    assert build.fetch(src.as_uri(), sha, dest).read_bytes() == b"icerik"


def test_versions_are_pinned():
    v = _load("versions")
    for name in ("RCLONE_ZIP_SHA256", "RCLONE_LICENSE_SHA256", "WINFSP_MSI_SHA256"):
        assert re.fullmatch(r"[0-9a-f]{64}", getattr(v, name)), name
    assert v.RCLONE_VERSION in v.RCLONE_ZIP_URL and v.WINFSP_VERSION in v.WINFSP_MSI_URL
    assert v.RCLONE_ZIP_URL.startswith("https://github.com/rclone/rclone/releases/download/")
    assert v.WINFSP_MSI_URL.startswith("https://github.com/winfsp/winfsp/releases/download/")


def test_spec_names():
    spec = (PKG / "tgdisk.spec").read_text(encoding="utf-8")
    assert re.search(r"name=['\"]TgDisk-Sihirbaz['\"][^)]*console=False", spec, re.S)
    assert re.search(r"name=['\"]tgdisk['\"][^)]*console=True", spec, re.S)


def _iss():
    return (PKG / "tgdisk.iss").read_text(encoding="utf-8")


def _section(text, name):
    m = re.search(rf"^\[{name}\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    return m.group(1) if m else ""


def test_iss_per_user_turkish_no_dir_page():
    iss = _iss()
    assert re.search(r"^PrivilegesRequired=lowest\s*$", iss, re.M)
    assert re.search(r"^DefaultDirName=\{localappdata\}\\Programs\\TgDisk\s*$", iss, re.M)
    assert re.search(r"^DisableDirPage=yes\s*$", iss, re.M)
    assert "compiler:Languages\\Turkish.isl" in iss
    assert "OutputBaseFilename=TgDisk-Kurulum-{#AppVersion}" in iss


def test_iss_never_shows_a_console_window():
    iss = _iss()
    for sec in ("Run", "UninstallRun"):
        for line in _section(iss, sec).splitlines():
            if "tgdisk.exe" in line:
                assert "runhidden" in line, line
    for call in re.findall(r"Exec\([^;]*tgdisk\.exe[^;]*;", iss, re.S):
        assert "SW_HIDE" in call and "SW_SHOW" not in call, call


def test_iss_uninstall_keeps_foreign_autostart_and_data():
    iss = _iss()
    un = _section(iss, "UninstallRun")
    assert "autostart off --only-ours" in un
    assert "stop --only-ours" in un
    assert "'stop --only-ours'" in _section(iss, "Code")          # güncellemede de
    assert "localappdata" not in _section(iss, "UninstallDelete").lower()   # veri klasörü kalır
    assert "localappdata" not in _section(iss, "InstallDelete").lower()
    assert "TgDisk klasöründe duruyor" in iss


def test_iss_verifies_winfsp_download():
    iss = _iss()
    assert re.search(r"Add\('\{#WinFspUrl\}',\s*'winfsp\.msi',\s*'\{#WinFspSha256\}'\)", iss)
    assert "{app}\\winfsp.msi" in iss                          # sihirbazın "WinFsp'i kur" düğmesi


def test_iss_tells_user_before_waiting_for_drive_to_stop():
    code = _section(_iss(), "Code")
    prep = re.search(r"function PrepareToInstall.*?^end;", code, re.M | re.S).group(0)
    assert "bekleyen yüklemeler bitince" in prep
    assert prep.index("bekleyen yüklemeler bitince") < prep.index("'stop --only-ours'")
    un = re.search(r"function InitializeUninstall.*?^end;", code, re.M | re.S).group(0)
    assert "'status --quiet'" in un and "bekleyen yüklemeler bitince" in un


def test_iss_refreshes_own_autostart_after_update():
    run = _section(_iss(), "Run")
    line = next(l for l in run.splitlines() if "autostart refresh" in l)
    assert "runhidden" in line and "waituntilterminated" in line


def test_iss_opens_wizard_unless_drive_was_restarted():
    iss = _iss()
    wiz = next(l for l in _section(iss, "Run").splitlines() if "TgDisk-Sihirbaz.exe" in l)
    assert "Check: ShouldOpenWizard" in wiz
    fn = re.search(r"function ShouldOpenWizard.*?^end;", iss, re.M | re.S).group(0)
    assert "not DriveWasRunning" in fn and "vault.json" not in fn


def test_version_matches_pyproject():
    import tgdisk
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{tgdisk.__version__}"' in pyproject
    assert tgdisk.__version__ == "0.3.0"
