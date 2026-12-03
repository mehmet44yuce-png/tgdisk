import os
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx
import pytest

from tgdisk.webdav import create_app

TOKEN = "test-token-123"
DAV = "{DAV:}"
TRASH = "/Çöp Kutusu"
TRASH_HREF = quote(TRASH) + "/"


@pytest.fixture
async def client(disk):
    app = create_app(disk, TOKEN, quota_total=1 << 40)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                 headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        yield c


def propfind_responses(body: bytes) -> dict[str, ET.Element]:
    root = ET.fromstring(body)
    out = {}
    for r in root.findall(f"{DAV}response"):
        out[r.find(f"{DAV}href").text] = r
    return out


def prop(resp: ET.Element, name: str) -> ET.Element | None:
    return resp.find(f"{DAV}propstat/{DAV}prop/{DAV}{name}")


# ------------------------------------------------------------------ erişim


async def test_rejects_missing_or_wrong_token(disk):
    app = create_app(disk, TOKEN, quota_total=1 << 40)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as c:
        assert (await c.request("PROPFIND", "/")).status_code == 401
        r = await c.request("PROPFIND", "/", headers={"Authorization": "Bearer yanlis"})
        assert r.status_code == 401


async def test_options_advertises_dav(client):
    r = await client.options("/")
    assert r.status_code == 200
    assert "1" in r.headers["DAV"]
    assert "PROPFIND" in r.headers["Allow"]


# ------------------------------------------------------------------ klasörler


async def test_mkcol(client):
    assert (await client.request("MKCOL", "/a")).status_code == 201
    assert (await client.request("MKCOL", "/a")).status_code == 405
    assert (await client.request("MKCOL", "/yok/b")).status_code == 409


async def test_propfind_root_has_quota_and_children(client):
    await client.request("MKCOL", "/a")
    await client.put("/f.txt", content=b"merhaba")
    r = await client.request("PROPFIND", "/", headers={"Depth": "1"})
    assert r.status_code == 207
    rs = propfind_responses(r.content)
    assert set(rs) == {"/", "/a/", "/f.txt", TRASH_HREF}
    assert prop(rs["/"], "quota-used-bytes").text == "7"
    assert int(prop(rs["/"], "quota-available-bytes").text) == (1 << 40) - 7
    assert prop(rs["/a/"], "resourcetype").find(f"{DAV}collection") is not None
    assert prop(rs["/f.txt"], "getcontentlength").text == "7"
    assert prop(rs["/f.txt"], "getlastmodified").text.endswith("GMT")


async def test_propfind_depth0_and_missing(client):
    await client.request("MKCOL", "/a")
    r = await client.request("PROPFIND", "/a", headers={"Depth": "0"})
    assert set(propfind_responses(r.content)) == {"/a/"}
    assert (await client.request("PROPFIND", "/yok")).status_code == 404


async def test_turkish_and_space_names_roundtrip(client):
    name = "/Belgeler ğüşİ/rapor 2026.txt"
    await client.request("MKCOL", quote("/Belgeler ğüşİ"))
    assert (await client.put(quote(name), content=b"x")).status_code == 201
    r = await client.request("PROPFIND", quote("/Belgeler ğüşİ"), headers={"Depth": "1"})
    assert quote(name) in propfind_responses(r.content)
    assert (await client.get(quote(name))).content == b"x"


# ------------------------------------------------------------------ dosyalar


async def test_put_get_head_multi_part(client):
    data = os.urandom(9 * 1024 * 1024 + 123)  # 4 MiB parçalarla 3 parça
    assert (await client.put("/big.bin", content=data)).status_code == 201
    r = await client.get("/big.bin")
    assert r.status_code == 200
    assert r.content == data
    h = await client.head("/big.bin")
    assert h.headers["Content-Length"] == str(len(data))
    assert h.headers["Accept-Ranges"] == "bytes"


async def test_put_empty_file(client):
    assert (await client.put("/bos.txt", content=b"")).status_code == 201
    r = await client.get("/bos.txt")
    assert r.status_code == 200 and r.content == b""


async def test_put_overwrite_keeps_old_version_in_trash(client, disk):
    await client.put("/f.txt", content=b"eski")
    assert (await client.put("/f.txt", content=b"yeni")).status_code == 204
    assert (await client.get("/f.txt")).content == b"yeni"
    assert [n.name for n in disk.index.trash()] == ["f.txt"]


async def test_put_into_missing_folder_or_onto_folder(client):
    assert (await client.put("/yok/f.txt", content=b"x")).status_code == 409
    await client.request("MKCOL", "/a")
    assert (await client.put("/a", content=b"x")).status_code == 405


