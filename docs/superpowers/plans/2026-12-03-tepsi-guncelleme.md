# Tepsi simgesi, otomatik güncelleme, sayfa kodları, toplu yükleme uyarısı: uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** TgDisk 0.3.0: Windows açılışında gelen tepsi simgesi, sorarak kendini güncelleme, Güncellemeler penceresi ve kopyalanabilir sayfa kodları, toplu yüklemede uyarı ve günlük sınır.

**Architecture:** Tepsi (`pystray`) arka plan sürücü sürecinin içinde bir iş parçacığıdır; pencereler ayrı `TgDisk-Sihirbaz.exe --pencere <ad>` süreçleridir ve sürücü süreciyle `mount.status.json` + veri klasöründeki küçük JSON dosyalarıyla konuşur. Güncelleyici GitHub `releases/latest`'i okur, `.sha256` ile doğrular, Inno kurulumunu sessiz kipte başlatır. Günlük sınır `core.Disk.put_stream` içinde sayılır, WebDAV PUT'ta uygulanır.

**Tech Stack:** Python 3.12, pystray + Pillow (yeni), pywebview 6, httpx, Starlette WebDAV, rclone 1.76, Inno Setup 6, PyInstaller 6.

**Spec:** `docs/superpowers/specs/2026-12-03-tepsi-guncelleme-design.md`

## Global Constraints

- Sürüm `0.3.0` (`tgdisk/__init__.py`, `pyproject.toml`).
- Görünür konsol yok: her alt süreç `CREATE_NO_WINDOW` (pencere süreçleri GUI exe olduğundan pencere açar ama konsol açmaz); `DETACHED_PROCESS` yok.
- Güncelleme kaynağı yalnız `https://api.github.com/repos/mehmet44yuce-png/tgdisk/releases/latest`; testler için `TGDISK_GUNCELLEME_URL` ortam değişkeni bu adresi değiştirir.
- Kurulum dosyası, aynı sürümün `TgDisk-Kurulum-<v>.exe.sha256` dosyasındaki özetle tutmadan çalıştırılmaz.
- Ayarlar: `gunluk_sinir_gb = 20`, `gunluk_sinir_dosya = 2000`, pencere son 24 saat (kayan).
- Kod kayıtları: S-0001 Başlangıç, S-0002 Kurulum kodu, S-0003 Telegram girişi, S-0004 Kanal, S-0005 Parola, S-0006 Ayarlar, S-0007 Bitti, S-0008 Kurulu bilgisayar; P-0001 Güncellemeler, P-0002 Yeni sürüm, P-0003 Toplu yükleme uyarısı, P-0004 Sürücüyü kapat onayı.
- Kullanıcıya görünen metin Türkçe ve sade; depoya, sürüm notlarına kişisel ayrıntı girmez (commit öncesi `git grep --cached` kişisel ayrıntı taraması, desen depo dışındaki yerel notlarda).
- Telegram'a görünen adlar değişmez.

## Commands

- Testler: `.venv/Scripts/python -m pytest -q -p no:cacheprovider` (çalışma ağacının kökünden; çıktı dosyaya, son satır okunur). İlk görevden önce çalıştırılıp sonucu deftere yazılır.
- Derleme: `.venv/Scripts/python packaging/build.py` → `dist/TgDisk/`, `dist/TgDisk-Kurulum-0.3.0.exe`, `.sha256`, `guncellemeler.json`.

## Review Focus

1. **Bozuk ya da yarım indirme** → kurulum çalıştırılmaz, dosya silinir, pencere "İndirilen dosya bozuk" der. Test gerçekten bozuk bayt sunar (MockTransport bir bayt değiştirir).
2. **Ağ yokken denetleme** → hata yutulur, tepsi ve sürücü çalışır, 6 saat sonra yeniden dener. Test bağlantı hatası fırlatan transport kullanır.
3. **Sınır dolu iken yeni dosya** → dosya kaybolmaz; pencere açılınca (saat ileri alınınca) yüklenir ve okunur. Test sahte saatle kullanımı sınıra getirir, PUT'u gönderir, saati 24 saat ilerletir.
4. **Sürücü hiç açılamıyor (hatırlanan parola yok / WinFsp yok)** → tepsi yine gelir, Durum satırı nedeni söyler, çift tık sihirbazı açar. Test hatırlanan anahtar olmadan arka plan başlatır ve tepsi durumunu okur.
5. **Aynı pencere iki kez istenir** → ikinci süreç var olanı öne getirip çıkar. Test aynı adlı muteksi iki kez alır (ikincisi "zaten var" döner).
6. **Sürüm karşılaştırması** `0.10.0 > 0.9.0`, `v` önekli etiket, ön sürüm etiketi reddi.

