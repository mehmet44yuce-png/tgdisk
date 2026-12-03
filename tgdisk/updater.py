"""Yeni sürümü GitHub'dan bulur, indirir, özetini doğrular ve kurulum programını başlatır.

Kaynak yalnız bu deponun son (taslak ya da ön sürüm olmayan) sürümüdür. Her sürümde üç varlık
beklenir: TgDisk-Kurulum-<v>.exe, TgDisk-Kurulum-<v>.exe.sha256 ve guncellemeler.json.
Testler ve uçtan uca deneme için adres TGDISK_GUNCELLEME_URL ile değiştirilebilir.
"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from .surumler import parse_version

API_URL = "https://api.github.com/repos/mehmet44yuce-png/tgdisk/releases/latest"
log = logging.getLogger("tgdisk.updater")


class UpdateError(Exception):
    """Kullanıcıya gösterilecek güncelleme hatası."""


@dataclass(frozen=True)
class Release:
    version: str
    exe_url: str
    sha_url: str
    notes_url: str | None


def api_url() -> str:
    return os.environ.get("TGDISK_GUNCELLEME_URL") or API_URL


def is_packaged() -> bool:
    return bool(getattr(sys, "frozen", False))


def _client(client: httpx.Client | None) -> httpx.Client:
    return client or httpx.Client(follow_redirects=True, timeout=30,
                                  headers={"User-Agent": "TgDisk-guncelleme"})


def asset_names(version: str) -> tuple[str, str]:
    """Bu sistemin kurulum dosyası ve özet dosyası adları (sürüm varlıklarında)."""
    if sys.platform.startswith("linux"):
        name = f"tgdisk_{version}_amd64.deb"
    else:
        name = f"TgDisk-Kurulum-{version}.exe"
    return name, name + ".sha256"


def check(current: str, client: httpx.Client | None = None) -> Release | None:
    """current'tan yeni bir sürüm varsa Release; yoksa, ağ yoksa ya da sürüm eksikse None."""
    c = _client(client)
    try:
        r = c.get(api_url(), headers={"Accept": "application/vnd.github+json"})
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        log.info("güncelleme denetlenemedi: %r", e)
        return None
    finally:
        if client is None:
            c.close()
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    try:
        new = parse_version(str(data.get("tag_name", "")))
        if new <= parse_version(current):
            return None
    except ValueError:
        return None
    v = ".".join(map(str, new))
    urls = {a.get("name"): a.get("browser_download_url") for a in data.get("assets") or []}
    exe_name, sha_name = asset_names(v)
    exe, sha = urls.get(exe_name), urls.get(sha_name)
    if not exe or not sha:
        return None
    return Release(v, exe, sha, urls.get("guncellemeler.json"))


def download(rel: Release, dest_dir: Path, client: httpx.Client | None = None,
             progress: Callable[[int, int], None] | None = None) -> Path:
    """Kurulum dosyasını indirir ve özetini doğrular. Tutmazsa dosyayı siler, UpdateError."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / asset_names(rel.version)[0]
    part = final.with_name(final.name + ".part")
    c = _client(client)
    try:
        want = c.get(rel.sha_url)
        want.raise_for_status()
        expected = want.text.split()[0].strip().lower()
        h = hashlib.sha256()
        with c.stream("GET", rel.exe_url) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            done = 0
            with open(part, "wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except (httpx.HTTPError, OSError, IndexError) as e:
        part.unlink(missing_ok=True)
        raise UpdateError("Yeni sürüm indirilemedi. İnternet bağlantısını kontrol edip "
                          "yeniden deneyin.") from e
    finally:
        if client is None:
            c.close()
    if h.hexdigest() != expected:
        part.unlink(missing_ok=True)
        raise UpdateError("İndirilen dosya bozuk, yeniden deneyin.")
    os.replace(part, final)
    return final


def fetch_notes(rel: Release, current: str, client: httpx.Client | None = None) -> list[dict]:
    """Yeni sürümün (current'tan sonraki) kayıtları; alınamazsa boş liste."""
    if not rel.notes_url:
        return []
    c = _client(client)
    try:
        r = c.get(rel.notes_url)
        r.raise_for_status()
        data = r.json()
        cur = parse_version(current)
        return [x for x in data if parse_version(x.get("surum", "")) > cur]
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return []
    finally:
        if client is None:
            c.close()


def installer_command(path: Path) -> list[str]:
    if sys.platform.startswith("linux"):
        # sistem parolası pkexec penceresinde sorulur; fuse3 vb. bağımlılıkları apt kurar
        return ["pkexec", "apt-get", "install", "-y", str(path)]
    # ilerleme penceresi görünür, soru sorulmaz; sürücüyü kurulum programı kapatıp yeniden açar
    return [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]


# Linux: sürücüyü kapat (yüklemeler bitince; `stop` bekler) → paketi kur → eski simge süreci
# tepsi kilidini bırakınca sürücüyü yeniden aç. Parola iptal edilse ya da apt kilitli olsa da
# sürücü (eski sürümle) geri açılır. $1 = tgdisk komutu, $2 = .deb, $3 = tepsi kilidi.
_LINUX_UPDATE = ('"$1" stop; pkexec apt-get install -y "$2"; '
                 'flock "$3" true; exec "$1" mount --background')


def _spawn_detached(argv: list[str]) -> None:
    subprocess.Popen(argv, start_new_session=True, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def run_installer(path: Path) -> None:
    """Kurulum programını bu süreçten bağımsız başlatır (iş nesnesine bağlı kalmaz)."""
    if sys.platform.startswith("linux"):
        import posixpath
        cli = posixpath.join(posixpath.dirname(sys.executable), "tgdisk")
        from .config import default_home
        lock = str(default_home() / "tepsi.lock")
        _spawn_detached(["sh", "-c", _LINUX_UPDATE, "tgdisk-guncelle", cli, str(path), lock])
        return
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x01000000   # CREATE_BREAKAWAY_FROM_JOB
    try:
        subprocess.Popen(installer_command(path), close_fds=True, creationflags=flags)
    except OSError:
        subprocess.Popen(installer_command(path), close_fds=True,
                         creationflags=flags & ~0x01000000)