async def test_range_requests(client):
    data = os.urandom(5 * 1024 * 1024)
    await client.put("/r.bin", content=data)
    r = await client.get("/r.bin", headers={"Range": "bytes=1048570-1048589"})
    assert r.status_code == 206
    assert r.content == data[1048570:1048590]
    assert r.headers["Content-Range"] == f"bytes 1048570-1048589/{len(data)}"
    r = await client.get("/r.bin", headers={"Range": "bytes=-10"})
    assert r.content == data[-10:]
    r = await client.get("/r.bin", headers={"Range": f"bytes={len(data) - 5}-"})
    assert r.content == data[-5:]
    r = await client.get("/r.bin", headers={"Range": f"bytes={len(data)}-"})
    assert r.status_code == 416


async def test_get_missing_and_get_folder(client):
    assert (await client.get("/yok.txt")).status_code == 404
    await client.request("MKCOL", "/a")
    assert (await client.get("/a")).status_code == 405


# ------------------------------------------------------------------ taşıma / silme


async def test_move_rename_and_overwrite(client):
    await client.request("MKCOL", "/a")
    await client.put("/a/f.txt", content=b"1")
    await client.put("/a/g.txt", content=b"2")
    r = await client.request("MOVE", "/a/f.txt", headers={
        "Destination": "http://127.0.0.1/a/h.txt"})
    assert r.status_code == 201
    assert (await client.get("/a/h.txt")).content == b"1"
    assert (await client.get("/a/f.txt")).status_code == 404

    r = await client.request("MOVE", "/a/h.txt", headers={
        "Destination": "http://127.0.0.1/a/g.txt", "Overwrite": "F"})
    assert r.status_code == 412
    r = await client.request("MOVE", "/a/h.txt", headers={
        "Destination": "http://127.0.0.1/a/g.txt", "Overwrite": "T"})
    assert r.status_code == 204
    assert (await client.get("/a/g.txt")).content == b"1"


async def test_move_folder_to_exact_destination(client):
    await client.request("MKCOL", "/a")
    await client.request("MKCOL", "/b")
    await client.put("/a/f.txt", content=b"1")
    r = await client.request("MOVE", "/a", headers={
        "Destination": quote("http://127.0.0.1/b/yeni ad", safe=":/")})
    assert r.status_code == 201
    assert (await client.get(quote("/b/yeni ad/f.txt"))).content == b"1"


async def trash_listing(client) -> dict[str, ET.Element]:
    r = await client.request("PROPFIND", quote(TRASH), headers={"Depth": "1"})
    assert r.status_code == 207
    rs = propfind_responses(r.content)
    rs.pop(TRASH_HREF)
    return rs


async def test_trash_folder_lists_deleted_items_with_unique_names(client, disk):
    await client.put("/rapor.txt", content=b"v1")
    await client.put("/rapor.txt", content=b"v2")      # v1 çöpe (eski sürüm)
    await client.delete("/rapor.txt")                  # v2 çöpe
    rs = await trash_listing(client)
    ids = sorted(n.id for n in disk.index.trash())
    assert set(rs) == {quote(f"{TRASH}/rapor [{i}].txt") for i in ids}
    bodies = {(await client.get(href)).content for href in rs}
    assert bodies == {b"v1", b"v2"}


async def test_restore_by_moving_out_of_trash(client, disk):
    await client.request("MKCOL", "/a")
    await client.put("/a/f.txt", content=b"veri")
    await client.delete("/a/f.txt")
    nid = disk.index.trash()[0].id
    r = await client.request("MOVE", quote(f"{TRASH}/f [{nid}].txt"), headers={
        "Destination": "http://127.0.0.1/a/f.txt"})
    assert r.status_code == 201
    assert (await client.get("/a/f.txt")).content == b"veri"
    assert await trash_listing(client) == {}


async def test_restore_deleted_folder_with_contents(client, disk):
    await client.request("MKCOL", "/klasor")
    await client.put("/klasor/f.txt", content=b"1")
    await client.delete("/klasor")
    nid = disk.index.trash()[0].id
    r = await client.request("PROPFIND", quote(f"{TRASH}/klasor [{nid}]"),
                             headers={"Depth": "1"})
    assert quote(f"{TRASH}/klasor [{nid}]/f.txt") in propfind_responses(r.content)
    assert (await client.get(quote(f"{TRASH}/klasor [{nid}]/f.txt"))).content == b"1"
    r = await client.request("MOVE", quote(f"{TRASH}/klasor [{nid}]"), headers={
        "Destination": "http://127.0.0.1/geri"})
    assert r.status_code == 201
    assert (await client.get("/geri/f.txt")).content == b"1"


