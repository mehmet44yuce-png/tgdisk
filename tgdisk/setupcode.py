"""Kurulum kodu: API ID, API hash ve kanal kimliğini diğer bilgisayara tek satırla taşır.

Biçim: ``TGD1-<base64url(json)>-<sha256(json)[:8]>``. Kod hesaba ya da dosyalara erişim
vermez (giriş için telefon onayı, dosyalar için parola gerekir); yine de yalnız
kullanıcının kendisine gönderilmesi önerilir. Kod hiçbir dosyaya ya da günlüğe yazılmaz.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass

PREFIX = "TGD1-"
# sağlama hep 8 onaltılık karakter: koddan sonra boşluksuz gelen metin ("...1234teşekkürler")
# sağlamaya karışmasın
_CODE_RE = re.compile(r"TGD1-[A-Za-z0-9_-]+-[0-9a-f]{8}")
_BAD = ("Kurulum kodu eksik ya da hatalı kopyalanmış. Asıl bilgisayarda "
        "'tgdisk kurulum-kodu' ile yeniden alın.")
_HEX = set("0123456789abcdef")


class SetupCodeError(ValueError):
    """Mesajı kullanıcıya olduğu gibi gösterilebilir."""


@dataclass(frozen=True)
class SetupCode:
    api_id: int
    api_hash: str
    channel_id: int | None


def validate_api(api_id: str, api_hash: str) -> tuple[int, str]:
    raw_id = str(api_id).strip()
    if not raw_id.isdigit():
        raise SetupCodeError("API ID rakamlardan oluşmalı (ör. 1234567).")
    h = str(api_hash).strip().lower()
    if len(h) != 32 or not set(h) <= _HEX:
        raise SetupCodeError("API hash 32 karakterlik bir koddur (ör. a1b2c3...).")
    return int(raw_id), h


def _checksum(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()[:8]


def make_code(api_id: int, api_hash: str, channel_id: int | None) -> str:
    payload = json.dumps({"i": api_id, "h": api_hash, "c": channel_id},
                         separators=(",", ":")).encode("utf-8")
    body = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    return f"{PREFIX}{body}-{_checksum(payload)}"


def parse_code(text: str) -> SetupCode:
    # E-posta / telefon yapıştırmasının bıraktıklarını at: boşluk, satır sonu, görünmez
    # biçim karakterleri (BOM, sıfır genişlikli boşluk, yumuşak tire); sonra kodu metnin
    # içinden çıkar (tırnak, nokta, "Kodum: ..." gibi çevre metin kalır).
    s = "".join(ch for ch in str(text)
                if not ch.isspace() and unicodedata.category(ch) != "Cf")
    m = _CODE_RE.search(s)
    if not m:
        raise SetupCodeError(_BAD)
    body, sep, check = m.group(0)[len(PREFIX):].rpartition("-")
    if not sep or not body:
        raise SetupCodeError(_BAD)
    try:
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    except (binascii.Error, ValueError):
        raise SetupCodeError(_BAD) from None
    if _checksum(payload) != check:
        raise SetupCodeError(_BAD)
    try:
        data = json.loads(payload)
        api_id, api_hash = validate_api(str(data["i"]), data["h"])
        channel = data.get("c")
        if channel is not None and (isinstance(channel, bool) or not isinstance(channel, int)):
            raise SetupCodeError(_BAD)
    except (ValueError, KeyError, TypeError):
        raise SetupCodeError(_BAD) from None
    return SetupCode(api_id, api_hash, channel)