## Kontrol kapsamı (spec'teki her görünür öğe → görev)

| Öğe | Görev |
|---|---|
| Tepsi simgesi + 4 durum (normal, güncelleme, uyarı, hata) + ipucu | 6 |
| Menü: Güncelleme var · Toplu yükleme satırı · T: sürücüsünü aç · Durum · Güncellemeler (N yeni) · Ayarlar · Sürücüyü kapat | 6 |
| Çift tık davranışı | 6 |
| Balonlar: güncelleme bulundu / tamamlandı / toplu yükleme / açılamadı | 6 |
| P-0001 Güncellemeler (arama, tür çipleri, sürüm listesi, kartlar, kod çipi, Tümünü okundu, Kapat) | 4 |
| P-0002 Yeni sürüm (notlar, Şimdi güncelle, Sonra, ilerleme metni, bozuk dosya hatası) | 4 (+5 mantık) |
| P-0003 Toplu yükleme (miktar, tahmini süre, boş yer, iki düğme) | 4 (+3 mantık) |
| P-0004 Kapat onayı (bekleyen miktar, yeniden açma bilgisi) | 4 |
| Sihirbaz şeridinde sürüm + Güncellemeler bağlantısı, her sayfada kod çipi | 2 |
| Başlat menüsü "TgDisk" kısayolu | 7 |
| `tgdisk put -r` uyarısı + `--evet` | 3 |

---

### Task 1: rclone davranışı denemesi (kapı)

**Files:**
- Create: `scripts/rclone_deneme.py` (yerel arka uçlu geçici kasa, Q: sürücüsü; scratch değil, tekrarlanabilir olsun diye depoda)

**Produces:** Defterde iki satır: `Gate-a: <tuttu|tutmadı>` (PUT 503 + `Retry-After` döndüğünde rclone yeniden deniyor ve vazgeçmiyor mu), `Gate-b: <tuttu|tutmadı>` (ön bellekte bekleyen yükleme, rclone kapat-aç sonrası yükleniyor mu). Görev 3 ve 6 bu satırları okur.

- [ ] Betik: `--home <geçici>` ile `init --backend local`, sürücü harfi `Q:`, WebDAV'a deneme bayrağı (`TGDISK_DENEME_PUT_503=<n>`: ilk n PUT'a 503 döndür) ile `mount`; 3 küçük dosya kopyala; `rclone.log` ve dizin üzerinden (a) 503 sonrası yüklenip yüklenmediğini, (b) `mount.stop` ile kapatmayı yükleme sürerken zorla (`core/quit`) yapıp yeniden açınca dosyanın yüklendiğini ölç.
- [ ] Çalıştır, sonucu deftere yaz. (a) tutmazsa Görev 3 PUT'u bekletme yoluna geçer; (b) tutmazsa Görev 6 kapatmada eski "hepsini bekle" davranışını korur ve P-0004 süre gösterir.
- [ ] Commit: `test: rclone erteleme ve yeniden açılış denemesi`

### Task 2: Sürüm kaydı, kod kaydı, sihirbazda kod çipleri

**Files:**
- Create: `tgdisk/surumler.py`, `tgdisk/gui/assets/guncellemeler.json`, `tgdisk/gui/assets/kodlar.json`, `tests/test_surumler.py`
- Modify: `tgdisk/gui/assets/index.html`, `app.js`, `style.css`, `tgdisk/gui/wizard.py`, `tests/test_wizard_ui.py`

**Interfaces (Produces):**
- `surumler.parse_version(s: str) -> tuple[int, int, int]` (`"v0.3.0"` kabul; ön sürüm/bozuk → `ValueError`)
- `surumler.load_changelog(path=None) -> list[dict]` (yeniden eskiye; doğrular)
- `surumler.validate_changelog(data, codes: set[str]) -> list[str]` (hata listesi; boşsa geçerli)
- `surumler.load_codes() -> dict[str, str]` (kod → ad)
- `surumler.unread(home: Path, changelog) -> list[str]`, `surumler.mark_read(home, versions)` (`okunan-surumler.json`; dosya yoksa yalnız güncel sürüm okunmamış sayılır)
- `Wizard.copy_text(text) -> dict`, `Wizard.open_window(name) -> dict` (P-0001 açar; Görev 4'ün `launch_window`'unu çağırır)

