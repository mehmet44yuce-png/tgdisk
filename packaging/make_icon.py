"""tgdisk/gui/assets/tgdisk.ico dosyasını üretir (ek kitaplık gerekmez).

Banknot yeşili köşeleri yuvarlak kare üzerinde pirinç renkli "T:". Çalıştırma:
    python packaging/make_icon.py
"""

from __future__ import annotations

import struct
from pathlib import Path

BG = (0x12, 0x3F, 0x3A)
FG = (0xB9, 0x8A, 0x2E)
SIZES = (16, 24, 32, 48, 64, 128)
SS = 4                                   # kenar yumuşatma için alt örnekleme
OUT = Path(__file__).resolve().parent.parent / "tgdisk" / "gui" / "assets" / "tgdisk.ico"


def _inside_rounded(x: float, y: float, r: float = 0.18) -> bool:
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


_SHAPES = [(0.14, 0.22, 0.62, 0.34),     # T'nin üst çizgisi
           (0.32, 0.22, 0.44, 0.80),     # T'nin gövdesi
           (0.66, 0.38, 0.78, 0.50),     # iki nokta
           (0.66, 0.66, 0.78, 0.78)]


def _sample(x: float, y: float) -> tuple[int, int, int, int]:
    if not _inside_rounded(x, y):
        return (0, 0, 0, 0)
    for x0, y0, x1, y1 in _SHAPES:
        if x0 <= x < x1 and y0 <= y < y1:
            return (*FG, 255)
    return (*BG, 255)


def _pixels(size: int) -> bytes:
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(SS):
                for sx in range(SS):
                    c = _sample((px + (sx + 0.5) / SS) / size, (py + (sy + 0.5) / SS) / size)
                    a = c[3]
                    acc[0] += c[0] * a
                    acc[1] += c[1] * a
                    acc[2] += c[2] * a
                    acc[3] += a
            n = SS * SS
            alpha = acc[3] // n
            if acc[3]:
                r, g, b = (acc[i] // acc[3] for i in range(3))
            else:
                r = g = b = 0
            row += bytes((b, g, r, alpha))              # BGRA
        rows.append(bytes(row))
    return b"".join(reversed(rows))                     # BMP: alttan üste


def _entry_image(size: int) -> bytes:
    mask_row = ((size + 31) // 32) * 4
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
                         size * size * 4 + mask_row * size, 0, 0, 0, 0)
    return header + _pixels(size) + bytes(mask_row * size)


def build() -> bytes:
    images = [_entry_image(s) for s in SIZES]
    out = struct.pack("<HHH", 0, 1, len(SIZES))
    offset = 6 + 16 * len(SIZES)
    for size, img in zip(SIZES, images):
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    return out + b"".join(images)


if __name__ == "__main__":
    OUT.write_bytes(build())
    print(f"yazıldı: {OUT} ({OUT.stat().st_size} bayt)")
