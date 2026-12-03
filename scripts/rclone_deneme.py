"""rclone davranış denemesi (tepsi/günlük sınır tasarımının kapısı).

Yerel arka uçlu geçici bir kasayı deneme sürücüsü olarak bağlar ve iki şeyi ölçer:

  (a) WebDAV PUT 503 + Retry-After dönerse rclone vazgeçmeden yeniden deniyor ve dosya
      sonunda yükleniyor mu?
  (b) Ön bellekte yüklenmeyi bekleyen bir dosya varken sürücü kapatılırsa (ikinci durdurma
      isteğiyle bekleme atlanır), yeniden açılışta o dosya yükleniyor mu?

Kullanım (Windows, WinFsp + rclone gerekli; deneme sürücü harfi boş olmalı):
    python scripts/rclone_deneme.py <boş veri klasörü> [sürücü harfi, varsayılan Q:]
Çıktının son iki satırı: "Gate-a: tuttu|tutmadı" ve "Gate-b: tuttu|tutmadı".
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tgdisk import crypto, mount  # noqa: E402
from tgdisk.app import App, write_vault  # noqa: E402
from tgdisk.config import Config, Paths, save_config  # noqa: E402

BLOCK = {"mode": "first", "left": 2, "path": None, "served": 0}


def wrap(app):
    async def wrapped(scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "PUT":
            path = scope["path"]
            block = False
            if BLOCK["mode"] == "first" and BLOCK["left"] > 0:
                BLOCK["left"] -= 1
                block = True
            elif BLOCK["mode"] == "path" and path == BLOCK["path"]:
                block = True
            if block:
                BLOCK["served"] += 1
                while True:                      # gövdeyi tüket (bağlantı temiz kapansın)
                    msg = await receive()
                    if not msg.get("more_body"):
                        break
                await send({"type": "http.response.start", "status": 503,
                            "headers": [(b"retry-after", b"5"), (b"content-length", b"0")]})
                await send({"type": "http.response.body", "body": b""})
                return
        await app(scope, receive, send)
    return wrapped


_orig_args = mount.rclone_args
# Gerçek T: aynı ağ adını (\\TgDisk\TgDisk) kullanıyor; deneme sürücüsü başka ad alsın
mount.rclone_args = lambda *a, **k: [r"\\TgDisk\Deneme" if x == r"\\TgDisk\TgDisk" else x
                                     for x in _orig_args(*a, **k)]
_orig_create_app = mount.create_app
mount.create_app = lambda *a, **k: wrap(_orig_create_app(*a, **k))


def say(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


async def uploaded(app: App, name: str, data: bytes) -> bool:
    try:
        app.disk.stat("/" + name)
    except Exception:  # noqa: BLE001
        return False
    out = app.paths.home / f"geri-{name}"
    await app.disk.get("/" + name, out)
    ok = hashlib.sha256(out.read_bytes()).digest() == hashlib.sha256(data).digest()
    out.unlink(missing_ok=True)
    return ok


async def wait_drive(drive: str, up: bool, secs: float = 60) -> None:
    end = time.time() + secs
    while time.time() < end:
        if await asyncio.to_thread(os.path.exists, drive + "\\") == up:
            return
        await asyncio.sleep(0.5)
    raise SystemExit(f"{drive} {'açılmadı' if up else 'kapanmadı'}")


async def session(paths: Paths, master: bytes, body):
    app = await App.open(paths, master=master)
    task = asyncio.create_task(mount.run_mount(app, say=say, interactive=False))
    try:
        await wait_drive(app.cfg.mount_drive, True)
        return await body(app, task)
    finally:
        if not task.done():
            mount.stop_file(paths.home).write_text("")
            await asyncio.sleep(3)
            mount.stop_file(paths.home).write_text("")   # bekleyeni atla
            await asyncio.wait_for(task, 120)
        await app.close()


async def recovery_check(home: Path) -> None:
    """Var olan deneme kasası: eski ön bellek klasöründe yüklenmemiş kalan b.bin
    açılışta kurtarılıyor mu?"""
    from tgdisk.app import read_vault
    paths = Paths(home)
    master = crypto.unlock_vault(read_vault(paths), "deneme-parola")
    stranded = [p for p in (home / "cache" / "vfs").glob("*/b.bin")]
    data = stranded[0].read_bytes() if stranded else None
    BLOCK.update(mode="none")

    async def body(app, task):
        return data is not None and await uploaded(app, "b.bin", data)

    ok = await session(paths, master, body)
    print(f"Kurtarma: {'tuttu' if ok else 'tutmadı'} (sahipsiz girdi: {len(stranded)})")


async def main() -> None:
    home = Path(sys.argv[1])
    drive = sys.argv[2] if len(sys.argv) > 2 else "Q:"
    if len(sys.argv) > 3 and sys.argv[3] == "kurtar":
        await recovery_check(home)
        return
    home.mkdir(parents=True, exist_ok=False)
    paths = Paths(home)
    vault, master, _rk = crypto.create_vault("deneme-parola")
    write_vault(paths, vault)
    save_config(paths, Config(backend="local", local_store=str(home / "store"),
                              blocks_per_part=4, mount_drive=drive,
                              mount_cache_dir=str(home / "cache")))
    files = {f"a{i}.bin": os.urandom(200_000 + i) for i in range(3)}

    async def gate_a(app, task):
        # sürücüye yazma ayrı iş parçacığında: WebDAV sunucusu bu olay döngüsünde çalışıyor
        for name, data in files.items():
            await asyncio.to_thread(Path(drive + "\\" + name).write_bytes, data)
        end = time.time() + 240
        while time.time() < end:
            if all([await uploaded(app, n, d) for n, d in files.items()]):
                return True
            await asyncio.sleep(3)
        return False

    a = await session(paths, master, gate_a)
    say(f"(a) 503 sayısı: {BLOCK['served']}, sonuç: {a}")

    b_data = os.urandom(300_000)
    BLOCK.update(mode="path", path="/b.bin", served=0)

    async def gate_b_write(app, task):
        await asyncio.to_thread(Path(drive + "\\b.bin").write_bytes, b_data)
        end = time.time() + 60
        while time.time() < end and BLOCK["served"] == 0:
            await asyncio.sleep(1)
        say(f"(b) ilk oturumda reddedilen PUT: {BLOCK['served']}")
        return await uploaded(app, "b.bin", b_data)

    first = await session(paths, master, gate_b_write)
    await wait_drive(drive, False)
    BLOCK.update(mode="none")

    async def gate_b_reopen(app, task):
        end = time.time() + 180
        while time.time() < end:
            if await uploaded(app, "b.bin", b_data):
                return True
            await asyncio.sleep(3)
        return False

    b = (not first) and await session(paths, master, gate_b_reopen)
    print(f"Gate-a: {'tuttu' if a and BLOCK is not None else 'tutmadı'}")
    print(f"Gate-b: {'tuttu' if b else 'tutmadı'}")


if __name__ == "__main__":
    asyncio.run(main())
