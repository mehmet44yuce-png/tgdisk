"""TgDisk Linux paketi (.deb) üretir. Ubuntu 22.04'te (GitHub Actions) çalıştırılır.

    python packaging/build_deb.py      # dist/tgdisk_<sürüm>_amd64.deb + .sha256

Gerekenler: sistem Python'u + python3-gi (apt), `pip install -e .[gui,build]`, dpkg-deb.
Kurulum yeri /opt/tgdisk; menüde "TgDisk"; /usr/bin/tgdisk komutu.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIST = ROOT / "dist"
WORK = ROOT / "build"
DOWNLOADS = HERE / "downloads"

DEPENDS = ", ".join([
    "fuse3",
    "libgtk-3-0",
    "gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0",
    "gir1.2-ayatanaappindicator3-0.1 | gir1.2-appindicator3-0.1",
    "pkexec | policykit-1",          # güncelleme kurulumu (sistem parolası)
    "xdg-utils",                     # "Dosya yöneticisinde aç"
])


def control_text(version: str) -> str:
    return (f"Package: tgdisk\n"
            f"Version: {version}\n"
            "Section: utils\n"
            "Priority: optional\n"
            "Architecture: amd64\n"
            f"Depends: {DEPENDS}\n"
            "Recommends: gnome-keyring\n"
            "Maintainer: TgDisk <noreply@github.com>\n"
            "Homepage: https://www.guvengroup.com.tr\n"
            "Description: Telegram tabanli, uctan uca sifreli dosya klasoru\n"
            " Dosyalar sifrelenip ozel bir Telegram kanalinda saklanir ve ev\n"
            " klasorundeki TgDisk klasorunde normal dosyalar gibi acilir.\n")


def desktop_text() -> str:
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=TgDisk\n"
            "Comment=TgDisk klasörünü aç ya da ayarla\n"
            "Exec=/opt/tgdisk/TgDisk-Sihirbaz --baslat\n"
            "Icon=tgdisk\n"
            "Terminal=false\n"
            "Categories=Utility;FileTools;\n")


def layout(app_dir: Path, root: Path, version: str, icon_png: Path) -> Path:
    """dpkg-deb için paket ağacını root altında kurar."""
    if root.exists():
        shutil.rmtree(root)
    opt = root / "opt" / "tgdisk"
    shutil.copytree(app_dir, opt, symlinks=True)
    for exe in ("tgdisk", "TgDisk-Sihirbaz", "rclone"):
        p = opt / exe
        if p.exists():
            p.chmod(0o755)
    bin_dir = root / "usr" / "bin"
    bin_dir.mkdir(parents=True)
    link = bin_dir / "tgdisk"
    try:
        link.symlink_to("/opt/tgdisk/tgdisk")
    except OSError:                                       # Windows'ta test: bağlantı yok
        pass
    apps = root / "usr" / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "tgdisk.desktop").write_text(desktop_text(), encoding="utf-8")
    icons = root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    icons.mkdir(parents=True)
    shutil.copyfile(icon_png, icons / "tgdisk.png")
    deb = root / "DEBIAN"
    deb.mkdir()
    (deb / "control").write_text(control_text(version), encoding="utf-8")
    return root


def write_sha(path: Path) -> Path:
    h = hashlib.sha256(path.read_bytes()).hexdigest()
    out = path.with_name(path.name + ".sha256")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{h}  {path.name}\n")
    return out


def _rclone(dest_dir: Path) -> None:
    sys.path.insert(0, str(HERE))
    sys.path.insert(0, str(ROOT))
    import build as B
    import versions as V
    z = B.fetch(V.RCLONE_LINUX_ZIP_URL, V.RCLONE_LINUX_ZIP_SHA256,
                DOWNLOADS / Path(V.RCLONE_LINUX_ZIP_URL).name)
    with zipfile.ZipFile(z) as zf:
        name = next(n for n in zf.namelist() if n.endswith("/rclone"))
        with zf.open(name) as src, open(dest_dir / "rclone", "wb") as dst:
            shutil.copyfileobj(src, dst)
    (dest_dir / "rclone").chmod(0o755)
    lic = B.fetch(V.RCLONE_LICENSE_URL, V.RCLONE_LICENSE_SHA256, DOWNLOADS / "rclone-COPYING")
    shutil.copyfile(lic, dest_dir / "rclone-LICENSE.txt")


def _icon_png(out: Path) -> Path:
    from PIL import Image
    Image.open(ROOT / "tgdisk" / "gui" / "assets" / "tgdisk.ico").resize((256, 256)).save(out)
    return out


def main() -> None:
    sys.path.insert(0, str(ROOT))
    from tgdisk import __version__ as version
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(DIST), "--workpath", str(WORK),
                    str(HERE / "tgdisk-linux.spec")], check=True)
    app = DIST / "TgDisk"
    _rclone(app)
    root = layout(app, WORK / "deb-kok", version, _icon_png(WORK / "tgdisk.png"))
    out = DIST / f"tgdisk_{version}_amd64.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(root), str(out)],
                   check=True)
    sha = write_sha(out)
    print(f"Paket: {out}\nÖzet:  {sha}")


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
