# Dizin eşitleme (birden çok bilgisayarda aynı T:) — uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Aynı Telegram kanalını kullanan birden çok TgDisk kurulumu, dizin değişikliklerini kanaldaki şifreli günlük belgeleriyle ~1 dk içinde yakınsatır; yeni bilgisayar `tgdisk join` ile mevcut parolayla katılır.

**Architecture:** Her yerel dizin değişikliği aynı SQLite işleminde `sync_outbox`'a bir op olarak yazılır. `Sync` motoru op'ları toplu, şifreli `.dat` belgesi olarak kanala yükler (push) ve başka cihazların belgelerini kanal sırasıyla uygular (pull). Sıra = kanal konumu (`pos = msg_id * 1_000_000 + belgedeki sıra`). Düğüm yerleşimi (üst klasör, ad, çöp damgası) tek bir "son yazan kazanır" kaydıdır. Yeni bilgisayar en yeni anlık görüntüden (`.pak`) başlar, sabitlenmiş kasadan (`.cfg`) anahtarı parolayla açar.

**Tech Stack:** Python 3.12, SQLite, Telethon 1.46, AES-256-GCM (`crypto.seal`), zlib, pytest + pytest-asyncio yerine mevcut `asyncio.run` deseni.

**Spec:** `docs/superpowers/specs/2026-12-02-iki-bilgisayar-design.md`. Özellikle "Yapıcı kontrolünden sonra verilen kararlar" bölümü önceliklidir.

## Global Constraints

- Test komutu: `.venv/Scripts/python -m pytest -q`. Proje kökünde çalıştırıldı ve 75 test geçti (2026-12-02). Bu deneme yerel arka uç, SQLite ve kriptoyu kapsar; Telegram'ı kapsamaz. Telegram kısmı Task 10'da elle denenir.
- Telegram'a düz metin dosya adı, klasör adı ya da anahtar gitmez. Günlük ve anlık görüntü ana anahtarla `seal` edilir. AAD değerleri: `b"tgdisk/journal"` ve `b"tgdisk/snapshot"`.
- Belge adları `secrets.token_hex(8)` + uzantı biçimindedir:
  - `.bin` parça
  - `.dat` günlük
  - `.pak` anlık görüntü
  - `.cfg` kasa
  
  Adlarda "disk/depolama/tgdisk" geçmez.
- Sabitler (`tgdisk/sync/ops.py`):
  - `POS_MUL = 1_000_000`
  - `PUSH_DEBOUNCE = 3.0` sn
  - `PULL_INTERVAL = 30.0` sn
  - `SNAPSHOT_EVERY = 1000` op
  - `RESCUE_AFTER = 24 * 3600`
  - `PURGE_DELAY = 7 * 24 * 3600`
  - `SEEN_KEEP = 30 * 24 * 3600`
  - `ROOT_UID = "root"`
  - `RESCUE_UID = "recovered"`
  - `RESCUE_NAME = "Kurtarılanlar"`
- Eşitleme hatası sürücüyü durdurmaz. `SyncError`, `BackendError` ve `crypto.CryptoError` yakalanır, `mount.log`'a yazılır ve sonraki turda yeniden denenir.
- Eşitleme kapalı kurulumda (meta `sync_device` yok) davranış bugünküyle aynıdır: outbox yazılmaz, çöp boşaltınca mesajlar hemen silinir. Mevcut 75 test değişmeden geçmelidir.
- Pencere açma yok: yeni alt süreç yok; her şey aynı asyncio döngüsünde.
- Commit mesajlarında kişisel ayrıntı yok. Commit'ten önce kişisel ayrıntı taraması (desen depo dışındaki yerel notlarda) boş dönmeli.

## Review Focus

1. **Aynı anda aynı adla kayıt.** İki bilgisayar aynı klasöre aynı adlı dosya kaydeder. Beklenen: ikisi de kanalda sonra gelen sürümü gösterir, diğeri iki tarafta da çöptedir. Test: Task 5, `test_same_name_both_sides_same_winner`.
2. **Gönderilmemiş yerel değişiklik ile uzaktan değişiklik çakışır.** Örnek: A bir dosyayı taşır (henüz gönderilmedi), B aynı dosyayı çöpe atar. Beklenen: iki taraf aynı sonuca varır. Test: Task 5, `test_local_pending_vs_remote_place`.
3. **Yükleme kanala gitti ama "gönderildi" işareti yazılamadı.** (Çökme) Aynı günlük iki kez gider. Beklenen: hiçbir bilgisayar ikinci kopyayı yeni bir değişiklik saymaz. Test: Task 5, `test_duplicate_journal_after_crash`.
4. **Bir bilgisayar klasörü çöpe atarken diğeri içine dosya ekler.** Beklenen: dosya klasörle birlikte çöpte görünür; klasör geri alınınca birlikte döner. Test: Task 4, `test_create_under_trashed_parent_joins_trash`; Task 5, `test_trash_folder_vs_add_inside`.
5. **Kanaldaki günlük çözülemiyor.** (Bozuk belge ya da başka anahtar) Beklenen: belge atlanır, eşitleme durmaz, sonraki belgeler uygulanır. Test: Task 5, `test_undecryptable_doc_is_skipped`.

---

## Dosya yapısı

