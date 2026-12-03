"""Kullanıcıya görünen sürüm kaydı (Güncellemeler penceresi) ve sayfa/pencere kodları.

Kayıt: tgdisk/gui/assets/guncellemeler.json (yeniden eskiye). Kodlar: kodlar.json.
Okundu bilgisi: <veri klasörü>/okunan-surumler.json.
"""

from __future__ import annotations

import json
import re
from importlib import resources
from pathlib import Path

TURLER = {"yeni": "Yeni özellik", "iyilestirme": "İyileştirme",
          "duzeltme": "Düzeltme", "guvenlik": "Güvenlik"}
_VERSION_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def _assets():
    return resources.files("tgdisk.gui") / "assets"


def parse_version(s: str) -> tuple[int, int, int]:
    """'0.3.0' ya da 'v0.3.0' → (0, 3, 0). Ön sürüm ve bozuk etiket → ValueError."""
    m = _VERSION_RE.fullmatch((s or "").strip())
    if not m:
        raise ValueError(f"Geçersiz sürüm: {s!r}")
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def load_codes() -> dict[str, str]:
    raw = json.loads((_assets() / "kodlar.json").read_text(encoding="utf-8"))
    return {r["kod"]: r["ad"] for r in raw}


def load_changelog(path: Path | None = None) -> list[dict]:
    p = Path(path) if path else (_assets() / "guncellemeler.json")
    return json.loads(p.read_text(encoding="utf-8"))


def validate_changelog(data: list[dict], codes: set[str]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    prev = None
    for rec in data:
        v = rec.get("surum", "")
        try:
            pv = parse_version(v)
        except ValueError:
            errors.append(f"{v!r}: geçersiz sürüm")
            continue
        if v in seen:
            errors.append(f"{v}: tekrar eden sürüm")
        seen.add(v)
        if prev is not None and pv > prev:
            errors.append(f"{v}: sıra yeniden eskiye değil")
        prev = pv
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rec.get("tarih", "")):
            errors.append(f"{v}: tarih YYYY-AA-GG değil")
        items = rec.get("maddeler") or []
        if not items:
            errors.append(f"{v}: madde yok")
        for it in items:
            if it.get("tur") not in TURLER:
                errors.append(f"{v}: bilinmeyen tür {it.get('tur')!r}")
            metin = it.get("metin", "")
            if len(metin) < 15:
                errors.append(f"{v}: metin çok kısa {metin!r}")
            kod = it.get("kod")
            if kod is not None and kod not in codes:
                errors.append(f"{v}: kayıtlı olmayan kod {kod}")
    return errors


def _read_file(home: Path) -> Path:
    return Path(home) / "okunan-surumler.json"


def unread(home: Path, changelog: list[dict]) -> list[str]:
    """Okunmamış sürümler. Kayıt dosyası yoksa yalnız güncel (en yeni) sürüm okunmamıştır."""
    if not changelog:
        return []
    try:
        read = set(json.loads(_read_file(home).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        read = {r["surum"] for r in changelog[1:]}
    return [r["surum"] for r in changelog if r["surum"] not in read]


def mark_read(home: Path, versions: list[str]) -> None:
    p = _read_file(home)
    try:
        read = set(json.loads(p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        read = {r["surum"] for r in load_changelog()}
        read -= set(unread(home, load_changelog()))
    read |= set(versions)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sorted(read)), encoding="utf-8")