- [ ] Testler: tür kümesi, metin ≥15, kod kayıtlı olmalı, sürümler sıralı ve tekil, `__version__` için kayıt var, `kodlar.json` tekil ve biçim `^[SP]-\d{4}$`, `index.html`'deki her `data-page` bir `data-kod` taşır ve kayıtta adı eşleşir, kurulu panel `data-kod="S-0008"`, `0.10.0 > 0.9.0`.
- [ ] RED'i gör; uygula; `guncellemeler.json`'a 0.1.0, 0.2.0, 0.3.0 kayıtlarını kullanıcı dilinde yaz.
- [ ] Kod çipi: `<button class="kod" data-kod>` sağ üst; tıkla → `api().copy_text(kod)` → 1,5 sn "Kopyalandı". Panoya yazma Python'da (Windows pano API, ctypes; Windows dışında `ok:false`).
- [ ] Şeritte `TgDisk 0.3.0 · Güncellemeler` bağlantısı → `api().open_window("guncellemeler")`.
- [ ] Testler yeşil, commit: `feat(gui): sürüm kaydı, sayfa kodları ve kopyalanan kod çipleri`

### Task 3: Yükleme kaydı, günlük sınır, toplu yükleme durumu, komut satırı uyarısı

**Files:**
- Create: `tgdisk/limit.py`, `tests/test_limit.py`
- Modify: `tgdisk/index.py` (tablo `upload_log(ts REAL, bytes INTEGER, files INTEGER)` + `record_upload`, `usage_since(ts) -> tuple[int, int]`), `tgdisk/core.py` (`put_stream` başarıyla bitince `record_upload`), `tgdisk/config.py` (`gunluk_sinir_gb`, `gunluk_sinir_dosya`), `tgdisk/webdav.py` (PUT kapısı), `tgdisk/cli.py` (`put -r` uyarısı, `--evet`), `tests/test_webdav.py`, `tests/test_cli.py`