| Dosya | Görev |
|---|---|
| `tgdisk/backends/base.py` | `ChannelDoc`, kanal belgesi listeleme / indirme / sabitleme arayüzü |
| `tgdisk/backends/local.py` | Yukarıdakilerin yerel karşılığı (ad yan dosyası, `_pinned`) |
| `tgdisk/backends/telegram.py` | Telethon karşılıkları + `owned_channels` |
| `tgdisk/index.py` | Şema göçü (`rev`, `not_before`, sync tabloları), op yayımı (`_emit`), kök uid |
| `tgdisk/sync/__init__.py` | `Sync`, `SyncError` dışa aktarımı |
| `tgdisk/sync/ops.py` | Sabitler, op sözlüğü kurucuları, belge (de)serileştirme |
| `tgdisk/sync/apply.py` | Uzak op uygulama, çakışma, bekleme kuyruğu, kurtarma |
| `tgdisk/sync/engine.py` | `Sync`: enable, push, pull, snapshot, bootstrap, vault, run_forever, status |
| `tgdisk/app.py` | `App.sync`, açılışta göç + pull, kapanışta push |
| `tgdisk/mount.py` | Motor görevi + durum dosyasına eşitleme alanları |
| `tgdisk/cli.py` | `join`, `status` eşitleme satırları, init/join ortak API sorusu |
| `tests/test_backend_docs.py`, `tests/test_index_ops.py`, `tests/test_sync_apply.py`, `tests/test_sync.py`, `tests/test_join.py` | Testler |

## Op biçimi (tüm görevler için ortak)

Ortak alanlar: `{"op": tür, "id": uuid4().hex, "dev": device_id, "ts": time.time()}`.

| op | ek alanlar |
|---|---|
| `mkdir` | `uid, parent, name, mtime, ctime` |
| `file` | `uid, parent, name, size, mtime, ctime, sha256, fk` (sarılı dosya anahtarı, b64), `bpp, parts: [[idx, msg_id, plain, cipher], ...]` |
| `place` | `uid, parent, name, del` (çöp damgası float ya da `null`). Taşıma, çöpe atma, geri alma ve geri alıp taşıma hep budur; gönderen düğümün **tam** yerleşimini yazar |
| `purge` | `uids: [...]` (alt ağaç dahil, çocuklar önce) |

`parent` ile üst klasörün uid'i kastedilir. Günlük belgesi `{"v": 1, "dev": ..., "ops": [...]}` → `zlib.compress` → `seal(master, ·, b"tgdisk/journal")` olur.

Anlık görüntü: `{"v": 1, "dev", "upto": msg_id, "nodes": [...], "seen": [[op_id, pos, ts], ...]}`, `seal(·, b"tgdisk/snapshot")` ile mühürlenir. Her düğümün alanları:

- `uid, parent, name, is_dir, size, mtime, ctime, sha256, fk, bpp`
- `del`: deleted_at
- `rev`
- `parts`

Bir op uygulanırken `pos > düğüm.rev` ise yerleşim değişir. `rev < 0`, gönderilmemiş yerel op demektir ve +sonsuz sayılır.

---

### Task 1: Arka uçta kanal belgeleri

**Files:**
- Modify: `tgdisk/backends/base.py`, `tgdisk/backends/local.py`, `tgdisk/backends/telegram.py`
- Test: `tests/test_backend_docs.py`

**Interfaces:**
- Produces:
  - `@dataclass ChannelDoc(msg_id: int, name: str, size: int)` (base.py).
  - `Backend` metotları:
    - `async list_after(after_id: int) -> list[ChannelDoc]`: artan sırada, yalnız belgeler.
    - `async latest_doc(suffix: str) -> ChannelDoc | None`: en yeniden geriye tarar.
    - `async download(msg_id: int) -> bytes`: base'de varsayılan uygulama `read(msg_id, 0, size)`.
    - `async pin(msg_id: int) -> None`
    - `async pinned() -> ChannelDoc | None`
  - Varsayılanları `NotImplementedError` verir; `download` hariç.
  - `TelegramBackend.owned_channels() -> list[tuple[int, int, str]]`: (id, access_hash, başlık). Yalnızca sahibi olunan yayın kanalları döner.

- [ ] **Step 1: Failing test.** `tests/test_backend_docs.py`:
  - `test_list_after_returns_names_in_order`: iki `LocalBackend` örneği aynı kökü paylaşır. `a.upload(x, "aa.dat")`, `b.upload(y, "bb.pak")` yapılır. `await a.list_after(0)` sonucunun `[d.name ...] == ["aa.dat", "bb.pak"]` ve msg_id'lerin artan olduğu doğrulanır. `list_after(ilk_id)` yalnızca ikinciyi döner.
  - `test_latest_doc_and_download`: `latest_doc(".pak")` en son `.pak`'ı verir, `download` içeriği aynen döner. Hiç yoksa `None` döner.
  - `test_pin_roundtrip`: `pinned()` başta `None` döner. `pin(m)` sonrası `pinned().msg_id == m`; ikinci `pin` öncekinin yerine geçer. İkinci `LocalBackend` örneği de aynı sabitlemeyi görür.
  - `test_delete_removes_name_sidecar`: silinen mesaj `list_after(0)`'da görünmez.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_backend_docs.py -q`. Beklenen: FAIL (`AttributeError: list_after`).
- [ ] **Step 3: Implement.**
  - **LocalBackend:**
    - Ad `<id>.name` yan dosyasına yazılır. Bu yazma `os.replace` ile `.bin` yerleşmeden önce yapılır.
    - Sabitleme `_pinned` dosyasına yazılır.
    - `iter_messages` yalnız `*.bin` dosyalarını görmeye devam eder.
  - **TelegramBackend:**
    - `list_after`: `client.iter_messages(peer, min_id=after_id, reverse=True)`. `m.file.name` ve `m.file.size` kullanılır, belgesizler atlanır.
    - `latest_doc`: `client.iter_messages(peer)` en yeniden geriye taranır; adı `suffix` ile biten ilk belge döner.
    - `pin`: `client.pin_message(peer, msg_id, notify=False)`.
    - `pinned`: `client.get_messages(peer, ids=types.InputMessagePinned())`.
    - `owned_channels`: `client.iter_dialogs()` taranır; `d.is_channel and d.entity.broadcast and d.entity.creator` olanlar alınır.
