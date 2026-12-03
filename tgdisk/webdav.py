"""Yalnızca yerel bilgisayara açık, en küçük WebDAV sunucusu.

rclone bu sunucuyu `:webdav:` olarak bağlar ve Windows'ta T: sürücüsü gösterir.
Desteklenen: OPTIONS, PROPFIND (Depth 0/1), GET/HEAD (+ tek aralıklı Range),
PUT (geçici dosyaya biriktirip put_stream), DELETE (çöp kutusuna), MKCOL, MOVE.
COPY yok (501): rclone sürücüsü kopyalamayı okuma + yazma ile yapar.

Erişim: her istekte `Authorization: Bearer <token>`. Sunucu yalnızca 127.0.0.1'e bağlanır.
"""

from __future__ import annotations

import asyncio
import hmac
import mimetypes
import os
import re
import secrets
from datetime import datetime, timezone
from email.utils import formatdate
from urllib.parse import quote, unquote, urlsplit
from xml.sax.saxutils import escape

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.routing import Route

from .backends.base import BackendError
from .core import Disk, DiskError
from .index import (AlreadyExists, DirectoryNotEmpty, IndexError_, IsADirectory, Node,
                    NotADirectory, NotFound, norm_path, split_path)

METHODS = ["OPTIONS", "PROPFIND", "GET", "HEAD", "PUT", "DELETE", "MKCOL", "MOVE", "COPY"]
READ_WINDOW = 4 * 1024 * 1024
SPOOL_CHUNK = 1024 * 1024
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_TRASH_ID = re.compile(r" \[(\d+)\]")

# Kökte görünen sanal klasör: silinenler burada listelenir. Dışarı taşımak = geri al,
# içinde silmek = kalıcı sil (Telegram'dan da), içine taşımak = çöpe at.
TRASH_NAME = "Çöp Kutusu"
TRASH_PATH = "/" + TRASH_NAME


def trash_name(node: Node) -> str:
    """Çöpte aynı adlı birden çok kayıt olabilir (eski sürümler): ada kayıt no eklenir."""
    base, ext = (node.name, "") if node.is_dir else os.path.splitext(node.name)
    return f"{base} [{node.id}]{ext}"


def create_app(disk: Disk, token: str, quota_total: int, limiter=None) -> Starlette:
    """limiter: tgdisk.limit.Limiter; verilirse günlük sınırı aşan PUT ertelenir."""
    dav = _Dav(disk, token, quota_total, limiter)
    return Starlette(routes=[Route("/{path:path}", dav.handle, methods=METHODS)])


