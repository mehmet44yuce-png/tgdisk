"""TgDisk kurulum dosyasını üretir.

    python packaging/build.py                 # dist/TgDisk/ + dist/TgDisk-Kurulum-<sürüm>.exe
    python packaging/build.py --no-installer  # yalnız dist/TgDisk/

Gerekenler: `pip install -e .[gui,build]`, kurulum dosyası için Inno Setup 6
(`winget install --id JRSoftware.InnoSetup -e`). İndirilen dosyalar
packaging/downloads/ altında önbelleğe alınır ve SHA-256 ile doğrulanır.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DOWNLOADS = HERE / "downloads"
DIST = ROOT / "dist"
WORK = ROOT / "build"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))            # tgdisk bu kaynak ağacından (versions onu kullanır)
import versions as V  # noqa: E402


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, sha256: str, dest: Path) -> Path:
    """url'yi dest'e indirir; özet tutmazsa hiçbir dosya bırakmadan durur. dest zaten varsa
    ve özeti tutuyorsa yeniden indirmez."""
    if dest.is_file() and _sha256(dest) == sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        got = _sha256(part)
        if got != sha256:
            raise SystemExit(f"SHA-256 tutmadı: {url}\n  beklenen {sha256}\n  gelen    {got}")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


def rclone_files() -> tuple[Path, Path]:
    zpath = fetch(V.RCLONE_ZIP_URL, V.RCLONE_ZIP_SHA256, DOWNLOADS / Path(V.RCLONE_ZIP_URL).name)
    lic = fetch(V.RCLONE_LICENSE_URL, V.RCLONE_LICENSE_SHA256, DOWNLOADS / "rclone-LICENSE.txt")
    exe = DOWNLOADS / f"rclone-{V.RCLONE_VERSION}.exe"
    if not exe.is_file():
        with zipfile.ZipFile(zpath) as z:
            name = next(n for n in z.namelist() if n.endswith("/rclone.exe"))
            exe.write_bytes(z.read(name))
    return exe, lic


def run(cmd: list[str]) -> None:
    print("$", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=ROOT, creationflags=NO_WINDOW)


def build_app() -> Path:
    exe, lic = rclone_files()
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", str(DIST), "--workpath", str(WORK), str(HERE / "tgdisk.spec")])
    app = DIST / "TgDisk"
    shutil.copy2(exe, app / "rclone.exe")
    shutil.copy2(lic, app / "rclone-LICENSE.txt")
    return app


def smoke(app: Path, version: str) -> None:
    """Paketlenmiş programlar açılıyor mu: tgdisk.exe sürümü, sihirbazın gizli öz sınaması."""
    import json
    import tempfile
    out = subprocess.run([str(app / "tgdisk.exe"), "--version"], capture_output=True, text=True,
                         timeout=60, creationflags=NO_WINDOW)
    if out.stdout.strip() != f"tgdisk {version}":
        raise SystemExit(f"tgdisk.exe --version beklenmedik: {out.stdout!r} {out.stderr!r}")
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp, "smoke.json")
        subprocess.run([str(app / "TgDisk-Sihirbaz.exe"), "--home", str(Path(tmp, "home")),
                        "--smoke", str(result)], timeout=120, creationflags=NO_WINDOW)
        got = json.loads(result.read_text(encoding="utf-8")) if result.exists() else None
    if not got or not str(got.get("band", "")).startswith("Adım 1") or got.get("api") != "function":
        raise SystemExit(f"Sihirbaz öz sınaması geçmedi: {got}")
    print(f"Öz sınama tamam: {got}")
    with tempfile.TemporaryDirectory() as tmp:                  # tepsi pencereleri
        result = Path(tmp, "pencere.json")
        subprocess.run([str(app / "TgDisk-Sihirbaz.exe"), "--home", str(Path(tmp, "home")),
                        "--pencere", "guncellemeler", "--smoke", str(result)], timeout=120,
                       creationflags=NO_WINDOW)
        got = json.loads(result.read_text(encoding="utf-8")) if result.exists() else None
    if not got or got.get("kod") != "P-0001":
        raise SystemExit(f"Güncellemeler penceresi öz sınaması geçmedi: {got}")
    print(f"Pencere öz sınaması tamam: {got}")


def release_assets(installer: Path) -> list[Path]:
    """GitHub sürümüne yüklenecek üç dosya: kurulum, özeti (.sha256) ve sürüm notları.
    Güncelleme denetimi bu adları arar (tgdisk/updater.py)."""
    installer = Path(installer)
    sha = installer.with_name(installer.name + ".sha256")
    sha.write_text(f"{_sha256(installer)}  {installer.name}\n", encoding="utf-8")
    notes = installer.with_name("guncellemeler.json")
    shutil.copy2(ROOT / "tgdisk" / "gui" / "assets" / "guncellemeler.json", notes)
    return [installer, sha, notes]


def find_iscc() -> Path:
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("ProgramFiles", "")):
        for sub in ("Programs/Inno Setup 6", "Inno Setup 6"):
            p = Path(base, sub, "ISCC.exe")
            if base and p.is_file():
                return p
    raise SystemExit("Inno Setup 6 bulunamadı: winget install --id JRSoftware.InnoSetup -e")


def build_installer(version: str) -> Path:
    run([str(find_iscc()), "/Qp",
         f"/DAppVersion={version}",
         f"/DSourceDir={DIST / 'TgDisk'}",
         f"/DOutputDir={DIST}",
         f"/DWinFspUrl={V.WINFSP_MSI_URL}",
         f"/DWinFspSha256={V.WINFSP_MSI_SHA256}",
         f"/DWebView2Url={V.WEBVIEW2_BOOTSTRAPPER_URL}",
         str(HERE / "tgdisk.iss")])
    return DIST / f"TgDisk-Kurulum-{version}.exe"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="TgDisk kurulum dosyasını üretir")
    ap.add_argument("--no-installer", action="store_true", help="yalnız dist/TgDisk/")
    args = ap.parse_args(argv)
    from tgdisk import __version__
    app = build_app()
    print(f"Paket: {app}")
    smoke(app, __version__)
    if not args.no_installer:
        for p in release_assets(build_installer(__version__)):
            print(f"Sürüm dosyası: {p}")
        print("Yayınlamak için: python packaging/publish.py --dry-run, sonra --dry-run olmadan")


if __name__ == "__main__":
    main()