- [ ] **Step 4: Run** aynı komut + tüm paket. Beklenen: PASS, 75 + 4.
- [ ] **Step 5: Commit** `feat(backend): kanal belgelerini listeleme, indirme, sabitleme`.

### Task 2: Dizin şeması göçü, kök uid, gecikmeli silme

**Files:**
- Modify: `tgdisk/index.py`, `tgdisk/core.py`
- Test: `tests/test_index_ops.py`

**Interfaces:**
- Produces:
  - Şema eklemeleri:
    - `nodes.rev INTEGER NOT NULL DEFAULT 0`
    - `orphan_msgs.not_before REAL NOT NULL DEFAULT 0`
    - Tablolar:
      - `sync_outbox(seq INTEGER PRIMARY KEY AUTOINCREMENT, op_id TEXT UNIQUE, body TEXT, uids TEXT, sent_pos INTEGER, created REAL)`
      - `sync_pending(id INTEGER PRIMARY KEY, pos INTEGER, wait_uid TEXT, body TEXT, added REAL)`
      - `sync_seen(op_id TEXT PRIMARY KEY, pos INTEGER, ts REAL)`
  - Var olan veritabanında eksik sütunlar `PRAGMA table_info` + `ALTER TABLE ... ADD COLUMN` ile eklenir.
  - Yeni dizinde kök `uid = "root"` olur.
  - `Index` metotları:
    - `node_by_uid(uid: str) -> Node | None`
    - `sync_enabled -> bool` (property): meta `sync_device` var mı.
    - `device_id -> str | None` (property).
    - `orphans(now: float | None = None) -> list[int]`: yalnız `not_before <= now` olanlar.
    - `Node.rev: int`.
  - `Disk._fk_cache` anahtarı `node.uid` olur. Neden: id yeniden kullanılınca yanlış anahtar kalmasın.

- [ ] **Step 1: Failing tests.**
  - `test_new_index_root_uid_is_root`: `Index(p).node(1).uid == "root"`.
  - `test_old_db_gets_new_columns`: eski şemayla (rev ve not_before yok) elle bir db kurulur ve `Index(p)` ile açılır. `Node.rev == 0` olmalı; `sync_outbox` sorgulanabilmeli.
  - `test_purge_delays_message_delete_when_sync_enabled`:
    - `index.set_meta("sync_device", "d1")` yapılır.
    - Bir dosya `disk.put` ile yüklenir ve `rm` ile çöpe atılır.
    - `disk.empty_trash()` sonrası parça dosyası depoda **durur**.
    - `index.orphans(now=time.time() + 7*24*3600 + 1)` mesajı döner.
  - `test_purge_immediate_without_sync`: aynı akış meta olmadan çalıştırılır; parça hemen silinir. Bu bugünkü davranıştır.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_index_ops.py -q`. Beklenen: FAIL.
- [ ] **Step 3: Implement.**
  - `_queue_orphans(msgs, delay: float = 0)`. `purge` şu gecikmeyi verir: `PURGE_DELAY if self.sync_enabled else 0`.
  - `Disk.flush_orphans` `index.orphans()` çağırır; varsayılan `now=time.time()`.
  - `PURGE_DELAY` `tgdisk/sync/ops.py`'den gelir; bu görevde o dosyayı yalnızca sabitlerle oluştur.
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(index): eşitleme şeması, sabit kök uid, gecikmeli kalıcı silme`.

### Task 3: Yerel değişikliklerden op yayımı (outbox)

**Files:**
- Modify: `tgdisk/index.py`
- Create: `tgdisk/sync/ops.py` (kurucular)
- Test: `tests/test_index_ops.py`

**Interfaces:**
- Consumes: Task 2 şeması.
- Produces:
  - `ops.py` kurucuları. Her biri `dev` ve `ts` alanlarını kendisi doldurur.
    - `make_mkdir(dev, node, parent_uid) -> dict`
    - `make_file(dev, node, parent_uid, parts: list[Part]) -> dict`
    - `make_place(dev, node, parent_uid) -> dict`
    - `make_purge(dev, uids: list[str]) -> dict`
  - `Index._emit(op: dict, uids: list[str]) -> None`:
    - Eşitleme kapalıysa hiçbir şey yapmaz.
    - Açıksa outbox'a ekler ve `uids` düğümlerinin `rev`'ini `-seq` yapar (beklemede).
  - `Index.outbox(limit: int = 500) -> list[tuple[int, dict]]`: (seq, op).
  - `Index.mark_sent(items: list[tuple[int, int]]) -> None`: (seq, pos) çiftleri. İşlem:
    - `sent_pos` yazılır.
    - `UPDATE nodes SET rev=pos WHERE uid IN (op.uids) AND rev = -seq`.
    - `sync_seen`'e eklenir.
  - `Index.unsent_count() -> int`.

Yayım noktaları. Hepsi kendi `transaction()`'ının içinde yayımlanır:

| Metot | Yayımlanan op'lar |
|---|---|
| `mkdir` | `mkdir` |
| `finish_file` | `file` (parçalarla); eski sürüm çöpe gittiyse onun için `place(del=damga)` |
| `move` | taşınan için `place`; üzerine yazılan için `place(del)` |
| `delete` | `place(del)` |
| `restore` | `place(del=None)` |
| `restore_to` | `place`; üzerine yazılan için `place(del)` |
| `purge` | `purge` (tüm hedef uid'ler) |

`abort_file`, `_touch` ve `begin_file` yayım yapmaz.

- [ ] **Step 1: Failing tests.** Eşitleme açık bir `disk` fixture'ında:
  - `test_each_local_change_emits_one_op`: `mkdir /a`, `put f /a/x`, `mv /a/x /a/y`, `rm /a/y`, `restore`, `empty_trash` çalıştırılır. Outbox'taki op türleri sırasıyla `["mkdir", "file", "place", "place", "place", "purge"]` olmalı. `file` op'unda `parts` uzunluğu parça sayısına eşit, `parent` mkdir'in uid'i olmalı.
  - `test_overwrite_emits_file_and_trash_place`: aynı yola ikinci `put` yapılır. Son iki op `file` (yeni uid) ve `place` (eski uid, `del` dolu) olmalı.
  - `test_pending_rev_and_mark_sent`: `mkdir` sonrası `node.rev < 0` olur. `mark_sent([(seq, 5_000_001)])` sonrası `node.rev == 5_000_001` ve `unsent_count() == 0` olur.
  - `test_mark_sent_does_not_clobber_newer_pending`:
    - İki ardışık `mv` yapılır (seq1, seq2).
    - Yalnız seq1 gönderilmiş işaretlenir.
    - `rev == -seq2` kalmalı.
  - `test_no_outbox_when_sync_disabled`: varsayılan `disk` fixture'ında `unsent_count() == 0` olmalı.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_index_ops.py -q`. Beklenen: FAIL.
- [ ] **Step 3: Implement** yukarıdaki imzalarla. `finish_file` mevcut parçaları `self.parts(node_id)`'den okur.
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(index): yerel değişiklikleri eşitleme kutusuna yaz`.

### Task 4: Uzak op uygulama ve çakışma kuralları

**Files:**
- Create: `tgdisk/sync/apply.py`
- Test: `tests/test_sync_apply.py`

**Interfaces:**
- Consumes: Task 2–3 (`node_by_uid`, `_subtree`, `_mark_deleted`, `rev`).
- Produces:
  - `apply_op(index: Index, op: dict, pos: int) -> None`. Doğrudan SQL ile yazar; `_emit` çağırmaz. Tek `transaction()` içinde çalışır.
  - `retry_pending(index: Index, now: float) -> int`. Bekleyenleri yeniden dener. `RESCUE_AFTER`'ı aşanlarda:
    - oluşturma op'ları (`mkdir` / `file`) `RESCUE_UID` klasörüne bağlanır,
    - `place` op'ları atılır.
    
    Dönüş değeri: uygulanan + atılan sayısı.
  - `pending_count(index) -> int`.

Kurallar. Spec'in "Yapıcı kontrolünden sonra verilen kararlar" bölümünü uygular.

- **`mkdir` / `file`:**
  - uid zaten varsa hiçbir şey yapılmaz.
  - `parent` bilinmiyorsa `sync_pending`'e girer (`wait_uid = parent`).
  - Aksi halde düğüm eklenir (`rev = pos`, `state='ready'`). Parçalar eklenir. Ardından ad çakışması çözülür.
  - Üst klasör çöpteyse yeni düğümün `deleted_at`'i üstün damgası olur.
  - Düğüm eklendikten sonra `wait_uid = bu uid` olan bekleyenler `pos` sırasıyla yeniden denenir.
- **`place`:**
  - uid bilinmiyorsa `sync_pending`'e girer (`wait_uid = uid`).
  - `pos <= rev` ise ya da `rev < 0` ise atlanır.
  - Yeni `parent` bilinmiyorsa bekler.
  - Aksi halde sırayla:
    1. `del` önceki durumdan farklıysa çöpe atılır (`_mark_deleted(uid, del)`) ya da geri alınır (eski damgayla çöpe gitmiş alt ağaç canlanır).
    2. `parent` ve `name` yazılır.
    3. `rev = pos` yazılır.
    4. Ad çakışması çözülür.
  - Klasörün kendi altına taşınması reddedilir (op atlanır, log).
- **Ad çakışması** (aynı üst klasörde aynı adlı iki canlı düğüm):
  - Kazanan, `(etkin_rev, uid)` değeri büyük olandır. `rev < 0` +sonsuz sayılır.
  - Kaybeden dosyaysa `deleted_at` kazananın op `ts`'i olur.
  - Kaybeden klasörse adı `f"{ad} (çakışma {uid[:4]})"` olur.
  - Çözüm, `nodes_live_name` indeksi ihlal edilmeden yapılır: önce kaybeden değiştirilir, sonra kazanan yazılır.
- **`purge`:** verilen uid'lerin düğümleri çocuklar önce silinir; olmayanlar yok sayılır. `orphan_msgs`'a **eklenmez** (parçaları purge eden bilgisayar siler).
- **Kurtarma klasörü:** `RESCUE_UID` yoksa kökte `RESCUE_NAME` adıyla oluşturulur (`rev = 0`). Ad doluysa sonuna `" (2)"` eklenir.

- [ ] **Step 1: Failing tests.** `tests/test_sync_apply.py`. Op'lar `ops.make_*` ile ya da elle sözlük olarak kurulur.
  - `test_mkdir_then_file_creates_tree`
  - `test_file_before_parent_waits_then_applies`: önce `file` gelir (`pending_count == 1`), sonra `mkdir`. Dosya görünür; `pending_count == 0` olur.
  - `test_replay_is_idempotent`: aynı op dizisi iki kez uygulanınca `dump` aynı kalır.
  - `test_place_older_pos_ignored`, `test_place_skipped_when_local_pending` (rev < 0)
  - `test_name_conflict_file_loser_trashed`: aynı adla iki `file` gelir. Büyük pos canlı kalır, diğeri çöpte olur.
  - `test_name_conflict_folder_loser_renamed`: kaybeden klasör `"x (çakışma abcd)"` adını alır.
  - `test_create_under_trashed_parent_joins_trash`: önce `place(del=T)` klasörü çöpe atar, sonra o klasöre `file` gelir. Dosyanın `deleted_at == T` olmalı. Sonra `place(del=None)` gelir; ikisi de canlanmalı.
  - `test_purge_removes_and_does_not_queue_orphans`
  - `test_rescue_after_24h`: üstü hiç gelmeyen `file` için `retry_pending(now + RESCUE_AFTER + 1)` çağrılır. Dosya `/Kurtarılanlar/<ad>`'da görünmeli. Aynı koşulda bekleyen `place` atılmalı.
  - `test_move_into_own_subtree_skipped`
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_sync_apply.py -q`. Beklenen: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** `apply.py`. Testlerde kullanılan `dump(index) -> set[tuple]` yardımcısını `tests/sync_helpers.py`'ye koy. Demet: `(yol, is_dir, size, sha256, çöpte_mi)`, uid sırasına bakmaz.
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(sync): uzak değişiklikleri uygulama ve çakışma kuralları`.

### Task 5: Sync motoru — push / pull, tekrar koruması

**Files:**
- Create: `tgdisk/sync/engine.py`, `tgdisk/sync/__init__.py`
- Modify: `tgdisk/sync/ops.py` (belge kodlama)
- Test: `tests/test_sync.py`, `tests/sync_helpers.py`

**Interfaces:**
- Consumes: Task 1 (`list_after`, `download`, `upload`), Task 3 (`outbox`, `mark_sent`), Task 4 (`apply_op`, `retry_pending`).
- Produces:
  - `class SyncError(Exception)`.
  - `ops` kodlayıcıları:
    - `encode_journal(master, dev, ops) -> bytes`
    - `decode_journal(master, blob) -> dict`
  - `class Sync`:
    - `__init__(self, index: Index, backend: Backend, master: bytes, tmp_dir: Path, say: Callable[[str], None] = lambda m: None)`
    - `async push(self) -> int`: gönderilen op sayısı.
    - `async pull(self) -> int`: uygulanan op sayısı.
    - `last_ok: float | None`, `last_error: str | None`.
  - `tests/sync_helpers.py`:
    - `make_pc(tmp_path, name, store, master) -> PC`. `PC` alanları: `index, disk, sync`. Eşitleme açık, ayrı `device_id`.
    - `async converge(*pcs)`: her biri push, sonra her biri pull; değişiklik kalmayana dek en çok 5 tur.
    - `dump(index)`.

Davranış:

- **`push`:**
  1. `outbox()` boşsa 0 döner.
  2. Doluysa `encode_journal` ile kodlanır, `tmp_dir`'e yazılır ve `token_hex(8) + ".dat"` adıyla yüklenir.
  3. `mark_sent([(seq, msg_id * POS_MUL + i)])` yazılır.
  4. Yükleme hatasında op'lar outbox'ta kalır ve hata yükseltilir.
- **`pull`:**
  - `list_after(meta sync_last_msg)` ile yeni belgeler alınır.
  - `.dat` belgeleri: indirilir ve çözülür. Her op için (i = belgedeki sıra):
    - `op_id` `sync_seen`'deyse atlanır.
    - Kendi cihazının op'uysa ve outbox'ta gönderilmemiş duruyorsa (çökme kurtarma) `mark_sent` ile o konum yazılır.
    - Başkasının op'uysa `apply_op` çalışır, ardından `sync_seen`'e eklenir.
  - Çözülemeyen `.dat` belgesi `say` ile bildirilir ve atlanır.
  - Diğer uzantılar atlanır.
  - `sync_last_msg` her belgeden sonra, o belgenin op'larıyla aynı işlemde yazılır.
  - Sonunda `retry_pending(time.time())` çalışır.

- [ ] **Step 1: Failing tests.** `tests/test_sync.py`; iki "bilgisayar" aynı `store` üzerinde çalışır.
  - `test_different_files_converge`
  - `test_same_name_both_sides_same_winner`: A ve B, push etmeden önce aynı yola farklı içerik koyar. Sonra A push, B push, `converge` çalışır.
    - `dump`'lar eşit olmalı.
    - Canlı dosyanın sha'sı B'nin içeriği olmalı (kanalda sonra gelen).
    - A'nın sürümü iki tarafta da çöpte olmalı.
  - `test_local_pending_vs_remote_place`: A `mv /x /y` yapar (henüz göndermez), B `rm /x` yapar. B push, A pull, A push, `converge`. Sonuçta iki taraf eşit olmalı; dosya çöpte, adı `y` olmalı (A'nın op'u sonra geldi).
  - `test_trash_folder_vs_add_inside`
  - `test_duplicate_journal_after_crash`:
    - A'nın `mark_sent` adımı bir kez istisna atacak şekilde yamalanır (`monkeypatch`); push yükler ama işaretleyemez.
    - Ardından A pull + push yapar.
    - Kanalda iki `.dat` olur. Bu arada B, A'nın ilk ve ikinci belgesi arasında bir `place` yayımlamıştır.
    - `converge` sonrası `dump`'lar eşit olmalı.
  - `test_push_failure_keeps_ops`: `upload` bir kez `BackendError` atar. `unsent_count` aynı kalır. İkinci push başarılı olur ve B görür.
  - `test_undecryptable_doc_is_skipped`: depoya rastgele baytlı bir `.dat` yüklenir. B'nin pull'u hata vermez ve sonraki geçerli belgeyi uygular.
  - `test_journal_has_no_plaintext_names` (gözlem 0145: yokluk testi çözülmüş biçimle kanıtlanır):
    - `"gizli-ad-123.txt"` yüklenip push edilir.
    - Depodaki `.dat` baytlarında `"gizli-ad-123".encode()` **yok** olmalı.
    - **Ayrıca** `decode_journal(master, aynı_bayt)` içinde aynı ad **var** olmalı. Bu, kontrolün doğru kanala baktığının kanıtıdır.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_sync.py -q`. Beklenen: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(sync): günlük gönderme/alma ve tekrar koruması`.

### Task 6: Anlık görüntü ve katılma başlangıcı

**Files:**
- Modify: `tgdisk/sync/engine.py`, `tgdisk/sync/ops.py`
- Test: `tests/test_sync.py`

**Interfaces:**
- Consumes: Task 5.
- Produces:
  - `ops` kodlayıcıları:
    - `encode_snapshot(master, payload: dict) -> bytes`
    - `decode_snapshot(master, blob) -> dict`
  - `Sync` metotları:
    - `async snapshot(self) -> int | None`:
      - Önce `pull` ve `push` çalışır.
      - Outbox ya da pending boş değilse `None` döner.
      - Yoksa `.pak` yükler ve msg_id'yi döner.
      - Meta `sync_ops_since_snap` sıfırlanır.
      - `seen` alanı yalnız `ts > now - SEEN_KEEP` olanları taşır.
    - `async snapshot_if_due(self) -> int | None`: `sync_ops_since_snap >= SNAPSHOT_EVERY` ise çalışır. Sayaç push ve pull'da artar.
    - `async bootstrap(self) -> None`:
      - Kök dışında düğüm varsa `SyncError` verir.
      - `latest_doc(".pak")` yoksa `SyncError("Bu kanalda eşitleme bilgisi yok ...")` verir.
      - Görüntüyü yükler: üst klasörler önce gelir; `rev` ve `deleted_at` aynen alınır.
      - `sync_last_msg = upto` yapar, ardından `pull()` çalışır.

- [ ] **Step 1: Failing tests.**
  - `test_join_from_snapshot_matches`:
    - A'da klasörler, dosyalar ve bir çöp öğesi olur. Sonra `snapshot()` alınır.
    - Ardından A'da bir değişiklik daha yapılır ve push edilir.
    - Yeni C (boş dizin) `bootstrap()` çalıştırır.
    - `dump(C) == dump(A)` olmalı. C bir dosyanın ilk baytlarını `disk.read` ile okuyabilmeli.
  - `test_snapshot_refused_when_outbox_not_empty`
  - `test_bootstrap_without_snapshot_raises`
  - `test_snapshot_replay_overlap_is_harmless`: `upto`'dan önceki bir günlük C'ye yeniden uygulanır. `dump` değişmemeli.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_sync.py -q -k "snapshot or join"`. Beklenen: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(sync): anlık görüntü ve görüntüden başlama`.

### Task 7: Eşitlemeyi açma (göç), kasa yayımı, App entegrasyonu

**Files:**
- Modify: `tgdisk/sync/engine.py`, `tgdisk/app.py`, `tgdisk/cli.py` (`with_app` değişmez)
- Test: `tests/test_join.py`

**Interfaces:**
- Consumes: Task 1 (`pin`, `pinned`), Task 6 (`snapshot`).
- Produces:
  - `Sync.__init__` ek parametresi: `vault_path: Path | None = None`.
  - `async Sync.enable(self) -> bool`. Zaten açıksa `False` döner. Açık değilse tek işlemde:
    - `sync_device = uuid4().hex`
    - kök uid `"root"`'a yazılır
    - mevcut tüm düğümlerin `rev = 0` yapılır
    
    Ardından `publish_vault()` ve `snapshot()` çalışır; `True` döner. Parçalar yeniden yüklenmez.
  - `async Sync.publish_vault(self) -> bool`:
    - `vault.json`'ın sha256'sı meta `sync_vault_sha`'dan farklıysa dosyayı `.cfg` olarak yükler ve sabitler.
    - Meta'ya `sync_vault_sha` ve `sync_vault_msg` yazılır.
  - `async Sync.refresh_vault(self) -> bool`:
    - Sabitlenmiş msg_id `sync_vault_msg`'dan farklıysa belge indirilir.
    - Yerel `vault.json` ile `master_by_recovery` aynıysa yerelin yerine yazılır. Bu, kurtarma anahtarı değişmediği için aynı kasa olduğunun **eşdeğerlik ölçüsüdür**.
    - Farklıysa `say` ile uyarı verilir ve dosya yazılmaz.
  - `App.sync: Sync`.
  - `App.open(connect=True)` sırası:
    1. `recover_interrupted`
    2. `sync.enable()` ya da `sync.pull()`
    3. `sync.refresh_vault()`
    
    Bu adımlar `SyncError`, `BackendError` ve `CryptoError` yakalanarak yürür; hata `App.sync_warning: str | None`'a yazılır.
  - `App.close`: önce en iyi çabayla `sync.push()`. Hata yutulur; op'lar outbox'ta kalır.
  - `cmd_passwd` dokunulmaz: yeni `vault.json`'ı motor sonraki `publish_vault`'ta yükler (Task 8 döngüsü ve `App.open`).

- [ ] **Step 1: Failing tests.** `tests/test_join.py`. Ev klasörü `write_vault` + `save_config(Config(backend="local", local_store=...))` ile kurulur; `App.open(paths, master=...)` ile açılır.
  - `test_first_open_migrates_without_reupload`:
    - Eşitlemesiz bir kurulumda `put` yapılır ve kapatılır.
    - Depodaki `.bin` sayısı sayılır.
    - `App.open` sonrası:
      - `index.sync_enabled` doğru olmalı
      - kök uid `"root"` olmalı
      - `pinned()` bir `.cfg` göstermeli
      - bir `.pak` olmalı
      - `.bin` sayısı değişmemiş olmalı
  - `test_second_open_does_not_republish`: ikinci `App.open`'da `.cfg` ve `.pak` sayıları değişmemeli.
  - `test_passwd_change_is_published_and_picked_up`:
    - A'da `change_password` ile `vault.json` değiştirilir.
    - A yeniden açılınca yeni `.cfg` sabitlenmeli.
    - B (katılmış) açılınca yerel `vault.json`'ı yeni parolayla açılabilmeli.
  - `test_foreign_vault_not_adopted`: başka kasanın `.cfg`'si sabitlenir. B'nin `vault.json`'ı değişmemeli.
  - `test_open_survives_sync_failure`: `list_after` `BackendError` atar. `App.open` yine döner ve `sync_warning` doludur.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_join.py -q`. Beklenen: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(sync): ilk açılışta eşitlemeye geçiş ve kasa yayımı`.

### Task 8: Sürücü açıkken arka plan döngüsü ve durum

**Files:**
- Modify: `tgdisk/sync/engine.py`, `tgdisk/mount.py`, `tgdisk/cli.py` (`cmd_status`)
- Test: `tests/test_sync.py`, `tests/test_mount.py`

**Interfaces:**
- Consumes: Task 5–7.
- Produces:
  - `async Sync.run_forever(self, stop: asyncio.Event, flush_orphans: Callable[[], Awaitable[None]] | None = None) -> None`. `run_mount` buna `app.disk.flush_orphans` verir. Her turda:
    1. Outbox'ın en eski gönderilmemiş op'u `PUSH_DEBOUNCE`'tan eskiyse push.
    2. `PULL_INTERVAL` dolduysa pull + `refresh_vault` + `publish_vault`.
    3. `snapshot_if_due`.
    4. `flush_orphans()` (verildiyse) Task 2 kuralıyla, saatte bir.
    
    Hata olursa `last_error` yazılır ve bekleme 30 → 60 → … → 300 sn diye büyür. Başarıda bekleme sıfırlanır. `stop` kurulunca son bir push yapılır ve döner. Tur aralığı 1 sn.
  - `Sync.status(self) -> dict`: `{"sync_last": float | None, "sync_unsent": int, "sync_waiting": int, "sync_error": str | None}`.
  - `mount._write_status(home, drive, pending, extra: dict | None = None)`: `extra` durum JSON'una eklenir.
  - `run_mount`:
    - Sürücü hazır olunca `asyncio.create_task(app.sync.run_forever(stop))` başlatılır.
    - `_watch` her turda `app.sync.status()`'u durum dosyasına yazar.
    - Kapanışta `stop.set()` yapılır ve görev 30 sn'ye kadar beklenir.
  - `cmd_status` ek satırları:
    - `"Son eşitleme: HH:MM"` ya da `"Henüz eşitlenmedi"`
    - `unsent > 0` ise `"Diğer bilgisayarlara gönderilmeyi bekleyen değişiklik: N"`
    - `sync_error` varsa `"Eşitleme sorunu: ... (kendiliğinden yeniden denenecek)"`

- [ ] **Step 1: Failing tests.**
  - `test_run_forever_pushes_and_pulls`:
    - A ve B'de `run_forever` görevleri başlatılır. `PUSH_DEBOUNCE` ve `PULL_INTERVAL` monkeypatch ile 0.05'e çekilir.
    - A'da `put` yapılır.
    - Kısa bir bekleme döngüsü (`asyncio.wait_for` + koşul, en çok 5 sn) içinde B'de dosya görünmeli.
    - `stop` sonrası görevler biter.
  - `test_run_forever_survives_errors`: `list_after` iki kez hata atar. `status()["sync_error"]` dolu olur; sonra başarı gelince `None` olur.
  - `test_status_prints_sync_lines` (test_mount.py):
    - Durum dosyası `{"drive": "T:", "pending": 0, "sync_last": t, "sync_unsent": 2, "sync_error": null}` yazılır.
    - `_is_running` `True` yapılır.
    - Çıktıda `"gönderilmeyi bekleyen değişiklik: 2"` olmalı.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_sync.py tests/test_mount.py -q`. Beklenen: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(mount): sürücü açıkken arka planda eşitleme, durum satırları`.

### Task 9: `tgdisk join` komutu ve belgeler

**Files:**
- Modify: `tgdisk/cli.py`, `README.md`
- Test: `tests/test_join.py`

**Interfaces:**
- Consumes: Task 1 (`owned_channels`, `pinned`, `download`), Task 6 (`bootstrap`).
- Produces:
  - `async join_from_backend(paths: Paths, cfg: Config, backend: Backend, unlock: Callable[[dict], bytes]) -> bytes`. İş akışı:
    1. `pinned()` alınır; yoksa `AppError("Bu kanalda sabitlenmiş kasa yok ...")`.
    2. `.cfg` indirilip JSON'a çevrilir.
    3. `unlock(vault)` ile ana anahtar açılır.
    4. `write_vault` ve `save_config` çalışır.
    5. Index açılır; `Sync.bootstrap()` çalışır. Meta `sync_device` yeni üretilir; `sync_vault_sha` ve `sync_vault_msg` sabitlenmiş belgeden yazılır.
    
    Dönüş değeri ana anahtardır.
  - `cmd_join(args, paths)`. Önce kurulum yoksa denetlenir; `vault.json` varsa ve `--force` verilmemişse hata verir.
    - **Telegram:**
      1. API ID ve hash `cmd_init` ile ortak `_ask_api(cfg)` ile sorulur.
      2. Giriş yapılır (`_telegram_setup(create_channel=False)`).
      3. `owned_channels()` numaralı liste olarak gösterilir; kullanıcı numara seçer.
      4. `cfg.channel_id` ve `channel_access_hash` yazılır.
    - **Yerel:** `--backend local --store DIR` ile doğrudan ilerlenir.
    - **Kilit açma:** `unlock` önce parola sorar. `--recovery` verilmişse kurtarma anahtarı sorar. Yanlış girişte en çok 3 deneme hakkı vardır.
    - **Kapanış soruları:** "Bu bilgisayarda parola hatırlansın mı? (e/h)" → `save_remembered`. "T: Windows açılışında gelsin mi? (e/h)" → `cmd_autostart(on, now=True)`.
  - Parola, telefon ve kod yalnız `input` / `getpass` ile alınır; hiçbir yere yazılmaz.

- [ ] **Step 1: Failing tests.**
  - `test_join_local_with_password`:
    - A göç etmiş bir kurulumdur.
    - `join_from_backend` B'nin boş ev klasörüne aynı depo ve `unlock=lambda v: crypto.unlock_vault(v, "parola")` ile çalıştırılır.
    - `dump(B) == dump(A)` olmalı ve B'nin `vault.json`'ı A'nınkine eşit olmalı.
  - `test_join_with_recovery_key`: aynı akış `unlock_vault_with_recovery` ile.
  - `test_join_wrong_password_raises_and_writes_nothing`: `WrongPassword` yükselmeli; B'de `vault.json` ve `config.json` oluşmamalı.
  - `test_join_refuses_existing_install`: `cli.main(["--home", B, "join", "--backend", "local", "--store", S])` mevcut kurulumda hata mesajı vermeli.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_join.py -q`. Beklenen: FAIL.
- [ ] **Step 3: Implement.** README güncellemesi:
  - "Başka bir bilgisayardan kullanma" bölümü eklenir: kurulum adımları + `tgdisk join`.
  - "Bilinen sınırlar"daki "dizin eşitleme henüz yok" maddesi kaldırılır. Yerine iki madde gelir: "değişiklikler ~1 dk içinde geçer" ve "aynı adla eşzamanlı kayıtta kanalda sonra gelen geçerli olur, diğeri çöpe gider".
  - Yol haritası Aşama 3'te "dizin eşitleme ✅" yazılır.
- [ ] **Step 4: Run** tüm paket. Beklenen: PASS.
- [ ] **Step 5: Commit** `feat(cli): tgdisk join ile var olan kanala katılma`.

### Task 10: Gerçek Telegram denemesi (elle, kullanıcıyla)

**Files:** yok (kod değişirse ilgili görevin testleriyle birlikte).

- [ ] **Step 1:** Kullanıcı `tgdisk stop` çalıştırır. Önce `tgdisk status` ile bekleyen yükleme olmadığı görülür.
- [ ] **Step 2:** Yeni sürümle `tgdisk info` çalıştırılır; geçiş burada olur. Kanalda bir `.cfg` (sabitli) ve bir `.pak` görünmeli. `.bin` sayısı değişmemeli. Bu denetimi kendim yaparım: `with_app` içinde `list_after(0)` sayımı.
- [ ] **Step 3:** Aynı bilgisayarda ikinci kurulum açılır: `tgdisk --home D:\tgdisk-ikinci join`. Kullanıcı API bilgilerini, telefonu, kodu ve TgDisk parolasını **kendisi** yazar; kanalı listeden seçer. Beklenen: `tgdisk --home D:\tgdisk-ikinci ls -l /` asıl kurulumla aynı.
- [ ] **Step 4:** İkinci kurulumda `put` ile küçük bir dosya yüklenir. Asıl kurulumda `tgdisk ls` ile görünmeli; `get` ile indirilince SHA-256 tutmalı.
- [ ] **Step 5:** `tgdisk autostart on --now` ile T: yeniden açılır. İkinci kurulumdan yüklenen dosya ~1 dk içinde T:'de görünmeli.
- [ ] **Step 6:** CLAUDE.md'ye "Durum" notu yazılır (yerel dosya, commit edilmez).

## Tüketici zinciri (her üretilen şeyin kullanıldığı yer)

- **`.dat` günlük belgesi:** `Sync.push` üretir. Diğer bilgisayarlarda `Sync.pull` → `apply_op` ile `T:` listesine yansır. Kendi bilgisayarında `pull` çökme kurtarmasında kullanılır.
- **`.pak` anlık görüntü:** `Sync.snapshot` üretir. `Sync.bootstrap` (`join`) tüketir.
- **`.cfg` sabitli kasa:** `publish_vault` üretir. Tüketiciler:
  - `join_from_backend`: parola ile açılır.
  - Diğer bilgisayarların `refresh_vault` adımı: yerel kasa güncellenir.
- **Durum alanları:** `Sync.status` üretir. Zincir: `mount._write_status` → `mount.status.json` → `tgdisk status` satırları.
- **İnsan adımı:** ikinci bilgisayarda `tgdisk join` çalıştırılması. README "Başka bir bilgisayardan kullanma" bölümünde ve kurulum sihirbazında (sonraki iş) anlatılır. Kullanıcıya sohbette de adım adım verilir. Komut kendi sorularıyla yönlendirir: "Kanal seçin", "TgDisk parolası".

## Bilinen sınırlar (bilerek kapsam dışı)

- Aynı boyut ve aynı değiştirme zamanına sahip iki farklı sürüm arasında rclone ön belleği eskiyi gösterebilir. Windows kaydederken zamanı değiştirdiği için pratikte ortaya çıkmaz; rastlanırsa `getlastmodified`'a sürüm katkısı eklenir.
- Kalıcı silen bilgisayar 7 gün dolmadan bir daha hiç açılmazsa parça mesajları kanalda kalır. Veri kaybı değildir, yalnızca yer kaplar.
- 24 saati aşıp "Kurtarılanlar"a alınan bir düğümün üst klasörü sonradan gelirse, bilgisayarlar arasında konumu farklı kalabilir. İçerik kaybolmaz.
