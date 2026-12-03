"""Linux paketi (.deb): denetim dosyası, menü kısayolu, paket düzeni, derleme makinesi tarifi."""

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


def test_control_fields():
    deb = _load("build_deb")
    c = deb.control_text("0.4.0")
    fields = dict(line.split(": ", 1) for line in c.strip().splitlines() if ": " in line)
    assert fields["Package"] == "tgdisk" and fields["Version"] == "0.4.0"
    assert fields["Architecture"] == "amd64"
    deps = fields["Depends"]
    for need in ("fuse3", "gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0",
                 "gir1.2-ayatanaappindicator3-0.1 | gir1.2-appindicator3-0.1"):
        assert need in deps, need
    assert "pkexec | policykit-1" in deps and "xdg-utils" in deps   # güncelleme, klasörü aç
    assert fields["Homepage"] == "https://www.guvengroup.com.tr"
    assert c.endswith("\n")


def test_menu_entry_starts_drive_or_wizard():
    deb = _load("build_deb")
    d = deb.desktop_text()
    assert "Exec=/opt/tgdisk/TgDisk-Sihirbaz --baslat" in d
    assert "Name=TgDisk" in d and "Terminal=false" in d and "Icon=tgdisk" in d


def test_layout(tmp_path):
    deb = _load("build_deb")
    app = tmp_path / "TgDisk"
    (app / "_internal").mkdir(parents=True)
    for n in ("tgdisk", "TgDisk-Sihirbaz", "rclone"):
        (app / n).write_bytes(b"x")
    icon = tmp_path / "i.png"
    icon.write_bytes(b"png")
    root = deb.layout(app, tmp_path / "kok", "0.4.0", icon)
    assert (root / "opt/tgdisk/tgdisk").is_file()
    assert (root / "opt/tgdisk/TgDisk-Sihirbaz").is_file()
    assert (root / "opt/tgdisk/rclone").is_file()
    assert (root / "usr/share/applications/tgdisk.desktop").is_file()
    assert (root / "usr/share/icons/hicolor/256x256/apps/tgdisk.png").is_file()
    assert (root / "DEBIAN/control").read_text(encoding="utf-8").startswith("Package: tgdisk")


def test_sha_file_format(tmp_path):
    deb = _load("build_deb")
    p = tmp_path / "tgdisk_0.4.0_amd64.deb"
    p.write_bytes(b"paket")
    s = deb.write_sha(p)
    assert s.name == "tgdisk_0.4.0_amd64.deb.sha256"
    assert s.read_text(encoding="utf-8") == (
        f"{hashlib.sha256(b'paket').hexdigest()}  tgdisk_0.4.0_amd64.deb\n")


def test_spec_bundles_appindicator_typelib_for_both_programs():
    spec = (PKG / "tgdisk-linux.spec").read_text(encoding="utf-8")
    hidden = re.search(r"\nhidden = \((.*?)\]\)\n", spec, re.S).group(1)   # iki programın ortağı
    assert '"gi.repository.AyatanaAppIndicator3"' in hidden


def test_deb_uses_xz_for_older_dpkg():
    src = (PKG / "build_deb.py").read_text(encoding="utf-8")
    assert '"-Zxz"' in src                  # zstd (Ubuntu 22.04 varsayılanı) eski dpkg'de açılmaz


def test_rclone_linux_pinned():
    v = _load("versions")
    assert re.fullmatch(r"[0-9a-f]{64}", v.RCLONE_LINUX_ZIP_SHA256)
    assert v.RCLONE_LINUX_ZIP_URL.endswith(f"rclone-{v.RCLONE_VERSION}-linux-amd64.zip")


def test_workflow_builds_on_release_and_uploads_deb():
    wf = (ROOT / ".github" / "workflows" / "linux.yml").read_text(encoding="utf-8")
    assert "ubuntu-22.04" in wf
    assert re.search(r"release:\s*\n\s*types:\s*\[published\]", wf)
    assert "workflow_dispatch" in wf
    assert "pytest" in wf and "packaging/build_deb.py" in wf
    assert "gh release upload" in wf and ".deb.sha256" in wf
    assert "contents: write" in wf