async def test_delete_inside_trash_is_permanent(client, disk):
    await client.put("/f.txt", content=b"x")
    await client.delete("/f.txt")
    nid = disk.index.trash()[0].id
    assert disk.index.parts(nid)
    r = await client.delete(quote(f"{TRASH}/f [{nid}].txt"))
    assert r.status_code == 204
    assert disk.index.trash() == []
    assert disk.index.orphans() == []          # Telegram'dan (burada yerel depodan) silindi
    assert (await client.get(quote(f"{TRASH}/f [{nid}].txt"))).status_code == 404


async def test_move_into_trash_deletes(client, disk):
    await client.put("/f.txt", content=b"x")
    r = await client.request("MOVE", "/f.txt", headers={
        "Destination": "http://127.0.0.1" + quote(f"{TRASH}/f.txt")})
    assert r.status_code in (201, 204)
    assert (await client.get("/f.txt")).status_code == 404
    assert [n.name for n in disk.index.trash()] == ["f.txt"]


async def test_trash_is_protected(client):
    assert (await client.put(quote(f"{TRASH}/yeni.txt"), content=b"x")).status_code == 403
    assert (await client.request("MKCOL", quote(f"{TRASH}/k"))).status_code == 403
    assert (await client.request("MKCOL", quote(TRASH))).status_code == 405
    assert (await client.delete(quote(TRASH))).status_code == 403
    await client.put("/f.txt", content=b"x")
    r = await client.request("MOVE", "/f.txt", headers={
        "Destination": "http://127.0.0.1" + quote(TRASH)})
    assert r.status_code == 403
    assert (await client.get(quote(f"{TRASH}/yok [999].txt"))).status_code == 404


async def test_delete_goes_to_trash(client, disk):
    await client.request("MKCOL", "/a")
    await client.put("/a/f.txt", content=b"1")
    assert (await client.delete("/a")).status_code == 204
    assert (await client.get("/a/f.txt")).status_code == 404
    assert [n.name for n in disk.index.trash()] == ["a"]
    assert (await client.delete("/a")).status_code == 404
    assert (await client.delete("/")).status_code == 403


# ------------------------------------------------------------------ günlük sınır

async def test_upload_is_recorded_for_daily_limit(client, disk):
    import time
    before = disk.index.usage_since(time.time() - 60)
    assert (await client.put("/k.bin", content=b"x" * 1000)).status_code == 201
    used = disk.index.usage_since(time.time() - 60)
    assert used == (before[0] + 1000, before[1] + 1)


async def test_put_deferred_when_daily_limit_full_then_uploads(tmp_path, disk):
    """Review Focus 3: sınır dolu → PUT 503 + Retry-After (rclone yeniden dener, dosya
    kaybolmaz); pencere açılınca aynı dosya yüklenir ve okunur."""
    import time

    from tgdisk.config import Config
    from tgdisk.limit import GIB, Limiter

    class Clock:
        now = time.time()

        def __call__(self):
            return self.now

    clock = Clock()
    lim = Limiter(disk.index, Config(gunluk_sinir_gb=1, gunluk_sinir_dosya=2000), tmp_path,
                  clock=clock, cache_dir=tmp_path)
    disk.index.record_upload(clock.now - 3600, 1 * GIB)          # bugünün hakkı doldu
    app = create_app(disk, TOKEN, quota_total=1 << 40, limiter=lim)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://127.0.0.1",
                                 headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        r = await c.put("/bekle.bin", content=b"veri" * 100)
        assert r.status_code == 503
        assert int(r.headers["retry-after"]) > 0
        assert (await c.get("/bekle.bin")).status_code == 404
        clock.now += 24 * 3600                                  # pencere boşaldı
        assert (await c.put("/bekle.bin", content=b"veri" * 100)).status_code == 201
        assert (await c.get("/bekle.bin")).content == b"veri" * 100


async def test_put_not_deferred_in_risk_mode(tmp_path, disk):
    import json
    import time

    from tgdisk.config import Config
    from tgdisk.limit import GIB, Limiter
    lim = Limiter(disk.index, Config(gunluk_sinir_gb=1), tmp_path, cache_dir=tmp_path)
    disk.index.record_upload(time.time() - 10, 1 * GIB)
    (tmp_path / "toplu.json").write_text(json.dumps({"secim": "risk", "zaman": time.time()}),
                                         encoding="utf-8")
    app = create_app(disk, TOKEN, quota_total=1 << 40, limiter=lim)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://127.0.0.1",
                                 headers={"Authorization": f"Bearer {TOKEN}"}) as c:
        assert (await c.put("/hemen.bin", content=b"r" * 10)).status_code == 201
