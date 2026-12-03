"""Günlük yükleme sınırı ve toplu yükleme uyarısı.

Son 24 saatte Telegram'a yüklenen (dizindeki upload_log) ile rclone kuyruğunda bekleyen
toplamı `gunluk_sinir_gb` / `gunluk_sinir_dosya`'yı aşarsa "toplu yükleme" durumu açılır:
P-0003 penceresi bir kez sorar, cevap verilmezse güvenli hız geçerlidir (sınırı aşan yükleme
ertelenir). "Riski alıyorum" (toplu.json: secim=risk) kuyruk boşalınca ya da 24 saat dolunca
biter.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

GIB = 1024 ** 3
DAY = 24 * 3600


def bulk_warning(lim: "Limiter", nbytes: int, files: int) -> str | None:
    """Komut satırı `put` için: bu yükleme son 24 saatle birlikte sınırı aşıyorsa uyarı metni.
    Komut satırı yavaşlatılmaz; yalnızca sorulur."""
    used_b, used_f = lim.usage()
    if used_b + nbytes <= lim.limit_bytes and used_f + files <= lim.limit_files:
        return None
    return (f"Dikkat: son 24 saatte {used_b / GIB:.1f} GB / {used_f} dosya yüklendi; bu iş "
            f"{nbytes / GIB:.1f} GB / {files} dosya ekliyor. Günlük güvenli sınır "
            f"{int(lim.cfg.gunluk_sinir_gb)} GB / {lim.limit_files} dosya. Kısa sürede çok "
            f"yükleme Telegram hesabının kısıtlanmasına yol açabilir.")


class Limiter:
    def __init__(self, index, cfg, home: Path, clock=time.time, cache_dir: Path | None = None):
        self.index, self.cfg, self.home = index, cfg, Path(home)
        self.clock = clock
        self.cache_dir = Path(cache_dir) if cache_dir else self.home
        self.queue_bytes = 0
        self.queue_files = 0

    # ------------------------------------------------------------ durum dosyası

    @property
    def _file(self) -> Path:
        return self.home / "toplu.json"

    def _read(self) -> dict:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict) -> None:
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self._file)

    # ------------------------------------------------------------ ölçüm

    @property
    def limit_bytes(self) -> int:
        return int(self.cfg.gunluk_sinir_gb) * GIB

    @property
    def limit_files(self) -> int:
        return int(self.cfg.gunluk_sinir_dosya)

    def usage(self) -> tuple[int, int]:
        return self.index.usage_since(self.clock() - DAY)

    def set_queue(self, nbytes: int, files: int) -> None:
        """rclone kuyruğu (sürücü izleyicisi besler). Kuyruk boşalınca toplu iş biter."""
        had = self.queue_files
        self.queue_bytes, self.queue_files = max(0, int(nbytes)), max(0, int(files))
        # yalnız dolu kuyruk boşalınca: kopya başlarken (kuyruk henüz 0 görünürken) verilen
        # "riski alıyorum" seçimi silinmesin
        if self.queue_files == 0 and had > 0:
            data = self._read()
            if data:
                self._write({})                 # risk seçimi ve "soruldu" sıfırlanır

    def _risk(self) -> bool:
        data = self._read()
        if data.get("secim") != "risk":
            return False
        return self.clock() - float(data.get("zaman", 0)) < DAY

    def _over(self) -> bool:
        used_b, used_f = self.usage()
        return (used_b + self.queue_bytes > self.limit_bytes
                or used_f + self.queue_files > self.limit_files)

    def mode(self) -> str:
        if self._risk():
            return "risk"
        return "guvenli" if self._over() else "normal"

    def state(self) -> dict:
        used_b, used_f = self.usage()
        mode = self.mode()
        days = max(self.queue_bytes / self.limit_bytes if self.limit_bytes else 0,
                   self.queue_files / self.limit_files if self.limit_files else 0)
        try:
            free = shutil.disk_usage(self.cache_dir).free / GIB
        except OSError:
            free = None
        return {"mod": mode, "uyari": mode == "guvenli",
                "bugun_gb": round(used_b / GIB, 1), "bugun_dosya": used_f,
                "sinir_gb": int(self.cfg.gunluk_sinir_gb), "sinir_dosya": self.limit_files,
                "bekleyen_gb": round(self.queue_bytes / GIB, 1),
                "bekleyen_dosya": self.queue_files, "tahmini_gun": round(days, 1),
                "bos_yer_gb": None if free is None else round(free, 1)}

    def should_prompt(self) -> bool:
        """Toplu iş başına bir kez True (P-0003 kendiliğinden açılsın)."""
        if self.mode() != "guvenli":
            return False
        data = self._read()
        if data.get("soruldu"):
            return False
        data["soruldu"] = self.clock()
        self._write(data)
        return True

    def allow(self, size: int) -> float:
        """0: şimdi yükle. >0: bu kadar saniye sonra yeniden denensin (güvenli hız)."""
        if self._risk():
            return 0.0
        now = self.clock()
        used_b, used_f = self.usage()
        if used_b == 0 and used_f == 0:
            return 0.0                          # boş pencerede sınırdan büyük tek dosya da gider
        if used_b + size <= self.limit_bytes and used_f + 1 <= self.limit_files:
            return 0.0
        # en eski yüklemeler pencereden çıktıkça yer açılır
        need_b = used_b + size - self.limit_bytes
        need_f = used_f + 1 - self.limit_files
        freed_b = freed_f = 0
        for ts, b, f in self.index.upload_times_since(now - DAY):
            freed_b += b
            freed_f += f
            if freed_b >= need_b and freed_f >= need_f:
                return max(1.0, ts + DAY - now)
        return float(DAY)