**Interfaces (Produces):**
- `limit.Limiter(index, cfg, home, clock=time.time)`:
  - `usage() -> Usage(bytes, files)` (son 24 saat)
  - `set_queue(bytes: int, files: int)` (sürücü izleyicisi rclone'dan besler)
  - `state() -> dict` `{"mod": "normal"|"guvenli"|"risk", "bugun_gb", "sinir_gb", "bekleyen_gb", "bekleyen_dosya", "tahmini_gun", "bos_yer_gb", "uyari": bool}`
  - `allow(size: int) -> float` (0 = şimdi yükle; >0 = bu kadar saniye sonra yeniden dene)
  - `choose(mod: "guvenli"|"risk")` (P-0003 düğmeleri; `toplu.json`'a yazılır; "risk" kuyruk boşalınca ya da 24 saat dolunca biter)
  - `uyari` true olduğunda ilk kez: `toplu.json`'da `"soruldu": ts` (pencere bir kez kendiliğinden açılsın)
- `webdav`: `allow(size) > 0` ise Gate-a tuttuysa `503` + `Retry-After: <sn>` (spool'dan önce, gövde okunmadan); tutmadıysa `asyncio.sleep` ile en çok 5 dk'lık adımlarla bekle (toplam < rclone `--timeout 6h`).
- `cli`: `put -r` toplam bayt/dosya + son 24 saat > sınır → uyarı metni + `Devam edilsin mi? [e/H]`; `--evet` atlar; sınır uygulanmaz.

- [ ] Testler (sahte saat): kayıt kalıcı (yeniden açılan dizin aynı toplamı verir), 24 saat kayar, uyarı tam sınırda açılır, `risk` 24 saatte ve kuyruk boşalınca biter, `allow` sınırda >0 ve pencere açılınca 0, WebDAV'da sınır dolu iken PUT ertelenir ve saat ilerleyince aynı dosya yüklenip okunur (Review Focus 3), komut satırı uyarısı ve `--evet`, komut satırı yüklemesi sayılır.
- [ ] RED → uygula → yeşil; commit: `feat: günlük yükleme sınırı ve toplu yükleme uyarısı`

### Task 4: Pencereler (P-0001..P-0004) ve tek örnek

**Files:**
- Create: `tgdisk/gui/windows.py`, `tgdisk/gui/assets/pencere.html`, `pencere.js` (dört pencere tek sayfada, `?ad=` ile), `tests/test_windows.py`
- Modify: `tgdisk/gui/__main__.py` (`--pencere`, `--baslat`), `tgdisk/gui/platform.py`

**Interfaces (Produces):**
- `windows.launch_window(name: str, home: Path) -> None` (sürücü süreci ve sihirbaz çağırır; paketlenmişte `TgDisk-Sihirbaz.exe --pencere name`, geliştirmede `python -m tgdisk.gui --pencere name`; `CREATE_NO_WINDOW`, iş nesnesi dışı)
- `windows.single_instance(name) -> bool` (adlı muteks `TgDisk-pencere-<ad>`; var ise false ve var olan pencereyi `FindWindow` ile öne getirir)
- `windows.WindowApi(paths, name, updater, limiter_state_reader)`: `state()`, `changelog()`, `mark_read(versions)`, `copy_text(text)`, `update_now()`, `later()`, `choose(mod)`, `stop_drive()`, `close_window()`
- Pencere ↔ sürücü: P-0003 `choose` → `toplu.json`; P-0004 `stop_drive` → mevcut `mount.stop`; P-0002 `later` → `guncelleme.json` `{"sonra": surum}` (sürücü süreci bellek yerine bunu okur, süreç yeniden başlarken siler).
- `--baslat`: `cmd_start` mantığını pencere açmadan çalıştırır (Başlat menüsü kısayolu; konsol yok).

- [ ] Testler: dört pencerenin her öğesi `pencere.html`'de (kontrol kapsamı tablosu), her `WindowApi` genel yöntemi `pencere.js`'de çağrılıyor ve tersine, muteks iki kez alınınca ikincisi false (Review Focus 5), `launch_window` komut satırı paketli/geliştirme, `--baslat` hatırlanan anahtar yokken sihirbazı açar.
- [ ] Görsel: başsız Edge ekran görüntüsü her pencere için, okunur (ana düğmeler görünür alanda).
- [ ] Commit: `feat(gui): güncellemeler, yeni sürüm, toplu yükleme ve kapatma pencereleri`

### Task 5: Güncelleyici

**Files:**
- Create: `tgdisk/updater.py`, `tests/test_updater.py`

**Interfaces (Produces):**
- `updater.Release(version: str, exe_url, sha_url, notes_url)`
- `updater.check(current: str, client: httpx.Client | None = None) -> Release | None` (yeni değilse/ön sürümse None; ağ hatası → None + günlük)
- `updater.download(rel, dest_dir, client=None, progress=None) -> Path` (özet tutmazsa dosyayı siler, `UpdateError("İndirilen dosya bozuk, yeniden deneyin.")`)
- `updater.run_installer(path: Path) -> None` (`/SILENT /SUPPRESSMSGBOXES /NORESTART`, iş nesnesi dışı)
- `updater.is_packaged() -> bool` (`sys.frozen`)
- `updater.fetch_notes(rel, client=None) -> list[dict]` (yalnız yeni sürümün kaydı)

- [ ] Testler (`httpx.MockTransport`): yeni sürüm bulunur, aynı/eski → None, ön sürüm → None, varlık eksik → None, ağ hatası → None (Review Focus 2), bozuk bayt → `UpdateError` ve dosya yok (Review Focus 1), doğru özet → dosya var, `TGDISK_GUNCELLEME_URL` saygı görür.
- [ ] Commit: `feat: GitHub sürümlerinden doğrulanmış güncelleme`

### Task 6: Tepsi simgesi ve sürücü sürecine bağlama

**Files:**
- Create: `tgdisk/tray.py`, `tests/test_tray.py`
- Modify: `tgdisk/cli.py` (`_mount_background`: tepsiyi `App.open`'dan önce başlat, hata durumlarını tepsiye bildir), `tgdisk/mount.py` (`_watch`: `Limiter.set_queue` beslemesi, tepsi durumu, 6 saatlik denetleme; `_drain`: Gate-b tuttuysa yalnız o an yüklenen dosyayı bekler), `pyproject.toml` (`pystray>=0.19`, `Pillow>=10` → `gui` ekstrası ve paket)

**Interfaces (Produces):**
- `tray.TrayState` (dataclass: `drive`, `running`, `error`, `pending`, `sync`, `update: Release|None`, `packaged`, `limit: dict`, `unread: int`)
- `tray.menu_items(state) -> list[tuple[str, str|None, bool]]` (metin, eylem adı, etkin) — saf, test edilir
- `tray.icon_kind(state) -> "normal"|"guncelleme"|"uyari"|"hata"`
- `tray.Tray(paths, on_action)` : `start()`, `update(state)`, `notify(text)`, `stop()`
- Eylemler: `guncelle` → P-0002, `toplu` → P-0003, `ac` → Gezgin T:, `guncellemeler` → P-0001, `ayarlar` → sihirbaz, `kapat` → P-0004.
- Açılışta: güncelleme bulunursa ve `guncelleme.json` "sonra" değilse P-0002 kendiliğinden; 6 saatlik denetleme yalnız işaret + bir kez balon. "Son görülen sürüm" (`son-surum.txt`) farklıysa "X sürümüne güncellendi" balonu.

- [ ] Testler: her spec menü satırının hangi durumda görünür olduğu (kontrol kapsamı), simge türleri, hatırlanan anahtar yokken arka plan başlatınca tepsi durumunda `error` dolu (Review Focus 4, sahte `Tray`), açılışta güncelleme varsa P-0002 bir kez istenir, "sonra" iken istenmez, sürüm değişince balon.
- [ ] Gerçek simge: geliştirme kurulumunda `mount --background` ile açılıp ekran görüntüsünde simge ve menü görülür; kapanınca simge kalmaz.
- [ ] Commit: `feat: tepsi simgesi`

### Task 7: Paketleme ve yayın

**Files:**
- Modify: `packaging/tgdisk.spec` (pystray, PIL gizli içe aktarımları; `TgDisk-Sihirbaz` için de), `packaging/build.py` (`.sha256` ve `guncellemeler.json` → `dist/`; öz sınamaya `--pencere guncellemeler --smoke`), `packaging/tgdisk.iss` (Başlat menüsü "TgDisk" → `TgDisk-Sihirbaz.exe --baslat`; `CloseApplications=yes` + `/SILENT` altında açık pencereleri kapatma; `AppVersion` 0.3.0), `tgdisk/__init__.py`, `pyproject.toml` (0.3.0), `README.md` (güncelleme, tepsi, günlük sınır, imzasız dağıtım sınırı), `tests/test_packaging.py`
- Create: `packaging/publish.py` (`gh release create v<v>` üç varlıkla; önce sürüm/kayıt/etiket denetimi; kuru çalıştırma `--dry-run`)

- [ ] Testler: iss'de kısayol ve CloseApplications, build'in üç çıktı yazdığı (sahte ISCC ile mevcut test kalıbı), publish'in sürüm uyuşmazlığında reddettiği, `--dry-run` komutu.
- [ ] Commit: `build: 0.3.0 paketleme, sürüm varlıkları ve yayın betiği`

### Task 8: Uçtan uca güncelleme denemesi ve yayın

- [ ] Derle (0.3.0). Aynı kodu `AppVersion=0.3.1` ile ikinci kez derle (`build.py --version 0.3.1`, yalnız deneme için; `__version__` geçersiz kılma ortam değişkeniyle).
- [ ] Yerel HTTP sunucusu: `releases/latest` benzeri JSON + 0.3.1 varlıkları; `TGDISK_GUNCELLEME_URL` ile.
- [ ] 0.3.0'ı sessiz kur; P-0002'yi `--pencere yeni-surum` ile aç, `update_now` çağır (pencere API'si üzerinden); kurulu sürümün 0.3.1 olduğunu (`tgdisk.exe --version`) ve geliştirme T:'nin etkilenmediğini (süreç başlangıç zamanları, Run kaydı) doğrula; kaldır.
- [ ] Tam test takımı + kişisel ayrıntı taraması + paket taraması (önceki yayındaki tarayıcı) → yeşil.
- [ ] Son inceleme (bağımsız gözden geçirici), düzeltmeler, birleştirme, `packaging/publish.py` ile `v0.3.0` yayını, indirilen varlığın özeti doğrulanır.
