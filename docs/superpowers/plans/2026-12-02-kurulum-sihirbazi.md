# Kurulum programı ve katılma sihirbazı — uygulama planı

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** İkinci bir Windows bilgisayara TgDisk'i komut yazmadan kuran `TgDisk-Kurulum-<sürüm>.exe` ve kurulum sonrası açılan pencereli katılma sihirbazı.

**Architecture:** Katılma adımları `cli.cmd_join`'dan çağrılabilir fonksiyonlara (`tgdisk/joinflow.py`) ayrılır; CLI ve sihirbaz aynı kodu kullanır. Sihirbaz pywebview penceresidir (HTML/CSS/JS + Python `js_api`), Telegram/ağ işleri arka plandaki tek bir asyncio döngüsünde koşar. PyInstaller iki exe'yi (`TgDisk-Sihirbaz.exe` pencereli, `tgdisk.exe` konsol) tek klasöre paketler; Inno Setup bunu kullanıcı başına kurulum programına çevirir, WinFsp ve WebView2'yi gerekirse kurulumda indirir.

**Tech Stack:** Python 3.12, Telethon, pywebview (Edge WebView2), qrcode (SVG), PyInstaller 6, Inno Setup 6, pytest + pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-12-02-kurulum-sihirbazi-design.md`

## Global Constraints

- Yalnız Windows 10/11 x64. Kurulum yolu `%LOCALAPPDATA%\Programs\TgDisk\`, veri klasörü değişmez (`%LOCALAPPDATA%\TgDisk`, `default_home()`).
- Exe adları: `TgDisk-Sihirbaz.exe` (pencereli), `tgdisk.exe` (konsol). Kurulum dosyası: `TgDisk-Kurulum-<sürüm>.exe`. Sürüm bu işte `0.2.0` (`tgdisk/__init__.py` ve `pyproject.toml`).
- Görünür konsol penceresi açan hiçbir başlatıcı yok: arka plan sürücüsü yalnız `wscript.exe //B //Nologo <vbs>` + VBS içinde `sh.Run(..., 0, True)`; Python'dan alt süreç `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`; `DETACHED_PROCESS` yok; Inno'da `Exec(..., SW_HIDE, ...)`.
- API hash, parola, kurtarma anahtarı, telefon, Telegram kodu, QR içeriği, kurulum kodu hiçbir günlüğe, dosyaya (config.json'daki API ID/hash bugünkü davranış hariç) ya da hata mesajına yazılmaz.
- QR yerelde çizilir (`qrcode`), dış servis yok.
- Telegram'da görünen adlar nötr kalır (`DEVICE_MODEL="PC"`, `APP_VERSION="1.0"`); yeni bir ad eklenmez.
- Zaten kurulu bilgisayarda (vault.json ya da index.db varsa) katılma yapılmaz.
- Parola sihirbazla kurulan bilgisayarda her zaman hatırlanır (DPAPI); tek seçenek "T: Windows açılışında gelsin" (varsayılan açık), yalnız varsayılan veri klasöründe.
- Otomatik başlatma kaydı yalnız bu kurulumun `tgdisk.exe`'sini gösteriyorsa ya da hiç yoksa yazılır; başka bir programı gösteriyorsa dokunulmaz.
- WinFsp pakete gömülmez; kurulumda resmi GitHub sürümünden sabit sürüm + SHA-256 ile indirilir. rclone pakete gömülür, yanına `rclone-LICENSE.txt`.
- Depo herkese açık: `dist/`, `build/`, indirilen ikili dosyalar git dışı; kodda/belgede/commit'te kişisel ayrıntı yok. Commit öncesi kişisel ayrıntı taraması (desen depo dışındaki yerel notlarda) boş çıkmalı.
- Kullanıcıya görünen her metin Türkçe ve sade.

## Commands

- Testler (worktree kökünden; `.venv` ana checkout'ta): `<ana checkout>/.venv/Scripts/python -m pytest -q -p no:cacheprovider`
  (cwd sys.path'te önde olduğundan worktree kodu sınanır; yürütme başında bir kez koşulup
  sonucu deftere yazılır.)
- Odak test: aynı komut + `tests/<dosya>::<test>`.
- Derleme (Task 7'den sonra): `<ana checkout>/.venv/Scripts/python packaging/build.py`

## Review Focus

1. Kurulum kodu e-posta/WhatsApp'tan boşluk, satır sonu, tırnak ya da `<>` ile yapıştırılır → kabul edilmeli (Task 1 testi).
2. Kullanıcı sihirbazı girişten sonra, paroladan önce kapatır → bir sonraki açılış temiz başlamalı: vault/index/session yok (Task 4 testi).
3. Kullanıcı Windows kullanıcı adında Türkçe ya da cp1254 dışı karakter (ör. `İ`, `ğ`, `ő`) → otomatik başlatma VBS'i çalışan bir yol içermeli (Task 3 testi: VBS UTF-16 BOM ile yazılır, yol bozulmaz).
4. QR süresi dolar ya da başka bir hesapla okutulur (kanal yok) → sade mesaj, yeniden deneme (Task 4 testi).
5. WinFsp yok ya da yönetici izni reddedildi → sihirbaz uyarı + "WinFsp'i kur" düğmesi, katılma yine tamamlanır, bitişte "T: açılamadı: WinFsp eksik" (Task 4 testi).

## Consumer zinciri

- `tgdisk kurulum-kodu` → ekranda kod + "diğer bilgisayardaki TgDisk Kurulum Sihirbazı'nda 'Kurulum kodu' kutusuna yapıştırın" yazısı (insan adımı ekranda söylenir) → sihirbaz `parse_code` → `Config.api_id/api_hash` + kanal listesinde önceden seçili kanal.
- Sihirbaz bitişi → `vault.json`, `index.db`, `config.json`, `session.enc`, `master.dpapi`, `tgdisk-mount.vbs` + HKCU Run → `tgdisk.exe mount --background` (Windows açılışı ve `tgdisk.exe start`) → `T:`.
- Kurulum programı → program klasörü → kasa yoksa bitişte sihirbaz açılır (Inno `[Run]` postinstall); Başlat menüsü "TgDisk Kurulum Sihirbazı" sonradan yeniden açmak için.
- Kurulum programının güncelleme yolu → `tgdisk.exe status --quiet` (çıkış kodu) → `tgdisk.exe stop` → dosyalar → açıktıysa `tgdisk.exe start`.

---

### Task 1: Kurulum kodu

**Files:**
- Create: `tgdisk/setupcode.py`
- Modify: `tgdisk/cli.py` (yeni komut `kurulum-kodu`)
- Test: `tests/test_setupcode.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) SetupCode(api_id: int, api_hash: str, channel_id: int | None)`
  - `class SetupCodeError(ValueError)` — mesajı kullanıcıya gösterilebilir Türkçe metin.
  - `make_code(api_id: int, api_hash: str, channel_id: int | None) -> str`
  - `parse_code(text: str) -> SetupCode`
  - `validate_api(api_id: str, api_hash: str) -> tuple[int, str]` (SetupCodeError; `cli._ask_api` de bunu kullanır)
  - CLI: `tgdisk kurulum-kodu` → `cmd_setup_code(args, paths)`

Biçim: `"TGD1-" + base64url(json.dumps({"i": api_id, "h": api_hash, "c": channel_id}, separators=(",", ":")), padding'siz) + "-" + sha256(payload_bytes).hexdigest()[:8]`. `parse_code` önce tüm boşlukları, satır sonlarını ve `"'<>` karakterlerini atar; önek `TGD1-` değilse, sağlama tutmazsa ya da alanlar geçersizse `SetupCodeError("Kurulum kodu eksik ya da hatalı kopyalanmış. Asıl bilgisayarda 'tgdisk kurulum-kodu' ile yeniden alın.")`.

- [ ] **Step 1: Testleri yaz** (`tests/test_setupcode.py`)

```python
def test_roundtrip():
    c = make_code(1234567, "a" * 32, -100123)
    assert c.startswith("TGD1-")
    assert parse_code(c) == SetupCode(1234567, "a" * 32, -100123)

def test_pasted_with_noise_is_accepted():
    c = make_code(42, "0123456789abcdef" * 2, None)
    noisy = f'  "{c[:10]}\n {c[10:25]}\r\n{c[25:]}" > '
    assert parse_code(noisy).api_id == 42

@pytest.mark.parametrize("bad", ["", "TGD2-abc-00000000", "merhaba"])
def test_garbage_rejected(bad):
    with pytest.raises(SetupCodeError):
        parse_code(bad)

def test_one_changed_char_is_caught():
    c = make_code(42, "b" * 32, None)
    i = 8
    flipped = c[:i] + ("A" if c[i] != "A" else "B") + c[i + 1:]
    with pytest.raises(SetupCodeError):
        parse_code(flipped)

def test_validate_api():
    assert validate_api(" 123 ", "AB" * 16) == (123, "ab" * 16)
    for bad in [("12a", "a" * 32), ("123", "a" * 31), ("123", "g" * 32)]:
        with pytest.raises(SetupCodeError):
            validate_api(*bad)

def test_cli_prints_code_and_writes_nothing(tmp_path, capsys):
    save_config(Paths(tmp_path), Config(api_id=7, api_hash="c" * 32, channel_id=-1005))
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    cli.main(["--home", str(tmp_path), "kurulum-kodu"])
    out = capsys.readouterr().out
    code = next(w for w in out.split() if w.startswith("TGD1-"))
    assert parse_code(code) == SetupCode(7, "c" * 32, -1005)
    assert "Kurulum kodu" in out and "yapıştırın" in out and "hesabınıza" in out
    after = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    assert after == before                       # hiçbir dosya yazılmadı/değişmedi
```

- [ ] **Step 2: Koş, kırmızı gör.** Expected: `ModuleNotFoundError: tgdisk.setupcode`.
- [ ] **Step 3: `tgdisk/setupcode.py`'yi ve `cmd_setup_code`'u yaz.** `cmd_setup_code` yalnız `load_config` okur (dizin/App açmaz; `T:` açıkken çalışır). Çıktı: kod satırı, altında "Bu kodu diğer bilgisayardaki TgDisk Kurulum Sihirbazı'nda 'Kurulum kodu' kutusuna yapıştırın." ve "Kod API bilgilerinizi içerir; hesabınıza ve dosyalarınıza erişim vermez. Yalnız kendinize gönderin, kurulumdan sonra silin." `backend != "telegram"` ise `AppError`. `cli._ask_api` doğrulamayı `validate_api`'ye devreder (mesajlar aynı kalır).
- [ ] **Step 4: Koş, yeşil gör; tüm takım yeşil.**
- [ ] **Step 5: Commit** — `feat(cli): tgdisk kurulum-kodu`

### Task 2: Katılma adımlarını paylaşılan fonksiyonlara ayırma

**Files:**
- Create: `tgdisk/joinflow.py`
- Modify: `tgdisk/cli.py` (`cmd_join` bunları kullanır; `join_from_backend` buraya taşınır, `cli` aynı adı yeniden dışa verir — mevcut testler `cli.join_from_backend`'i çağırıyor)
- Modify: `tgdisk/backends/telegram.py` (`login_qr` ve `login_interactive` geri çağırmaları eşzamansız da kabul eder)
- Test: `tests/test_joinflow.py`; mevcut `tests/test_join.py`, `tests/test_sync_fixes.py::test_join_with_custom_home_does_not_touch_autostart` değişmeden geçmeli.

**Interfaces:**
- Consumes: Task 1 `validate_api`.
- Produces (`tgdisk/joinflow.py`):
  - `check_fresh(paths: Paths) -> None` — vault ya da index varsa `AppError("Bu bilgisayarda TgDisk zaten kurulu: …")` (bugünkü metin).
  - `async join_from_backend(paths, cfg, backend, unlock) -> bytes` — taşınan fonksiyon, davranış aynı.
  - `@dataclass Channel(id: int, access_hash: int, title: str)`
  - `async list_channels(tg) -> list[Channel]`
  - `preferred_index(channels: list[Channel], channel_id: int | None) -> int | None`
  - `use_channel(cfg: Config, tg, ch: Channel) -> None` — cfg ve backend'e kanalı yazar (bugünkü 3 satır).
  - `finish_join(paths: Paths, master: bytes, session: str | None, *, remember: bool, autostart: bool, start_now: bool) -> FinishResult`
  - `@dataclass FinishResult(remembered: bool, autostart: str, started: bool)` — `autostart` ∈ `{"on", "skipped-home", "skipped-foreign", "off"}`.
- `cmd_join`'ın bugün okuduğu her değer bir parametreye karşılık gelir: `args.backend`, `args.store`, `args.recovery` (unlock seçimi), `cfg` API alanları, oturum dizgesi (`tg.client.session.save()`), kanal (`Channel`), `unlock` çağrılabiliri, hatırla kararı, otomatik başlat kararı, `sys.platform`, `paths.home` vs `default_home()`. Yeni bir "torba" sözlük yok.
- `login_qr(show_url, password, timeout)` ve `login_interactive(phone, code, password)`: geri çağırmanın dönüşü awaitable ise beklenir (`inspect.isawaitable`).

- [ ] **Step 1: Testleri yaz** (`tests/test_joinflow.py`): `check_fresh` (boş klasör geçer; vault varsa, index varsa `AppError` ve metinde "zaten kurulu"); `preferred_index` (eşleşen id → index; yoksa ve tek kanal → 0; yoksa ve çok kanal → None); `finish_join` yerel arka uçla katılmış bir klasörde: `remember=True` → `master.dpapi` yazıldı (`save_remembered` monkeypatch ile çağrıldığı doğrulanır), varsayılan olmayan home + `autostart=True` → `autostart == "skipped-home"` ve Run kaydına dokunulmadı (`joinflow` içindeki otomatik başlatma çağrısı monkeypatch ile sayılır, 0); `session` verilince `session.enc` yazıldı ve `load_session` ile aynı dizge çıkıyor; `login_interactive` eşzamansız `code` geri çağırmasını bekliyor (Telethon `client.start` sahte istemciyle).
- [ ] **Step 2: Koş, kırmızı gör.**
- [ ] **Step 3: `joinflow.py`'yi yaz, `cmd_join`'ı ona geçir, `telegram.py` geri çağırmalarını awaitable-uyumlu yap.** `finish_join`'daki otomatik başlatma Task 3'ün `enable_autostart(paths, start_now)` fonksiyonunu çağırır; Task 3 gelene kadar `cli.cmd_autostart` üzerinden (Task 3 bunu değiştirir).
- [ ] **Step 4: Yeni testler + `tests/test_join.py` + tüm takım yeşil.**
- [ ] **Step 5: Commit** — `refactor(join): katılma adımları joinflow'a`

### Task 3: Paketlenmiş çalışma, `start`, `status --quiet`, Unicode güvenli VBS

**Files:**
- Create: `tgdisk/autostart.py` (`cli.cmd_autostart` gövdesi buraya)
- Modify: `tgdisk/mount.py` (`autostart_vbs`, `find_rclone`), `tgdisk/cli.py` (`start` komutu, `status --quiet`, `cmd_autostart` ince sarmalayıcı), `tgdisk/joinflow.py` (`enable_autostart` kullanır)
- Test: `tests/test_autostart.py`, `tests/test_mount.py` (mevcut VBS testi güncellenir)

**Interfaces:**
- Produces:
  - `mount.launch_command(executable: str, frozen: bool) -> str` — paketliyken `'"<exe klasörü>\\tgdisk.exe" mount --background'` (çalışan exe sihirbaz olsa da), değilse bugünkü `'"<python.exe>" -m tgdisk mount --background'` (pythonw → python dönüşümü korunur).
  - `mount.autostart_vbs(command: str) -> str` — VBS metni; içinde `sh.Run("<command, iç tırnaklar ikilenmiş>", 0, True)` ve `WScript.Quit rc`.
  - `autostart.write_vbs(path: Path, text: str) -> None` — UTF-16 LE + BOM.
  - `autostart.current_target() -> str | None` — HKCU Run `TgDisk` değeri.
  - `autostart.is_ours(paths: Paths) -> bool` — kayıt yok ya da `paths.home / "tgdisk-mount.vbs"`'i gösteriyor ve VBS içindeki komut `launch_command(sys.executable, frozen)` ile aynı.
  - `autostart.enable_autostart(paths: Paths, start_now: bool) -> str` — `"on"` ya da `"skipped-foreign"` (kayıt başka programı gösteriyorsa yazmaz).
  - `autostart.disable_autostart(paths: Paths) -> None`
  - `autostart.start_background(paths: Paths) -> bool` — sürücü zaten açıksa False; değilse `<home>\tgdisk-start.vbs` yazar ve `wscript.exe //B //Nologo` ile gizli başlatır (Run kaydına dokunmaz).
  - `mount.find_rclone(explicit)` — paketliyken önce `Path(sys.executable).with_name("rclone.exe")`.
  - CLI: `tgdisk start`; `tgdisk status --quiet` çıktı yazmaz, çıkış kodu açık=0, kapalı=3.

- [ ] **Step 1: Testleri yaz.** `test_launch_command_frozen` (`C:\Program Files\X\TgDisk-Sihirbaz.exe`, frozen=True → `"C:\Program Files\X\tgdisk.exe" mount --background`); `test_launch_command_python` (pythonw → python); `test_vbs_unicode_path_survives` (komut yolunda `İğő` → `write_vbs` ile yazılan dosya UTF-16 BOM ile başlar, `utf-16` ile okununca yol birebir; cp1254 ile yazılsaydı `ő` bozulurdu — testte bunu da gösteren karşılaştırma); `test_vbs_hidden_and_waits` (mevcut testin yeni imzaya uyarlanmışı: `, 0, True)`, `WScript.Quit rc`, `.Exec` yok); `test_enable_skips_foreign_target` (`current_target` monkeypatch → başka bir vbs yolu → `"skipped-foreign"`, winreg yazımı çağrılmadı); `test_find_rclone_next_to_frozen_exe` (`sys.frozen=True`, `sys.executable` tmp klasörde, yanında `rclone.exe` → o döner); `test_status_quiet_exit_codes` (kapalı → `SystemExit(3)`, çıktı boş; açık → 0).
- [ ] **Step 2: Koş, kırmızı gör.**
- [ ] **Step 3: Uygula.** `cmd_autostart on|off` davranışı aynı kalır ama `enable_autostart/disable_autostart`'ı çağırır; `"skipped-foreign"` dönerse "Otomatik başlatma başka bir TgDisk kurulumunu gösteriyor; değiştirilmedi." yazar.
- [ ] **Step 4: Yeşil; tüm takım yeşil.**
- [ ] **Step 5: Commit** — `feat: paketlenmiş çalışma desteği, tgdisk start, Unicode güvenli VBS`

### Task 4: Sihirbaz arka ucu (Python tarafı)

**Files:**
- Create: `tgdisk/gui/__init__.py`, `tgdisk/gui/wizard.py`, `tgdisk/gui/platform.py`
- Test: `tests/test_wizard.py`

**Interfaces:**
- Consumes: Task 1 `parse_code`, `validate_api`, `SetupCodeError`; Task 2 `check_fresh`, `join_from_backend`, `list_channels`, `preferred_index`, `use_channel`, `finish_join`; Task 3 `start_background`.
- Produces:
  - `class Platform` (gerçek uygulama `platform.py`): `winfsp_installed() -> bool`, `install_winfsp() -> bool` (Inno'nun program klasörüne bıraktığı `winfsp.msi`'yi `ShellExecuteW("runas", "msiexec.exe", '/i "<yol>" /qb')` ile çalıştırıp bitmesini bekler, sonra `winfsp_installed()` döner; MSI yoksa False), `drive_ready(drive: str) -> bool`, `open_drive(drive: str) -> None`, `open_url(url: str) -> None` (yalnız `https://my.telegram.org`).
  - `class Wizard(paths: Paths, platform: Platform, backend_factory: Callable[[Config], object], loop_runner: LoopRunner | None = None)`. Tüm genel metotlar JSON-uyumlu `dict` döner, istisna fırlatmaz; hata `{"ok": False, "error": "<Türkçe mesaj>"}`. Metotlar:
    - `state() -> {"ok", "installed": bool, "winfsp": bool, "version": str}`
    - `set_code(code: str) -> {"ok", "preferred_channel": bool}` / `set_api(api_id: str, api_hash: str) -> {"ok"}`
    - `qr_start() -> {"ok", "svg": str}`; `qr_poll() -> {"ok", "status": "waiting"|"password"|"done"|"expired", "svg"?: str, "name"?: str}`
    - `phone_start(phone: str) -> {"ok", "phone": str}` (normalize edilmiş, gösterim için); `phone_code(code: str) -> {"ok", "status": "password"|"done"}`; `twofa(password: str) -> {"ok", "status": "done"}`
    - `channels() -> {"ok", "channels": [{"index": int, "title": str}], "selected": int | None}`; `choose_channel(index: int) -> {"ok"}`
    - `unlock(secret: str, recovery: bool) -> {"ok"}` — `join_from_backend` çalışır; yanlış parola `{"ok": False, "error": "Parola yanlış. Tekrar deneyin."}`, hiçbir dosya yazılmaz.
    - `finish(autostart: bool) -> {"ok", "autostart": str, "started": bool, "drive": str, "warning"?: str}` — `finish_join(remember=True, autostart=autostart and home varsayılansa, start_now=False)` + `start_background`; WinFsp yoksa `started=False`, `warning="T: açılamadı: WinFsp eksik. 'WinFsp'i kur' ile kurup yeniden deneyin."`
    - `cancel() -> {"ok"}` — Telegram oturumunu kapatır; katılma tamamlanmadıysa veri klasöründe `kurulum.log` dışında dosya bırakmaz.
    - `drive_ready() -> {"ok", "ready": bool}`, `open_drive()`, `open_url(url)`, `install_winfsp() -> {"ok", "winfsp": bool}`
  - `class LoopRunner` — arka plan iş parçacığında tek asyncio döngüsü; `run(coro, timeout: float | None) -> Any`.
  - Günlük: `<home>/kurulum.log`, satır biçimi `"%Y-%m-%d %H:%M:%S <adım> <ok|hata:<istisna sınıf adı>>"`; başka hiçbir içerik.
- Telegram geri çağırma köprüsü: `phone_start` `login_interactive`'i arka planda başlatır; `code`/`password` geri çağırmaları `asyncio.Future` bekler, `phone_code`/`twofa` o Future'ı doldurur ve bir sonraki durumu (şifre isteniyor mu, bitti mi) döner. QR: `login_qr(show_url=…, password=<Future bekleyen async>)`; `show_url` gelen URL'den `qrcode` SVG üretip son SVG'yi saklar; `qr_poll` onu döner.

- [ ] **Step 1: Testleri yaz** (`tests/test_wizard.py`; sahte Telegram arka ucu: `FakeTg` — `login_interactive`/`login_qr` verilen geri çağırmaları çağırır ve doğru kod `"12345"`, 2FA `"iki-adim"` bekler; `owned_channels` sabit liste; `pinned/download/latest_doc/list_after` bir `LocalBackend`'e devreder; `client.session.save()` sabit dizge; sahte `Platform` sayaçlarla):
  - `test_full_flow_with_phone` — `set_code(make_code(...))` → `phone_start("05321234567")` (`phone == "+905321234567"`) → `phone_code("12345")` → `status == "password"` → `twofa("iki-adim")` → `channels()` `selected` koddaki kanal → `unlock("parola")` → `finish(True)`; sonra `vault.json`, `index.db`, `session.enc` var, `platform.started == 1`.
  - `test_qr_flow_returns_svg_then_done` — `qr_start()["svg"].startswith("<svg")` ya da `"<?xml"`; `qr_poll()` sonunda `"done"`.
  - `test_qr_expired_message` — sahte `login_qr` `BackendError("QR ile giriş zaman aşımına uğradı")` → `qr_poll()["status"] == "expired"`.
  - `test_no_channels` — `owned_channels` boş → `channels()["ok"] is False`, hata "Bu hesapta TgDisk kanalı yok" içerir.
  - `test_wrong_password_writes_nothing` — `unlock("yanlis")` → ok False, metin "Parola yanlış"; `vault.json`/`index.db` yok; ikinci deneme doğru parolayla geçer.
  - `test_cancel_before_unlock_leaves_clean_home` — girişten sonra `cancel()` → home'da yalnız `kurulum.log` (ve boş `tmp/`); yeni `Wizard(...).state()["installed"] is False`.
  - `test_already_installed` — vault varken `state()["installed"] is True`, `set_code` ok False "zaten kurulu".
  - `test_winfsp_missing_finish_warns` — `platform.winfsp_installed()` False → `finish(True)["started"] is False` ve `warning` "WinFsp eksik" içerir; katılma dosyaları yine yazıldı.
  - `test_log_never_contains_secrets` — tüm akışı gizli değerlerle (`api_hash`, kurulum kodu, telefon, `"12345"`, `"iki-adim"`, `"parola"`) koş; `kurulum.log` metninde hiçbiri yok. **Pozitif kontrol:** aynı testte günlükte adım adları (`set_code`, `unlock`, `finish`) var (kanal gerçekten okunuyor). **Mutasyon adımı (Step 4b):** `Wizard._log`'a geçici olarak bir gizli değeri yazdır, testin kırmızı olduğunu gör, geri al (`cmp` ile dosyanın eski hâliyle aynı olduğunu doğrula), deftere `RED (mutation) → GREEN` yaz.
- [ ] **Step 2: Koş, kırmızı gör.**
- [ ] **Step 3: `wizard.py`, `platform.py`'yi yaz.** `qrcode` ve `pywebview` bağımlılığı: `pyproject.toml` `[project.optional-dependencies] gui = ["pywebview>=5", "qrcode>=7.4"]`, `build = ["pyinstaller>=6.10"]`; venv'e `pip install -e .[dev,gui,build]`.
- [ ] **Step 4: Yeşil; tüm takım yeşil.** **4b:** yukarıdaki mutasyon.
- [ ] **Step 5: Commit** — `feat(gui): katılma sihirbazı arka ucu`

### Task 5: Sihirbaz arayüzü ve giriş noktası

**Files:**
- Create: `tgdisk/gui/assets/index.html`, `tgdisk/gui/assets/style.css`, `tgdisk/gui/assets/app.js`, `tgdisk/gui/assets/tgdisk.ico`, `tgdisk/gui/__main__.py`
- Modify: `pyproject.toml` (`[tool.setuptools.package-data] tgdisk = ["gui/assets/*"]`, `[project.gui-scripts] tgdisk-sihirbaz = "tgdisk.gui.__main__:main"`)
- Test: `tests/test_wizard_ui.py`

**Interfaces:**
- Consumes: Task 4 `Wizard` metotları (adlarıyla), `Platform`.
- Produces: `tgdisk.gui.__main__.main(argv: list[str] | None = None) -> None` — `--home` (geliştirme/deneme; verilirse otomatik başlatma seçeneği gizli ve kapalı) ; pencere başlığı "TgDisk Kurulum Sihirbazı", 560×640, yeniden boyutlanmaz.

Sayfalar spec "Sihirbaz sayfaları" bölümündeki sırayla (Başlangıç, Kurulum kodu, Telegram girişi, Kanal, Parola, Kurulum, Bitti). Başlangıç sayfası SmartScreen değil, "ayrı Telegram hesabı kullanın; önemli dosyaların başka bir kopyasını tutun" uyarısını taşır. QR sayfası: SVG + "Telefonunuzda Telegram → Ayarlar → Cihazlar → Masaüstü cihazı bağla ile okutun" (insan adımı ekranda), 1,5 sn'de bir `qr_poll`. Bitti sayfası: `started` ise `drive_ready` 2 sn'de bir, hazır olunca "T: hazır" + "Gezgin'de aç"; `warning` varsa onu gösterir.

- [ ] **Step 1: Testleri yaz.** `test_js_calls_only_existing_methods` (`app.js`'teki her `pywebview.api.(\w+)` adı `Wizard`'da genel metot); `test_every_wizard_method_is_used_or_internal` (Wizard'ın her genel metodu `app.js`'te geçiyor); `test_assets_are_packaged` (`importlib.resources.files("tgdisk.gui") / "assets" / "index.html"` var); `test_pages_in_spec_order` (`index.html`'deki `data-page` sırası `["baslangic","kod","giris","kanal","parola","kurulum","bitti"]`); `test_no_external_urls` (html/js/css'te `http` geçen tek adres `https://my.telegram.org`).
- [ ] **Step 2: Koş, kırmızı gör.**
- [ ] **Step 3: Arayüzü yaz.** Sade, okunaklı, Türkçe; ağ kaynağı yok (yazı tipi/simge yerel).
- [ ] **Step 4: Yeşil; tüm takım yeşil. Elle: `python -m tgdisk.gui --home <scratch>\sihirbaz-deneme` penceresi açılıyor, ilk iki sayfa geziliyor, pencere kapanınca süreç bitiyor.**
- [ ] **Step 5: Commit** — `feat(gui): sihirbaz arayüzü`

### Task 6: PyInstaller paketi

**Files:**
- Create: `packaging/tgdisk.spec`, `packaging/build.py`, `packaging/versions.py` (sabit sürümler + SHA-256)
- Modify: `.gitignore` (`packaging/downloads/`), `tgdisk/__init__.py` + `pyproject.toml` (`0.2.0`)
- Test: `tests/test_packaging.py`

**Interfaces:**
- Produces: `dist/TgDisk/` (onedir): `TgDisk-Sihirbaz.exe` (windowed), `tgdisk.exe` (console), `rclone.exe`, `rclone-LICENSE.txt`, `_internal/`. `build.py --no-installer` yalnız bunu üretir; Task 7 installer'ı ekler.
- `versions.py`: `RCLONE_VERSION`, `RCLONE_ZIP_URL`, `RCLONE_ZIP_SHA256`, `WINFSP_VERSION`, `WINFSP_MSI_URL`, `WINFSP_MSI_SHA256`, `WEBVIEW2_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"`. Değerler yürütme anında resmi sürüm sayfalarından alınır ve deftere kaynağıyla yazılır.

- [ ] **Step 1: Test yaz.** `test_download_rejects_wrong_sha` (`build.fetch(url, sha256, dest)` sahte yerel dosya + yanlış sha → `SystemExit`, hedef dosya bırakılmaz); `test_spec_names` (`tgdisk.spec` metninde `name='TgDisk-Sihirbaz'` + `console=False` ve `name='tgdisk'` + `console=True`).
- [ ] **Step 2: Kırmızı gör.**
- [ ] **Step 3: `build.py`, `tgdisk.spec`, `versions.py`'yi yaz.** `build.py`: indirir (önbellek `packaging/downloads/`), SHA-256 doğrular, `PyInstaller` çalıştırır (`subprocess.run(..., creationflags=CREATE_NO_WINDOW)`), rclone'u `dist/TgDisk/`'e kopyalar.
- [ ] **Step 4: Test yeşil; derle: `python packaging/build.py --no-installer`.** Expected: `dist/TgDisk/tgdisk.exe --version` → `tgdisk 0.2.0`; `dist/TgDisk/tgdisk.exe --home <scratch>\paket-deneme status` → "Sürücü kapalı."; `dist/TgDisk/tgdisk.exe --home <scratch>\paket-deneme init --backend local --store <scratch>\paket-deneme\store --yes` parola istemine kadar gelir (Ctrl+C) — paketin Telethon/cryptography/argon2'yi yüklediğini gösterir.
- [ ] **Step 5: Commit** — `build: PyInstaller paketi`

### Task 7: Inno Setup kurulum programı

**Files:**
- Create: `packaging/tgdisk.iss`
- Modify: `packaging/build.py` (Inno derleyicisini `ISCC.exe` çalıştırır; sürüm ve WinFsp URL/SHA'yı `/D` ile geçer)
- Test: `tests/test_packaging.py` (iss metin testleri)

**Interfaces:**
- Consumes: Task 3 `tgdisk.exe status --quiet` (0/3), `tgdisk.exe stop`, `tgdisk.exe start`, `tgdisk.exe autostart off`; Task 6 `dist/TgDisk/`.
- Produces: `dist/TgDisk-Kurulum-0.2.0.exe`.

İçerik: `PrivilegesRequired=lowest`, `DefaultDirName={localappdata}\Programs\TgDisk`, `DisableDirPage=yes`, Türkçe (`compiler:Languages\Turkish.isl`), `AppId` sabit GUID, `[Icons]` Başlat menüsü "TgDisk Kurulum Sihirbazı", `PrepareToInstall`: `tgdisk.exe status --quiet` (eski kurulum varsa) → 0 ise kullanıcıya bilgi + `tgdisk.exe stop` (gizli, bitene kadar bekle) ve `WasRunning := True`; `CurStepChanged(ssPostInstall)`: WinFsp kaydı yoksa `CreateDownloadPage` ile MSI (SHA-256 doğrulamalı) → `{app}\winfsp.msi` (sihirbazın "WinFsp'i kur" düğmesi de bunu kullanır) → `ShellExec('runas', 'msiexec.exe', '/i "{app}\winfsp.msi" /qb', ...)`; WebView2 kaydı yoksa bootstrapper indir + çalıştır; `[Run]`: vault yoksa `TgDisk-Sihirbaz.exe` (postinstall, `nowait`), `WasRunning` ise `tgdisk.exe start` (`runhidden`). `[UninstallRun]`: `tgdisk.exe stop`, `tgdisk.exe autostart off` (`runhidden`, `RunOnceId`). Kaldırma sonu notu: "Dosyalarınız ve kasanız %LOCALAPPDATA%\TgDisk klasöründe duruyor."

- [ ] **Step 1: Test yaz.** iss metninde: `PrivilegesRequired=lowest`; `runhidden` olmadan `tgdisk.exe` çalıştıran `[Run]`/`[UninstallRun]` satırı yok; `SW_SHOWNORMAL` ile `tgdisk.exe` Exec yok; `Turkish.isl`; `DisableDirPage=yes`.
- [ ] **Step 2: Kırmızı gör.**
- [ ] **Step 3: `tgdisk.iss` yaz, `build.py`'yi tamamla.** Derleme makinesine Inno Setup 6: `winget install --id JRSoftware.InnoSetup -e --silent` (bir kez; deftere).
- [ ] **Step 4: Test yeşil; `python packaging/build.py`** → `dist/TgDisk-Kurulum-0.2.0.exe` oluşur.
- [ ] **Step 5: Commit** — `build: Inno Setup kurulum programı`

### Task 8: Belgeler ve gerçek deneme

**Files:**
- Modify: `README.md` ("Başka bir bilgisayardan kullanma" bölümü kurulum programıyla yeniden yazılır: `tgdisk kurulum-kodu` → kurulum dosyası → SmartScreen "Ek bilgi → Yine de çalıştır" → sihirbaz; komut listesine `kurulum-kodu`, `start`; yol haritası Aşama 4 kısmen ✅), `CLAUDE.md` (yalnız yerel, depoya girmez).

- [ ] **Step 1: README'yi güncelle; kişisel ayrıntı taraması boş.**
- [ ] **Step 2: Bu bilgisayarda deneme (geliştirici):** kurulum dosyasını çalıştır (bu bilgisayarda kasa var → bitişte sihirbaz açılmaz, otomatik başlatma kaydı geliştirme ortamını gösterdiği için dokunulmaz — `reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v TgDisk` öncesi/sonrası aynı); `%LOCALAPPDATA%\Programs\TgDisk\TgDisk-Sihirbaz.exe --home D:\tgdisk-ikinci` ile sihirbaz.
- [ ] **Step 3: Kullanıcıyla gerçek Telegram denemesi:** kullanıcı asıl bilgisayarda `tgdisk kurulum-kodu` çalıştırır, sihirbaza yapıştırır, QR'ı telefonla okutur, parolayı yazar (Claude bunları yazmaz ve istemez). Sonra ikinci kurulumda dosya listesi asıl bilgisayarla aynı; ikinci kurulumdan yüklenen küçük bir dosya asıl `T:`'de ~1 dk içinde görünür.
- [ ] **Step 4: Commit** — `docs: kurulum programı`; kurulum dosyası kullanıcıya verilir (yol: `dist/TgDisk-Kurulum-0.2.0.exe`). GitHub Releases'e yükleme kullanıcı onayıyla, ayrı adım.
