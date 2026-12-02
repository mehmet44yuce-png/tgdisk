"""Yerel klasör arka ucu: geliştirme ve testler için Telegram'ın yerine geçer."""

from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

from .base import Backend, BackendError, ProgressFn


class LocalBackend(Backend):
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()

    def _path(self, msg_id: int) -> Path:
        return self.root / f"{msg_id:012d}.bin"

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

    async def size(self, msg_id: int) -> int | None:
        p = self._path(msg_id)
        return p.stat().st_size if p.exists() else None

    async def iter_messages(self):
        for p in sorted(self.root.glob("*.bin")):
            yield int(p.stem)