class _Dav:
    def __init__(self, disk: Disk, token: str, quota_total: int, limiter=None):
        self.disk = disk
        self.index = disk.index
        self._auth = f"Bearer {token}".encode()
        self.quota_total = quota_total
        self.limiter = limiter

    async def handle(self, request: Request) -> Response:
        got = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(got, self._auth):
            return Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})
        path = norm_path(request.scope["path"])
        comps = split_path(path)
        try:
            if comps and comps[0] == TRASH_NAME:
                handler = getattr(self, "trash_" + request.method.lower(), None)
                if handler is None:
                    return Response(status_code=403)
                return await handler(request, path, comps[1:])
            handler = getattr(self, "do_" + request.method.lower())
            return await handler(request, path)
        except NotFound:
            return Response(status_code=404)
        except (NotADirectory, DirectoryNotEmpty, AlreadyExists, IsADirectory, IndexError_) as e:
            return _text(409, str(e))
        except BackendError as e:
            return _text(502, str(e))
        except DiskError as e:
            return _text(500, str(e))

    # ------------------------------------------------------------ okuma

    async def do_options(self, request: Request, path: str) -> Response:
        return Response(headers={"DAV": "1", "Allow": ", ".join(METHODS),
                                 "MS-Author-Via": "DAV"})

    async def do_propfind(self, request: Request, path: str) -> Response:
        node = self.index.resolve(path)
        nodes = [(path, node)]
        if node.is_dir and request.headers.get("depth", "1") != "0":
            base = path.rstrip("/")
            nodes += [(f"{base}/{c.name}", c) for c in self.index.list_dir(node.id)]
        extra = []
        if path == "/" and request.headers.get("depth", "1") != "0":
            extra.append(self._trash_root_xml())
        return self._multistatus(nodes, extra)

    def _multistatus(self, nodes: list[tuple[str, Node]], extra: list[str] = ()) -> Response:
        used = self.index.usage()["bytes"]
        parts = ['<?xml version="1.0" encoding="utf-8"?>\n<D:multistatus xmlns:D="DAV:">']
        for p, n in nodes:
            parts.append(self._response_xml(p, n, used))
        parts.extend(extra)
        parts.append("</D:multistatus>")
        return Response("".join(parts).encode("utf-8"), status_code=207,
                        media_type='application/xml; charset="utf-8"')

    def _trash_root_xml(self) -> str:
        items = self.index.trash()
        mtime = max((n.deleted_at for n in items), default=None) or self.index.node(1).mtime
        return (f"<D:response><D:href>{escape(quote(TRASH_PATH))}/</D:href><D:propstat><D:prop>"
                f"<D:displayname>{escape(TRASH_NAME)}</D:displayname>"
                f"<D:getlastmodified>{formatdate(mtime, usegmt=True)}</D:getlastmodified>"
                "<D:resourcetype><D:collection/></D:resourcetype>"
                "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")

    def _response_xml(self, path: str, node: Node, used: int) -> str:
        href = quote(path) + ("/" if node.is_dir and path != "/" else "")
        props = [
            f"<D:displayname>{escape(node.name)}</D:displayname>",
            f"<D:getlastmodified>{formatdate(node.mtime, usegmt=True)}</D:getlastmodified>",
            "<D:creationdate>"
            + datetime.fromtimestamp(node.ctime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            + "</D:creationdate>",
        ]
        if node.is_dir:
            props.append("<D:resourcetype><D:collection/></D:resourcetype>")
        else:
            props += [
                "<D:resourcetype/>",
                f"<D:getcontentlength>{node.size}</D:getcontentlength>",
                f"<D:getcontenttype>{_mime(node.name)}</D:getcontenttype>",
                f"<D:getetag>{_etag(node)}</D:getetag>",
            ]
        if path == "/":
            props += [
                f"<D:quota-used-bytes>{used}</D:quota-used-bytes>",
                f"<D:quota-available-bytes>{max(self.quota_total - used, 0)}"
                "</D:quota-available-bytes>",
            ]
        return (f"<D:response><D:href>{escape(href)}</D:href><D:propstat><D:prop>"
                + "".join(props)
                + "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")

    async def do_head(self, request: Request, path: str) -> Response:
        return await self.do_get(request, path, body=False)

    async def do_get(self, request: Request, path: str, body: bool = True) -> Response:
        return await self._serve(request, self.index.resolve(path), body)

    async def _serve(self, request: Request, node: Node, body: bool) -> Response:
        if node.is_dir:
            return Response(status_code=405)
        headers = {
            "Accept-Ranges": "bytes",
            "ETag": _etag(node),
            "Last-Modified": formatdate(node.mtime, usegmt=True),
            "Content-Type": _mime(node.name),
        }
        start, end, status = 0, node.size - 1, 200
        rng = _parse_range(request.headers.get("range"), node.size)
        if rng == "unsatisfiable":
            return Response(status_code=416, headers={"Content-Range": f"bytes */{node.size}"})
        if rng is not None:
            start, end = rng
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{node.size}"
        length = max(end - start + 1, 0)
        headers["Content-Length"] = str(length)
        if not body:
            return Response(status_code=status, headers=headers)
        return StreamingResponse(self._stream(node, start, length), status_code=status,
                                 headers=headers)

    async def _stream(self, node: Node, start: int, length: int):
        pos, end = start, start + length
        small = length <= READ_WINDOW
        while pos < end:
            chunk = await self.disk.read(node, pos, min(READ_WINDOW, end - pos), use_cache=small)
            if not chunk:
                raise DiskError(f"Beklenmeyen dosya sonu: {node.name}")
            yield chunk
            pos += len(chunk)

    # ------------------------------------------------------------ yazma

    async def do_put(self, request: Request, path: str) -> Response:
        parent, name = self._parent_for_write(path)
        existing = self.index.child(parent.id, name)
        if existing is not None and existing.is_dir:
            return Response(status_code=405)
        if self.limiter is not None:
            # Güvenli hız: günlük sınır doluysa geçici hata; rclone dosyayı ön bellekte tutup
            # vazgeçmeden yeniden dener (gerçek rclone ile denendi: scripts/rclone_deneme.py)
            try:
                size_hint = int(request.headers.get("content-length") or 0)
            except ValueError:
                size_hint = 0
            wait = self.limiter.allow(size_hint)
            if wait > 0:
                return Response(status_code=503,
                                headers={"Retry-After": str(int(min(wait, 3600)) or 1)})
        spool = self.disk.tmp_dir / f"{secrets.token_hex(8)}.spool"
        try:
            size = 0
            with open(spool, "w+b") as f:
                async for chunk in request.stream():
                    if chunk:
                        await asyncio.to_thread(f.write, chunk)
                        size += len(chunk)
                f.flush()
                f.seek(0)
                await self.disk.put_stream(f, size, path)
        finally:
            spool.unlink(missing_ok=True)
        return Response(status_code=204 if existing is not None else 201)

    async def do_mkcol(self, request: Request, path: str) -> Response:
        if path == "/":
            return Response(status_code=405)
        parent, name = self._parent_for_write(path)
        if self.index.child(parent.id, name) is not None:
            return Response(status_code=405)
        self.index.mkdir(parent.id, name)
        return Response(status_code=201)

    async def do_delete(self, request: Request, path: str) -> Response:
        if path == "/":
            return Response(status_code=403)
        await self.disk.rm(path, recursive=True)
        return Response(status_code=204)

    async def do_move(self, request: Request, path: str) -> Response:
        if path == "/":
            return Response(status_code=403)
        dest = request.headers.get("destination")
        if not dest:
            return _text(400, "Destination başlığı yok")
        dest_path = norm_path(unquote(urlsplit(dest).path))
        overwrite = request.headers.get("overwrite", "T").upper() != "F"
        node = self.index.resolve(path)
        if dest_path == "/" or dest_path == TRASH_PATH:
            return Response(status_code=403)
        if split_path(dest_path)[0] == TRASH_NAME:       # çöp kutusuna sürükle = sil
            await self.disk.rm(path, recursive=True)
            return Response(status_code=201)
        parent, name = self._parent_for_write(dest_path)
        existing = self.index.child(parent.id, name)
        if existing is not None and existing.id != node.id:
            if not overwrite:
                return Response(status_code=412)
            self.index.delete(existing.id, recursive=True)
        self.index.move(node.id, parent.id, name)
        return Response(status_code=204 if existing is not None else 201)

    async def do_copy(self, request: Request, path: str) -> Response:
        return Response(status_code=501)

    # ------------------------------------------------------------ çöp kutusu (sanal klasör)

    def _trash_node(self, comps: list[str]) -> Node:
        ids = _TRASH_ID.findall(comps[0])
        if not ids:
            raise NotFound(comps[0])
        node = self.index.node(int(ids[-1]))
        if node.deleted_at is None or trash_name(node) != comps[0]:
            raise NotFound(comps[0])
        for comp in comps[1:]:
            nxt = next((c for c in self.index.trash_children(node.id) if c.name == comp), None)
            if nxt is None:
                raise NotFound(comp)
            node = nxt
        return node

    async def trash_options(self, request: Request, path: str, comps: list[str]) -> Response:
        return await self.do_options(request, path)

    async def trash_propfind(self, request: Request, path: str, comps: list[str]) -> Response:
        depth1 = request.headers.get("depth", "1") != "0"
        if not comps:
            nodes = []
            if depth1:
                nodes = [(f"{TRASH_PATH}/{trash_name(n)}", n) for n in self.index.trash()]
            return self._multistatus(nodes, [self._trash_root_xml()])
        node = self._trash_node(comps)
        nodes = [(path, node)]
        if node.is_dir and depth1:
            nodes += [(f"{path}/{c.name}", c) for c in self.index.trash_children(node.id)]
        return self._multistatus(nodes)

    async def trash_get(self, request: Request, path: str, comps: list[str],
                        body: bool = True) -> Response:
        if not comps:
            return Response(status_code=405)
        return await self._serve(request, self._trash_node(comps), body)

    async def trash_head(self, request: Request, path: str, comps: list[str]) -> Response:
        return await self.trash_get(request, path, comps, body=False)

    async def trash_delete(self, request: Request, path: str, comps: list[str]) -> Response:
        if not comps:
            return Response(status_code=403)     # klasörün kendisi kalır
        node = self._trash_node(comps)
        await self.disk.empty_trash([node.id])   # kalıcı: Telegram'dan da silinir
        return Response(status_code=204)

    async def trash_move(self, request: Request, path: str, comps: list[str]) -> Response:
        """Çöpten dışarı taşımak = geri almak (hedef ad ve klasörle)."""
        if not comps:
            return Response(status_code=403)
        dest = request.headers.get("destination")
        if not dest:
            return _text(400, "Destination başlığı yok")
        dest_path = norm_path(unquote(urlsplit(dest).path))
        dcomps = split_path(dest_path)
        if not dcomps or dcomps[0] == TRASH_NAME:
            return Response(status_code=403)
        node = self._trash_node(comps)
        overwrite = request.headers.get("overwrite", "T").upper() != "F"
        parent, name = self._parent_for_write(dest_path)
        existing = self.index.child(parent.id, name)
        if existing is not None and not overwrite:
            return Response(status_code=412)
        self.index.restore_to(node.id, parent.id, name, overwrite=overwrite)
        return Response(status_code=204 if existing is not None else 201)

    async def trash_mkcol(self, request: Request, path: str, comps: list[str]) -> Response:
        return Response(status_code=405 if not comps else 403)

    async def trash_put(self, request: Request, path: str, comps: list[str]) -> Response:
        return Response(status_code=403)

    async def trash_copy(self, request: Request, path: str, comps: list[str]) -> Response:
        return Response(status_code=501)

    def _parent_for_write(self, path: str) -> tuple[Node, str]:
        """Yazma hedefinin üst klasörü. Üst klasör yoksa WebDAV 409 ister (404 değil)."""
        try:
            return self.index.parent_and_name(path)
        except NotFound as e:
            raise IndexError_(str(e)) from e


def _text(status: int, msg: str) -> Response:
    return Response(msg, status_code=status, media_type="text/plain; charset=utf-8")


def _etag(node: Node) -> str:
    return f'"{node.uid}-{node.size}"'


def _mime(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def _parse_range(value: str | None, size: int):
    """Tek aralıklı 'bytes=' başlığı -> (baş, son) | 'unsatisfiable' | None (yok say)."""
    if not value:
        return None
    m = _RANGE.match(value.strip())
    if not m or (not m.group(1) and not m.group(2)):
        return None
    a, b = m.group(1), m.group(2)
    if not a:                       # bytes=-N: son N bayt
        n = int(b)
        if n == 0 or size == 0:
            return "unsatisfiable"
        return max(size - n, 0), size - 1
    start = int(a)
    if start >= size:
        return "unsatisfiable"
    end = min(int(b), size - 1) if b else size - 1
    if end < start:
        return None
    return start, end
