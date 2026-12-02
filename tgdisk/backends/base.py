"""Depolama arka ucu arayüzü.

Arka uç "mesaj" kavramıyla çalışır: her parça dosyası bir mesajdır ve
tam sayı kimliğiyle (msg_id) anılır. Telegram'da bu gerçek mesaj kimliğidir.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import AsyncIterator, Callable

ProgressFn = Callable[[int, int], None]  # (gönderilen, toplam)


class BackendError(Exception):
    pass


class Backend(ABC):
    async def connect(self) -> None:  # noqa: B027
        pass

    async def close(self) -> None:  # noqa: B027
        pass

    @abstractmethod
    async def upload(self, file_path: Path, display_name: str,
                     progress: ProgressFn | None = None) -> int:
        """Dosyayı yükler, mesaj kimliğini döner."""

    @abstractmethod
    async def read(self, msg_id: int, offset: int, length: int) -> bytes:
        """Mesajdaki belgenin [offset, offset+length) aralığını döner."""

    @abstractmethod
    async def delete(self, msg_ids: list[int]) -> None:
        """Mesajları kalıcı olarak siler. Zaten olmayanlar hata vermez."""

    @abstractmethod
    async def size(self, msg_id: int) -> int | None:
        """Belge boyutu; mesaj yoksa None."""

    async def iter_messages(self) -> AsyncIterator[int]:
        """Kanaldaki tüm parça mesajlarının kimlikleri (kurtarma için)."""
        raise NotImplementedError
        yield 0  # pragma: no cover
