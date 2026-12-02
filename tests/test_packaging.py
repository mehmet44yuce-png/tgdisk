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


def test_version_matches_pyproject():
    import tgdisk
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{tgdisk.__version__}"' in pyproject
    assert tgdisk.__version__ == "0.2.0"
