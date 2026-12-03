"""Yeni TgDisk sürümünü GitHub'da yayınlar (build.py'den sonra).

    python packaging/publish.py --dry-run     # denetler, çalıştıracağı komutu yazar
    python packaging/publish.py               # gh release create v<sürüm> ... (üç dosya)

Önce denetler: dist/ içinde bu sürümün kurulum dosyası, özeti ve sürüm notları var mı,
özet tutuyor mu, sürüm notlarında bu sürümün kaydı var mı. Kurulu programların güncelleme
denetimi tam bu üç dosya adını arar (tgdisk/updater.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

TUR_ADI = {"yeni": "Yeni özellik", "iyilestirme": "İyileştirme", "duzeltme": "Düzeltme",
           "guvenlik": "Güvenlik"}


def release_notes(version: str) -> str:
    """GitHub sürüm sayfası metni: guncellemeler.json'daki bu sürümün kaydından."""
    data = json.loads((ROOT / "tgdisk" / "gui" / "assets" / "guncellemeler.json")
                      .read_text(encoding="utf-8"))
    entry = next((e for e in data if e.get("surum") == version), None)
    if entry is None:
        raise SystemExit(f"guncellemeler.json'da {version} için kayıt yok")
    lines = [f"## {entry.get('baslik', 'TgDisk ' + version)}", ""]
    for m in entry.get("maddeler", []):
        lines.append(f"- **{TUR_ADI.get(m.get('tur'), m.get('tur'))}:** {m.get('metin')}")
    lines += ["", "Kurulum: `TgDisk-Kurulum-" + version + ".exe` dosyasını indirip çalıştırın. "
              "Kurulu TgDisk bu sürümü kendisi bulur ve sorar."]
    return "\n".join(lines) + "\n"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_assets(dist: Path, version: str) -> list[Path]:
    exe = dist / f"TgDisk-Kurulum-{version}.exe"
    files = [exe, dist / (exe.name + ".sha256"), dist / "guncellemeler.json"]
    missing = [p.name for p in files if not p.is_file()]
    if missing:
        others = sorted(p.name for p in dist.glob("TgDisk-Kurulum-*.exe")) if dist.is_dir() else []
        hint = f" (klasörde: {', '.join(others)}; program sürümü {version})" if others else ""
        raise SystemExit(f"{dist} içinde bulunamadı: {', '.join(missing)}{hint}. "
                         "Önce: python packaging/build.py")
    want = files[1].read_text(encoding="utf-8").split()[0].lower()
    if _sha256(exe) != want:
        raise SystemExit(f"SHA-256 tutmadı: {exe.name} özet dosyasıyla uyuşmuyor; yeniden derleyin")
    notes = json.loads(files[2].read_text(encoding="utf-8"))
    if not any(e.get("surum") == version for e in notes):
        raise SystemExit(f"Yüklenecek guncellemeler.json'da {version} kaydı yok")
    return files


def main(argv: list[str] | None = None) -> None:
    from tgdisk import __version__
    ap = argparse.ArgumentParser(description="TgDisk sürümünü GitHub'da yayınlar")
    ap.add_argument("--dist", default=str(ROOT / "dist"))
    ap.add_argument("--dry-run", action="store_true", help="yalnız denetle ve komutu yaz")
    args = ap.parse_args(argv)
    version = __version__
    files = check_assets(Path(args.dist), version)
    notes_text = release_notes(version)
    tmp = Path(tempfile.gettempdir()) / f"tgdisk-surum-notu-{version}.md"
    tmp.write_text(notes_text, encoding="utf-8")
    cmd = ["gh", "release", "create", f"v{version}", *map(str, files),
           "--title", f"TgDisk {version}", "--notes-file", str(tmp), "--latest"]
    print("$", " ".join(cmd))
    if args.dry_run:
        print("(kuru çalıştırma: hiçbir şey yayınlanmadı)")
        print(notes_text)
        return
    subprocess.run(cmd, check=True, cwd=ROOT,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    print(f"Yayınlandı: v{version}")


if __name__ == "__main__":
    main()
