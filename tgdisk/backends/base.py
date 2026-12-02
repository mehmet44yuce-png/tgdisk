"""Depolama arka ucu arayüzü.

Arka uç "mesaj" kavramıyla çalışır: her parça dosyası bir mesajdır ve
tam sayı kimliğiyle (msg_id) anılır. Telegram'da bu gerçek mesaj kimliğidir.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Callable

ProgressFn = Callable[[int, int], None]  # (gönderilen, toplam)


class BackendError(Exception):
    pass


@dataclass
class ChannelDoc:
    """Kanaldaki bir belge: mesaj kimliği, (anlamsız) belge adı, bayt boyutu."""
    msg_id: int
    name: str
    size: int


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

    # ------------------------------------------------ eşitleme için kanal belgeleri

    async def list_after(self, after_id: int) -> list[ChannelDoc]:
        """after_id'den sonraki belgeler, eskiden yeniye."""
        raise NotImplementedError

    async def latest_doc(self, suffix: str) -> ChannelDoc | None:
        """Adı suffix ile biten en yeni belge."""
        raise NotImplementedError

    async def download(self, msg_id: int) -> bytes:
        """Belgenin tamamı (küçük belgeler için)."""
        size = await self.size(msg_id)
        if size is None:
            raise BackendError(f"Mesaj yok: {msg_id}")
        return await self.read(msg_id, 0, size) if size else b""

    async def pin(self, msg_id: int) -> None:
        raise NotImplementedError

    async def pinned(self) -> ChannelDoc | None:
        """Son sabitlenen belge."""
        raise NotImplementedError

    def wait_until(self) -> float | None:
        """Sunucu hız sınırı yüzünden beklenen istek varsa bekleme bitişi (epoch), yoksa None."""
        return None

    async def iter_messages(self) -> AsyncIterator[int]:
        """Kanaldaki tüm parça mesajlarının kimlikleri (kurtarma için)."""
        raise NotImplementedError
        yield 0  # pragma: no cover
