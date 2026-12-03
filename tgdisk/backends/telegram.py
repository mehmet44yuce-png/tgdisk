"""Telegram arka ucu (Telethon / MTProto).

- Kendi API ID / API hash'iniz ile çalışır (my.telegram.org).
- Oturum Telethon StringSession olarak tutulur ve ana anahtarla şifrelenip
  diske yazılır (session.enc); parola olmadan oturum dosyası işe yaramaz.
- Parçalar özel bir kanala belge olarak yüklenir. Belge adları rastgeledir;
  gerçek dosya adları Telegram'a hiç gitmez.
- Flood-wait (hız sınırı) uyarılarında Telethon otomatik bekler; bitiş zamanı
  wait_until() ile sürücü durumuna ve günlüğe yansır.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections import OrderedDict
from pathlib import Path
from typing import Awaitable, Callable

from telethon import TelegramClient, errors, utils
from telethon.sessions import StringSession
from telethon.tl import functions, types

from .base import Backend, BackendError, ChannelDoc, ProgressFn

CHUNK = 512 * 1024  # Telegram indirme isteği: 4 KiB katı, 1 MiB'ı bölen; 512 KiB en büyüğü

# Telegram'da görünen adlar bilinçli olarak nötr: "disk/depolama" ya da program adı geçmez.
# Kanal adı config.json → channel_title ile seçilir, sonradan Telegram'dan da değiştirilebilir;
# program kanalı id ile bulur.
CHANNEL_TITLE = "Arşiv"
DEVICE_MODEL = "PC"
APP_VERSION = "1.0"


class TelegramBackend(Backend):
    def __init__(self, api_id: int, api_hash: str, session_string: str = "",
                 channel_id: int | None = None, channel_access_hash: int | None = None,
                 flood_sleep_threshold: int = 24 * 3600,
                 on_session_change: Callable[[str], None] | None = None):
        self.client = TelegramClient(
            StringSession(session_string or None), api_id, api_hash,
            flood_sleep_threshold=flood_sleep_threshold,
            device_model=DEVICE_MODEL, app_version=APP_VERSION,
        )
        self.channel_id = channel_id
        self.channel_access_hash = channel_access_hash
        self._on_session_change = on_session_change
        self._msg_cache: OrderedDict[int, types.Message] = OrderedDict()
        self._msg_lock = asyncio.Lock()

    # ------------------------------------------------------------ oturum

    async def connect(self) -> None:
        await self.client.connect()
        if not await self.client.is_user_authorized():
            raise BackendError("Telegram oturumu açık değil. 'tgdisk login' çalıştırın.")

    async def close(self) -> None:
        self._save_session()
        await self.client.disconnect()

    def _save_session(self) -> None:
        if self._on_session_change:
            self._on_session_change(self.client.session.save())

    async def login_interactive(self,
                                phone: Callable[[], str],
                                code: Callable[[], str],
                                password: Callable[[], str]) -> str:
        """Telefon + kod (+ iki adımlı doğrulama) ile giriş. Kullanıcı adını döner."""
        await self.client.start(phone=phone, code_callback=code, password=password)
        self._save_session()
        me = await self.client.get_me()
        return utils.get_display_name(me)

    async def login_qr(self, show_url: Callable[[str], Awaitable[None] | None],
                       password: Callable[[], str | Awaitable[str]], timeout: int = 120) -> str:
        """Telegram uygulamasıyla QR okutarak giriş. QR içeriği (tg://login?...) show_url'e verilir."""
        await self.client.connect()
        qr = await self.client.qr_login()
        while True:
            r = show_url(qr.url)
            if asyncio.iscoroutine(r):
                await r
            try:
                await qr.wait(timeout=min(timeout, 30))
                break
            except asyncio.TimeoutError:
                timeout -= 30
                if timeout <= 0:
                    raise BackendError("QR ile giriş zaman aşımına uğradı")
                await qr.recreate()
            except errors.SessionPasswordNeededError:
                # telefonla girişteki gibi: yanlış iki adımlı parolada 3 kez sorar
                for attempt in range(3):
                    pw = password()
                    if inspect.isawaitable(pw):
                        pw = await pw
                    try:
                        await self.client.sign_in(password=pw)
                        break
                    except errors.PasswordHashInvalidError:
                        if attempt == 2:
                            raise
                break
        self._save_session()
        me = await self.client.get_me()
        return utils.get_display_name(me)

    async def create_channel(self, title: str = CHANNEL_TITLE) -> tuple[int, int]:
        r = await self.client(functions.channels.CreateChannelRequest(
            title=title, about="", broadcast=True))
        ch = r.chats[0]
        self.channel_id, self.channel_access_hash = ch.id, ch.access_hash
        return ch.id, ch.access_hash

    def wait_until(self) -> float | None:
        """Telegram'ın verdiği hız sınırı cezası (flood wait) sürüyorsa bitiş zamanı.
        Telethon cezayı sessizce bekler; bitiş zamanlarını istek türü başına tutar."""
        due = max((getattr(self.client, "_flood_waited_requests", None) or {}).values(),
                  default=0.0)
        return due if due > time.time() else None

    @property
    def peer(self) -> types.InputPeerChannel:
        if self.channel_id is None or self.channel_access_hash is None:
            raise BackendError("Depolama kanalı ayarlı değil")
        return types.InputPeerChannel(self.channel_id, self.channel_access_hash)

    # ------------------------------------------------------------ mesajlar

    async def _message(self, msg_id: int, refresh: bool = False) -> types.Message | None:
        async with self._msg_lock:
            if not refresh and msg_id in self._msg_cache:
                self._msg_cache.move_to_end(msg_id)
                return self._msg_cache[msg_id]
        m = await self.client.get_messages(self.peer, ids=msg_id)
        if m is None or not getattr(m, "document", None):
            return None
        async with self._msg_lock:
            self._msg_cache[msg_id] = m
            while len(self._msg_cache) > 512:
                self._msg_cache.popitem(last=False)
        return m

    async def upload(self, file_path: Path, display_name: str,
                     progress: ProgressFn | None = None) -> int:
        msg = await self.client.send_file(
            self.peer, file=str(file_path), force_document=True,
            attributes=[types.DocumentAttributeFilename(display_name)],
            progress_callback=progress, silent=True,
        )
        async with self._msg_lock:
            self._msg_cache[msg.id] = msg
        return msg.id

    async def read(self, msg_id: int, offset: int, length: int) -> bytes:
        if length <= 0:
            return b""
        for attempt in range(2):
            m = await self._message(msg_id, refresh=attempt > 0)
            if m is None:
                raise BackendError(f"Telegram'da mesaj yok: {msg_id}")
            start = offset - offset % CHUNK
            end = offset + length
            n_chunks = -(-(end - start) // CHUNK)
            buf = bytearray()
            try:
                async for chunk in self.client.iter_download(
                        m.document, offset=start, request_size=CHUNK, chunk_size=CHUNK,
                        limit=n_chunks, file_size=m.document.size):
                    buf += chunk
            except (errors.FileReferenceExpiredError, errors.FileReferenceInvalidError):
                continue  # dosya referansı eskidi: mesajı yeniden al
            data = bytes(buf[offset - start: offset - start + length])
            if len(data) != length:
                raise BackendError(f"Kısa okuma: mesaj {msg_id}, {len(data)}/{length}")
            return data
        raise BackendError(f"Dosya referansı yenilenemedi: mesaj {msg_id}")

    async def delete(self, msg_ids: list[int]) -> None:
        for i in range(0, len(msg_ids), 100):
            batch = msg_ids[i:i + 100]
            await self.client.delete_messages(self.peer, batch, revoke=True)
            async with self._msg_lock:
                for m in batch:
                    self._msg_cache.pop(m, None)

    async def size(self, msg_id: int) -> int | None:
        m = await self._message(msg_id)
        return m.document.size if m else None

    async def iter_messages(self):
        async for m in self.client.iter_messages(self.peer):
            if getattr(m, "document", None):
                yield m.id

    # ------------------------------------------------------------ kanal belgeleri

    @staticmethod
    def _doc(m) -> ChannelDoc | None:
        if m is None or not getattr(m, "document", None) or m.file is None:
            return None
        return ChannelDoc(m.id, m.file.name or "", m.file.size or 0)

    async def list_after(self, after_id: int) -> list[ChannelDoc]:
        out: list[ChannelDoc] = []
        async for m in self.client.iter_messages(self.peer, min_id=after_id, reverse=True):
            d = self._doc(m)
            if d is not None:
                out.append(d)
        return out

    async def latest_doc(self, suffix: str) -> ChannelDoc | None:
        async for m in self.client.iter_messages(self.peer):
            d = self._doc(m)
            if d is not None and d.name.endswith(suffix):
                return d
        return None

    async def pin(self, msg_id: int) -> None:
        await self.client.pin_message(self.peer, msg_id, notify=False)

    async def pinned(self) -> ChannelDoc | None:
        m = await self.client.get_messages(self.peer, ids=types.InputMessagePinned())
        return self._doc(m)

    async def owned_channels(self) -> list[tuple[int, int, str]]:
        """Bu hesabın sahibi olduğu yayın kanalları: (id, access_hash, başlık)."""
        out = []
        async for d in self.client.iter_dialogs():
            ent = d.entity
            if (d.is_channel and getattr(ent, "broadcast", False)
                    and getattr(ent, "creator", False)):
                out.append((ent.id, ent.access_hash, d.name or ""))
        return out
