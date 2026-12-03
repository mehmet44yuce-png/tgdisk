"""Linux: hatırlanan ana anahtarı sistemin parola kasasında (Secret Service: GNOME Anahtarlık,
KDE Cüzdan, KeePassXC) saklar. Kasa yoksa ya da kilidi açılamıyorsa Unavailable; bu durumda
anahtar hiçbir yere yazılmaz ve sürücü her açılışta parola ister."""

from __future__ import annotations

LABEL = "TgDisk"


class Unavailable(OSError):
    pass


class _Store:
    def __init__(self, coll):
        self._coll = coll

    def search(self, attrs):
        return list(self._coll.search_items(attrs))

    def create(self, label, attrs, secret):
        self._coll.create_item(label, attrs, secret, replace=True)


def _open():
    try:
        import secretstorage
        conn = secretstorage.dbus_init()
        coll = secretstorage.get_default_collection(conn)
        if coll.is_locked():
            coll.unlock()
            if coll.is_locked():
                raise Unavailable("parola kasası kilitli")
        return _Store(coll)
    except Unavailable:
        raise
    except Exception as e:                       # modül yok, D-Bus yok, kasa servisi yok
        raise Unavailable(str(e)) from e


def _attrs(home) -> dict:
    return {"uygulama": "tgdisk", "klasor": str(home)}


def available() -> bool:
    try:
        _open()
        return True
    except Unavailable:
        return False


def store(home, data: bytes) -> None:
    _open().create(LABEL, _attrs(home), data)


def fetch(home) -> bytes | None:
    try:
        items = _open().search(_attrs(home))
    except Unavailable:
        return None
    return bytes(items[0].get_secret()) if items else None


def delete(home) -> bool:
    try:
        items = _open().search(_attrs(home))
    except Unavailable:
        return False
    for i in items:
        i.delete()
    return bool(items)
