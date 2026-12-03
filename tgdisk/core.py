"""Disk çekirdeği: dizin + şifreleme + arka uç birleşimi.

Tüm yüksek seviye işlemler (yükleme, okuma, listeleme, taşıma, silme, doğrulama)
buradan yapılır. CLI, ileride WebDAV katmanı ve masaüstü arayüz bu sınıfı kullanır.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable

from . import crypto
from .backends.base import Backend, BackendError
from .config import BLOCK_SIZE
from .crypto import Layout, TAG_LEN
from .index import (AlreadyExists, Index, IndexError_, IsADirectory, Node, NotADirectory,
                    NotFound, Part, norm_path, split_path)

ProgressFn = Callable[[int, int], None]

READ_WINDOW = 32 * BLOCK_SIZE  # büyük okumalarda tek istekte çekilecek en fazla veri


class DiskError(Exception):
    pass


@dataclass
class VerifyProblem:
    path: str
    part: int | None
    problem: str


class Disk:
    def __init__(self, index: Index, backend: Backend, master_key: bytes, tmp_dir: Path,
                 blocks_per_part: int, cache_blocks: int = 64):
        self.index = index
        self.backend = backend
        self.master = master_key
        self.tmp_dir = Path(tmp_dir)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.blocks_per_part = blocks_per_part
        self._cache: OrderedDict[tuple[str, int], bytes] = OrderedDict()
        self._cache_max = cache_blocks
        self._fk_cache: dict[str, bytes] = {}   # uid → dosya anahtarı (id yeniden kullanılabilir)

    # ================================================================ başlangıç

    async def recover_interrupted(self) -> int:
        """Önceki çalışmada yarım kalan yüklemeleri temizler."""
        n = 0
        for node in self.index.stale_uploads():
            self.index.abort_file(node.id)
            n += 1
        for pattern in ("*.bin", "*.spool"):   # .spool: WebDAV PUT ara dosyası
            for p in self.tmp_dir.glob(pattern):
                p.unlink(missing_ok=True)
        await self.flush_orphans()
        return n

    # ================================================================ okuma tarafı

    def stat(self, path: str) -> Node:
        return self.index.resolve(path)

    def ls(self, path: str = "/") -> list[Node]:
        node = self.index.resolve(path)
        if not node.is_dir:
            return [node]
        return self.index.list_dir(node.id)

    def _file_key(self, node: Node) -> bytes:
        fk = self._fk_cache.get(node.uid)
        if fk is None:
            fk = crypto.unwrap_file_key(self.master, node.file_key)
            self._fk_cache[node.uid] = fk
        return fk

    async def read(self, node: Node, offset: int, length: int, use_cache: bool = True) -> bytes:
        """Dosyanın [offset, offset+length) aralığını çözüp döner (rastgele erişim)."""
        if node.is_dir:
            raise IsADirectory(node.name)
        if offset < 0 or length < 0:
            raise ValueError("Negatif konum/uzunluk")
        if offset >= node.size or length == 0:
            return b""
        length = min(length, node.size - offset)
        layout = Layout(node.size, node.blocks_per_part)
        fk = self._file_key(node)
        parts = {p.idx: p for p in self.index.parts(node.id)}

        b_first = offset // BLOCK_SIZE
        b_last = (offset + length - 1) // BLOCK_SIZE
        blocks: dict[int, bytes] = {}
        missing: list[int] = []
        for gb in range(b_first, b_last + 1):
            hit = self._cache.get((node.uid, gb)) if use_cache else None
            if hit is not None:
                self._cache.move_to_end((node.uid, gb))
                blocks[gb] = hit
            else:
                missing.append(gb)

        # Eksik blokları aynı parçada ardışık gruplar halinde çek
        for run in _runs(missing, layout):
            part_no, lb0 = layout.part_of(run[0])
            part = parts.get(part_no)
            if part is None:
                raise DiskError(f"Parça kaydı eksik: {node.name} parça {part_no}")
            start = layout.cipher_offset_in_part(lb0)
            sizes = [layout.block_plain_len(gb) + TAG_LEN for gb in run]
            raw = await self.backend.read(part.msg_id, start, sum(sizes))
            plain = await asyncio.to_thread(_decrypt_run, fk, layout, run, sizes, raw)
            for gb, data in zip(run, plain):
                blocks[gb] = data
                if use_cache:
                    self._cache_put((node.uid, gb), data)

        out = bytearray()
        for gb in range(b_first, b_last + 1):
            out += blocks[gb]
        rel = offset - b_first * BLOCK_SIZE
        return bytes(out[rel: rel + length])

    async def get(self, remote_path: str, local_path: Path | str,
                  progress: ProgressFn | None = None) -> Node:
        """Dosyayı indirip çözer; SHA-256 doğrulaması yapar."""
        node = self.index.resolve(remote_path)
        if node.is_dir:
            raise IsADirectory(norm_path(remote_path))
        local_path = Path(local_path)
        tmp = local_path.with_name(local_path.name + ".tgdisk-part")
        h = hashlib.sha256()
        done = 0
        with open(tmp, "wb") as f:
            while done < node.size:
                chunk = await self.read(node, done, READ_WINDOW, use_cache=False)
                h.update(chunk)
                await asyncio.to_thread(f.write, chunk)
                done += len(chunk)
                if progress:
                    progress(done, node.size)
        if node.sha256 and h.hexdigest() != node.sha256:
            tmp.unlink(missing_ok=True)
            raise DiskError(f"Bütünlük hatası: {norm_path(remote_path)} SHA-256 tutmuyor")
        os.replace(tmp, local_path)
        os.utime(local_path, (time.time(), node.mtime))
        if progress and node.size == 0:
            progress(0, 0)
        return node

    # ================================================================ yazma tarafı

    async def mkdir(self, path: str, parents: bool = False) -> Node:
        comps = split_path(path)
        if not comps:
            raise IndexError_("Kök klasör zaten var")
        if not parents:
            parent, name = self.index.parent_and_name(path)
            return self.index.mkdir(parent.id, name)
        node = self.index.resolve("/")
        for comp in comps:
            nxt = self.index.child(node.id, comp)
            if nxt is None:
                nxt = self.index.mkdir(node.id, comp)
            elif not nxt.is_dir:
                raise NotADirectory(f"Klasör değil: {comp}")
            node = nxt
        return node

    async def put(self, local_path: Path | str, remote_path: str,
                  progress: ProgressFn | None = None) -> Node:
        local_path = Path(local_path)
        st = local_path.stat()
        with open(local_path, "rb") as f:
            return await self.put_stream(f, st.st_size, remote_path, st.st_mtime, progress)

    async def put_stream(self, src: BinaryIO, size: int, remote_path: str,
                         mtime: float | None = None, progress: ProgressFn | None = None) -> Node:
        """Boyutu bilinen bir akışı şifreleyip yükler. Aynı adlı eski sürüm çöpe gider."""
        remote_path = norm_path(remote_path)
        parent, name = self.index.parent_and_name(remote_path)
        existing = self.index.child(parent.id, name)
        if existing is not None and existing.is_dir:
            raise IsADirectory(f"Aynı adda klasör var: {remote_path}")

        mtime = time.time() if mtime is None else mtime
        layout = Layout(size, self.blocks_per_part)
        fk = crypto.new_file_key()
        wrapped = crypto.wrap_file_key(self.master, fk)
        node = self.index.begin_file(parent.id, name, size, mtime, wrapped, self.blocks_per_part)
        sha = hashlib.sha256()
        try:
            for part_no in range(layout.total_parts):
                gb0 = part_no * layout.blocks_per_part
                gb1 = min(gb0 + layout.blocks_per_part, layout.total_blocks)
                header = self._header(node.uid, remote_path, part_no, layout, mtime, wrapped)
                tmp = self.tmp_dir / f"{node.uid}.{part_no}.bin"
                try:
                    plain_size, cipher_size = await asyncio.to_thread(
                        _write_part_file, tmp, header, src, sha, fk, layout, part_no, gb0, gb1)
                    base = gb0 * BLOCK_SIZE

                    def _p(sent: int, total: int, base=base, plain_size=plain_size) -> None:
                        if progress and total:
                            progress(base + int(plain_size * sent / total), size)

                    msg_id = await self.backend.upload(tmp, secrets.token_hex(8) + ".bin", _p)
                finally:
                    tmp.unlink(missing_ok=True)
                self.index.add_part(node.id, Part(part_no, msg_id, plain_size, cipher_size))
            self.index.finish_file(node.id, sha.hexdigest())
            self.index.record_upload(time.time(), size)        # günlük sınır için
        except BaseException:
            self.index.abort_file(node.id)
            try:
                await self.flush_orphans()
            except Exception:  # noqa: BLE001 - sonraki açılışta tekrar denenir
                pass
            raise
        if progress:
            progress(size, size)
        return self.index.node(node.id)

    def _header(self, uid: str, path: str, part_no: int, layout: Layout,
                mtime: float, wrapped: bytes) -> bytes:
        info = {"v": 1, "uid": uid, "path": path, "part": part_no, "parts": layout.total_parts,
                "size": layout.size, "bpp": layout.blocks_per_part, "mtime": mtime,
                "fk": crypto.b64e(wrapped)}
        try:
            return crypto.build_header(self.master, info)
        except crypto.CryptoError:
            info["path"] = "/" + path.rsplit("/", 1)[-1][:255]
            return crypto.build_header(self.master, info)

    async def mv(self, src: str, dst: str, overwrite: bool = False) -> Node:
        node = self.index.resolve(src)
        if node.id == 1:
            raise IndexError_("Kök klasör taşınamaz")
        target = self.index.try_resolve(dst)
        if target is not None and target.is_dir and target.id != node.id:
            parent, name = target, node.name          # klasörün içine taşı
        else:
            parent, name = self.index.parent_and_name(dst)
        self.index.move(node.id, parent.id, name, overwrite=overwrite)
        return self.index.node(node.id)

    async def rm(self, path: str, recursive: bool = False) -> None:
        """Çöp kutusuna taşır (Telegram'dan henüz silinmez)."""
        node = self.index.resolve(path)
        self.index.delete(node.id, recursive=recursive)

    async def restore(self, node_id: int) -> Node:
        self.index.restore(node_id)
        return self.index.node(node_id)

    async def empty_trash(self, node_ids: list[int] | None = None) -> int:
        """Çöp kutusunu (ya da seçilen kayıtları) kalıcı siler; silinen mesaj sayısını döner."""
        msgs = self.index.purge(node_ids)
        await self.flush_orphans()
        return len(msgs)

    async def flush_orphans(self) -> None:
        msgs = self.index.orphans()
        if msgs:
            await self.backend.delete(msgs)
            self.index.clear_orphans(msgs)

    # ================================================================ doğrulama

    async def verify(self, deep: bool = False, progress: Callable[[str], None] | None = None
                     ) -> list[VerifyProblem]:
        """Her parçanın Telegram'da durduğunu ve boyutunun tuttuğunu denetler.
        deep=True ise her dosyayı indirip çözerek SHA-256'yı da karşılaştırır."""
        problems: list[VerifyProblem] = []
        rows = self.index.db.execute(
            "SELECT id FROM nodes WHERE is_dir=0 AND state='ready'").fetchall()
        for r in rows:
            node = self.index.node(r["id"])
            path = self.index.path_of(node.id)
            if progress:
                progress(path)
            layout = Layout(node.size, node.blocks_per_part)
            parts = self.index.parts(node.id)
            if len(parts) != layout.total_parts:
                problems.append(VerifyProblem(path, None,
                                              f"parça sayısı {len(parts)}, beklenen {layout.total_parts}"))
                continue
            ok = True
            for p in parts:
                try:
                    sz = await self.backend.size(p.msg_id)
                except BackendError as e:
                    sz, ok = None, False
                    problems.append(VerifyProblem(path, p.idx, f"okunamadı: {e}"))
                    continue
                if sz is None:
                    ok = False
                    problems.append(VerifyProblem(path, p.idx, "Telegram'da mesaj yok"))
                elif sz != p.cipher_size:
                    ok = False
                    problems.append(VerifyProblem(path, p.idx,
                                                  f"boyut {sz}, beklenen {p.cipher_size}"))
            if deep and ok:
                h = hashlib.sha256()
                done = 0
                try:
                    while done < node.size:
                        chunk = await self.read(node, done, READ_WINDOW, use_cache=False)
                        h.update(chunk)
                        done += len(chunk)
                except (crypto.CryptoError, BackendError, DiskError) as e:
                    problems.append(VerifyProblem(path, None, f"çözülemedi: {e}"))
                    continue
                if node.sha256 and h.hexdigest() != node.sha256:
                    problems.append(VerifyProblem(path, None, "SHA-256 tutmuyor"))
        return problems

    # ================================================================ iç

    def _cache_put(self, key: tuple[str, int], data: bytes) -> None:
        self._cache[key] = data
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_max:
            self._cache.popitem(last=False)


# -------------------------------------------------------------------- yardımcılar

def _runs(blocks: list[int], layout: Layout) -> list[list[int]]:
    """Blokları aynı parçada ve ardışık olan, READ_WINDOW'u aşmayan gruplara böler."""
    max_blocks = max(1, READ_WINDOW // BLOCK_SIZE)
    runs: list[list[int]] = []
    for gb in blocks:
        if (runs and gb == runs[-1][-1] + 1
                and layout.part_of(gb)[0] == layout.part_of(runs[-1][0])[0]
                and len(runs[-1]) < max_blocks):
            runs[-1].append(gb)
        else:
            runs.append([gb])
    return runs


def _decrypt_run(fk: bytes, layout: Layout, run: list[int], sizes: list[int],
                 raw: bytes) -> list[bytes]:
    out = []
    pos = 0
    for gb, sz in zip(run, sizes):
        part_no, _ = layout.part_of(gb)
        out.append(crypto.decrypt_block(fk, part_no, gb, layout.is_last(gb), raw[pos:pos + sz]))
        pos += sz
    return out


def _read_exact(src: BinaryIO, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = src.read(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return bytes(buf)


def _write_part_file(tmp: Path, header: bytes, src: BinaryIO, sha, fk: bytes,
                     layout: Layout, part_no: int, gb0: int, gb1: int) -> tuple[int, int]:
    plain = 0
    with open(tmp, "wb") as out:
        out.write(header)
        for gb in range(gb0, gb1):
            n = layout.block_plain_len(gb)
            data = _read_exact(src, n)
            if len(data) != n:
                raise DiskError("Kaynak dosya yükleme sırasında küçüldü ya da değişti")
            sha.update(data)
            out.write(crypto.encrypt_block(fk, part_no, gb, layout.is_last(gb), data))
            plain += n
        cipher = out.tell()
    return plain, cipher


__all__ = ["Disk", "DiskError", "VerifyProblem", "AlreadyExists", "NotFound",
           "NotADirectory", "IsADirectory"]
