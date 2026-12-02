"""Şifreleme katmanı.

Anahtar hiyerarşisi
-------------------
parola ──Argon2id──► KEK ──sarar──► ana anahtar (rastgele 32 bayt)
kurtarma anahtarı ─────────sarar──► ana anahtar
ana anahtar ─────────────sarar──► dosya anahtarı (her dosya sürümü için rastgele)
dosya anahtarı ──AES-256-GCM──► 1 MiB'lık bloklar

Blok şifreleme
--------------
Her düz metin blok (son blok hariç BLOCK_SIZE) ayrı ayrı şifrelenir:
    şifreli blok = AES-GCM(dosya_anahtarı, nonce, blok, aad) -> len(blok) + 16 bayt
Nonce = parça no (4 bayt) + blok no (8 bayt). Dosya anahtarı her sürüm için tek
olduğundan ve parça/blok çifti tekrar etmediğinden nonce asla tekrar kullanılmaz.
AAD blok konumunu ve "son blok mu" bilgisini içerir; bloklar yer değiştirilemez,
dosya sessizce kesilemez.

Parça dosyası (Telegram'a yüklenen belge)
-----------------------------------------
    [HEADER_SIZE baytlık başlık][şifreli blok 0][şifreli blok 1]...
Başlık ana anahtarla şifrelenmiş JSON içerir (dosya kimliği, parça sırası, yol,
sarılmış dosya anahtarı). Dizin kaybolursa kanal taranarak arşiv yeniden
kurulabilir. Başlık 4096 bayt olduğundan veri 4 KiB hizalı başlar.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import struct
from dataclasses import dataclass

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import BLOCK_SIZE

KEY_LEN = 32
NONCE_LEN = 12
TAG_LEN = 16
HEADER_SIZE = 4096
HEADER_MAGIC = b"TGDISK01"

# Argon2id: ~64 MiB bellek, masaüstünde yaklaşık yarım saniye
ARGON2_TIME = 3
ARGON2_MEMORY_KIB = 64 * 1024
ARGON2_PARALLELISM = 4


class CryptoError(Exception):
    pass


class WrongPassword(CryptoError):
    pass


def b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"))


# ---------------------------------------------------------------- genel sarma

def seal(key: bytes, data: bytes, aad: bytes) -> bytes:
    """Rastgele nonce ile şifreler: nonce || şifreli metin || etiket."""
    nonce = os.urandom(NONCE_LEN)
    return nonce + AESGCM(key).encrypt(nonce, data, aad)


def open_sealed(key: bytes, blob: bytes, aad: bytes) -> bytes:
    if len(blob) < NONCE_LEN + TAG_LEN:
        raise CryptoError("Şifreli veri çok kısa")
    try:
        return AESGCM(key).decrypt(blob[:NONCE_LEN], blob[NONCE_LEN:], aad)
    except InvalidTag as e:
        raise CryptoError("Şifre çözme başarısız (yanlış anahtar ya da bozuk veri)") from e


# ---------------------------------------------------------------- kasa (vault)

def derive_kek(password: str, salt: bytes, t: int, m: int, p: int) -> bytes:
    return hash_secret_raw(
        password.encode("utf-8"), salt,
        time_cost=t, memory_cost=m, parallelism=p,
        hash_len=KEY_LEN, type=Type.ID,
    )


def format_recovery_key(raw: bytes) -> str:
    s = base64.b32encode(raw).decode("ascii").rstrip("=")
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def parse_recovery_key(text: str) -> bytes:
    s = "".join(ch for ch in text.upper() if ch.isalnum())
    s += "=" * (-len(s) % 8)
    try:
        raw = base64.b32decode(s)
    except Exception as e:  # noqa: BLE001
        raise CryptoError("Kurtarma anahtarı biçimi geçersiz") from e
    if len(raw) != KEY_LEN:
        raise CryptoError("Kurtarma anahtarı uzunluğu geçersiz")
    return raw


_AAD_PW = b"tgdisk/vault/password"
_AAD_RK = b"tgdisk/vault/recovery"


def create_vault(password: str) -> tuple[dict, bytes, str]:
    """Yeni kasa oluşturur. (kasa_json, ana_anahtar, kurtarma_anahtarı_metni) döner."""
    master = secrets.token_bytes(KEY_LEN)
    recovery = secrets.token_bytes(KEY_LEN)
    salt = secrets.token_bytes(16)
    kek = derive_kek(password, salt, ARGON2_TIME, ARGON2_MEMORY_KIB, ARGON2_PARALLELISM)
    vault = {
        "version": 1,
        "kdf": {
            "alg": "argon2id", "salt": b64e(salt),
            "t": ARGON2_TIME, "m": ARGON2_MEMORY_KIB, "p": ARGON2_PARALLELISM,
        },
        "master_by_password": b64e(seal(kek, master, _AAD_PW)),
        "master_by_recovery": b64e(seal(recovery, master, _AAD_RK)),
    }
    return vault, master, format_recovery_key(recovery)


def unlock_vault(vault: dict, password: str) -> bytes:
    k = vault["kdf"]
    kek = derive_kek(password, b64d(k["salt"]), k["t"], k["m"], k["p"])
    try:
        return open_sealed(kek, b64d(vault["master_by_password"]), _AAD_PW)
    except CryptoError as e:
        raise WrongPassword("Parola yanlış") from e


def unlock_vault_with_recovery(vault: dict, recovery_text: str) -> bytes:
    rk = parse_recovery_key(recovery_text)
    try:
        return open_sealed(rk, b64d(vault["master_by_recovery"]), _AAD_RK)
    except CryptoError as e:
        raise WrongPassword("Kurtarma anahtarı yanlış") from e


def change_password(vault: dict, master: bytes, new_password: str) -> dict:
    salt = secrets.token_bytes(16)
    kek = derive_kek(new_password, salt, ARGON2_TIME, ARGON2_MEMORY_KIB, ARGON2_PARALLELISM)
    v = dict(vault)
    v["kdf"] = {"alg": "argon2id", "salt": b64e(salt),
                "t": ARGON2_TIME, "m": ARGON2_MEMORY_KIB, "p": ARGON2_PARALLELISM}
    v["master_by_password"] = b64e(seal(kek, master, _AAD_PW))
    return v


# ---------------------------------------------------------------- dosya anahtarı

_AAD_FK = b"tgdisk/filekey"


def new_file_key() -> bytes:
    return secrets.token_bytes(KEY_LEN)


def wrap_file_key(master: bytes, file_key: bytes) -> bytes:
    return seal(master, file_key, _AAD_FK)


def unwrap_file_key(master: bytes, wrapped: bytes) -> bytes:
    return open_sealed(master, wrapped, _AAD_FK)


# ---------------------------------------------------------------- bloklar

def _block_nonce(part: int, block: int) -> bytes:
    return struct.pack(">IQ", part, block)


def _block_aad(part: int, block: int, last: bool) -> bytes:
    return b"tgdisk/block" + struct.pack(">IQ?", part, block, last)


def encrypt_block(file_key: bytes, part: int, block: int, last: bool, data: bytes) -> bytes:
    return AESGCM(file_key).encrypt(_block_nonce(part, block), data, _block_aad(part, block, last))


def decrypt_block(file_key: bytes, part: int, block: int, last: bool, data: bytes) -> bytes:
    try:
        return AESGCM(file_key).decrypt(_block_nonce(part, block), data, _block_aad(part, block, last))
    except InvalidTag as e:
        raise CryptoError(f"Blok doğrulanamadı (parça {part}, blok {block})") from e


# ---------------------------------------------------------------- parça başlığı

_AAD_HDR = b"tgdisk/header"


def build_header(master: bytes, info: dict) -> bytes:
    payload = json.dumps(info, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    sealed = seal(master, payload, _AAD_HDR)
    body = HEADER_MAGIC + struct.pack(">I", len(sealed)) + sealed
    if len(body) > HEADER_SIZE:
        raise CryptoError("Parça başlığı sığmadı (yol çok uzun)")
    return body + os.urandom(HEADER_SIZE - len(body))


def parse_header(master: bytes, header: bytes) -> dict:
    if len(header) < 12 or header[:8] != HEADER_MAGIC:
        raise CryptoError("TgDisk parçası değil")
    (n,) = struct.unpack(">I", header[8:12])
    sealed = header[12:12 + n]
    return json.loads(open_sealed(master, sealed, _AAD_HDR).decode("utf-8"))


# ---------------------------------------------------------------- yerleşim hesabı

@dataclass(frozen=True)
class Layout:
    """Düz metin konumlarını parça/blok ve şifreli konumlara çevirir."""

    size: int
    blocks_per_part: int
    block_size: int = BLOCK_SIZE

    @property
    def total_blocks(self) -> int:
        return max(1, -(-self.size // self.block_size))

    @property
    def total_parts(self) -> int:
        return -(-self.total_blocks // self.blocks_per_part)

    def block_plain_len(self, gblock: int) -> int:
        if gblock < self.total_blocks - 1:
            return self.block_size
        return self.size - gblock * self.block_size  # 0 olabilir (boş dosya)

    def part_of(self, gblock: int) -> tuple[int, int]:
        """Genel blok no -> (parça no, parça içi blok no)."""
        return divmod(gblock, self.blocks_per_part)

    def cipher_offset_in_part(self, local_block: int) -> int:
        # Son blok dışındaki tüm bloklar tam boyutlu olduğundan formül basit.
        return HEADER_SIZE + local_block * (self.block_size + TAG_LEN)

    def is_last(self, gblock: int) -> bool:
        return gblock == self.total_blocks - 1
