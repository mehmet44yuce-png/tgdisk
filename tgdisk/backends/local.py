"""Yerel klasör arka ucu: geliştirme ve testler için Telegram'ın yerine geçer.

Her mesaj `<id>.bin` dosyasıdır; Telegram'daki belge adı yanındaki `<id>.name`
dosyasında, sabitlenen mesaj `_pinned` dosyasında durur. Aynı klasörü kullanan
iki örnek, aynı kanala bağlı iki bilgisayar gibi davranır.
"""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from .base import Backend, BackendError, ChannelDoc, ProgressFn


class LocalBackend(Backend):
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()

    def _path(self, msg_id: int) -> Path:
        return self.root / f"{msg_id:012d}.bin"

    def _name_path(self, msg_id: int) -> Path:
        return self.root / f"{msg_id:012d}.name"

    async def _next_id(self) -> int:
        counter = self.root / "_counter"
        n = int(counter.read_text()) + 1 if counter.exists() else 1
        counter.write_text(str(n))
        return n

    async def upload(self, file_path: Path, display_name: str,
                     progress: ProgressFn | None = None) -> int:
        async with self._lock:
            msg_id = await self._next_id()
        dst = self._path(msg_id)
        tmp = dst.with_suffix(".part")
        await asyncio.to_thread(shutil.copyfile, file_path, tmp)
        self._name_path(msg_id).write_text(display_name, encoding="utf-8")
        os.replace(tmp, dst)
        if progress:
            size = dst.stat().st_size
            progress(size, size)
        return msg_id

    async def read(self, msg_id: int, offset: int, length: int) -> bytes:
        p = self._path(msg_id)
        if not p.exists():
            raise BackendError(f"Mesaj yok: {msg_id}")

        def _r() -> bytes:
            with open(p, "rb") as f:
                f.seek(offset)
                return f.read(length)

        data = await asyncio.to_thread(_r)
        if len(data) != length:
            raise BackendError(f"Kısa okuma: mesaj {msg_id}, {len(data)}/{length}")
        return data

    async def delete(self, msg_ids: list[int]) -> None:
        for m in msg_ids:
            self._path(m).unlink(missing_ok=True)
            self._name_path(m).unlink(missing_ok=True)

    async def size(self, msg_id: int) -> int | None:
        p = self._path(msg_id)
        return p.stat().st_size if p.exists() else None

    async def iter_messages(self):
        for p in sorted(self.root.glob("*.bin")):
            yield int(p.stem)

    # ------------------------------------------------ kanal belgeleri

    def _doc(self, msg_id: int) -> ChannelDoc | None:
        p = self._path(msg_id)
        try:
            size = p.stat().st_size
        except FileNotFoundError:
            return None
        np = self._name_path(msg_id)
        name = np.read_text(encoding="utf-8") if np.exists() else p.name
        return ChannelDoc(msg_id, name, size)

    def _ids(self) -> list[int]:
        return sorted(int(p.stem) for p in self.root.glob("*.bin"))

    async def list_after(self, after_id: int) -> list[ChannelDoc]:
        docs = (self._doc(m) for m in self._ids() if m > after_id)
        return [d for d in docs if d is not None]

    async def latest_doc(self, suffix: str) -> ChannelDoc | None:
        for m in reversed(self._ids()):
            d = self._doc(m)
            if d is not None and d.name.endswith(suffix):
                return d
        return None

    async def pin(self, msg_id: int) -> None:
        if self._doc(msg_id) is None:
            raise BackendError(f"Mesaj yok: {msg_id}")
        (self.root / "_pinned").write_text(str(msg_id))

    async def pinned(self) -> ChannelDoc | None:
        p = self.root / "_pinned"
        return self._doc(int(p.read_text())) if p.exists() else None
