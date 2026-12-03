# TgDisk Linux sürümü (Ubuntu / Mint / Debian)

## Neden

TgDisk şu an yalnızca Windows'ta kurulabiliyor. Aynı dosyaların Linux bilgisayarda da
açılması ve yeni kullanıcıların Linux'ta ilk kurulumu yapabilmesi isteniyor. Mac sürümü
bundan sonra gelecek; bu iş onun altyapısını da hazırlar (platform katmanı, otomatik derleme).

## Hedefler

- Ubuntu 22.04+, Linux Mint 21+, Debian 12+ için tek `.deb` kurulum dosyası.
- Windows sürümündeki her şey: ilk kurulum ve katılma sihirbazı, sürücü, açılışta başlama,
  parolayı hatırlama, tepsi simgesi, güncelleme, günlük yükleme sınırı.
- Aynı kasa ve kanal: Windows ve Linux bilgisayarlar aynı dosyaları görür (eşitleme zaten
  sistemden bağımsız).

## Hedef dışı

- Mac (sonraki iş), Fedora/.rpm, AppImage, Snap/Flatpak.
- Sunucu (masaüstüsüz) kullanımı: komut satırı çalışır ama ayrıca desteklenmez.

## Kaçınılacaklar

- Windows sürümünün davranışını değiştirmek. Windows testleri olduğu gibi geçmeli.
- Kullanıcıya terminal komutu yazdırmak (kurulum ve kullanım çift tıklamayla olmalı).

## Yaklaşım

Seçilen: sistem farklarını küçük bir platform katmanına toplamak (`tgdisk/platform/`:
`windows.py`, `linux.py`), çekirdek ve sihirbaz tek kalır. Değerlendirilen diğerleri:
ayrı bir Linux kopyası (iki kod tabanı, her düzeltme iki kez yapılır: elendi); yalnızca
komut satırı Linux sürümü (kullanıcı kurulumu sihirbazla istiyor: elendi).

## Linux'ta karşılıklar

| Windows | Linux |
|---|---|
| `T:` sürücüsü, WinFsp | `~/TgDisk` klasörü, FUSE (`fuse3` paket bağımlılığı, apt kurar). Dosya yöneticisi kenar çubuğuna yer imi eklenir |
| rclone exe ile gelir | rclone Linux ikilisi paketle gelir (sürüm ve SHA-256 sabit) |
| DPAPI (`master.dpapi`) | Sistem parola kasası (Secret Service: GNOME Anahtarlık / KDE Cüzdan, `secretstorage`). Kasa yoksa hatırlama seçeneği gizlenir |
| HKCU Run + gizli VBS | `~/.config/autostart/tgdisk.desktop` (oturum açılınca arka planda) |
| İş nesnesi (rclone birlikte ölür) | `prctl(PR_SET_PDEATHSIG)` + kapanışta `fusermount3 -u` |
| Gezgin'e "sürücü kaldırıldı" bildirimi | Gerekmez |
| Tepsi (pystray, Windows) | pystray AppIndicator arka ucu; saf GNOME'da eklenti yoksa simge görünmeyebilir: sihirbaz bunu söyler |
| pywebview (WebView2) | pywebview GTK + WebKit2 (paket bağımlılığı) |
| Güncelleme: Inno kurulum exe | `.deb` indirilir, SHA-256 doğrulanır, `pkexec apt install` ile kurulur (sistem parolası sorulur) |
| Geçici dosya diski seçimi (harfler) | Bağlı diskler (`/`, `/media/...`); varsayılan `~/.cache/tgdisk` |
| Veri klasörü `%LOCALAPPDATA%\TgDisk` | `~/.local/share/tgdisk` |
| Kurulum `%LOCALAPPDATA%\Programs\TgDisk` | `/opt/tgdisk`, menüde "TgDisk" kısayolu |

Sihirbazdaki "Sürücü harfi" satırı Linux'ta "Klasör" olur (varsayılan `~/TgDisk`).

## Derleme ve yayın

- GitHub Actions: her `v*` etiketinde Windows exe ve Linux `.deb` derlenir, testler iki
  sistemde de koşar. Yayın bugünkü `publish.py` ile aynı: dosyalar + `.sha256` + günlük.
- Güncelleme denetimi işletim sistemine uygun dosyayı seçer (`TgDisk-Kurulum-<v>.exe` /
  `tgdisk_<v>_amd64.deb`).

## Doğrulama

- Otomatik: Linux'a özel birimler (yollar, autostart dosyası, Secret Service sahte nesneyle,
  rclone argümanları) testlenir; tam test takımı Ubuntu derleme makinesinde koşar.
- Elle (kullanıcı, gerçek Linux): `.deb` çift tıkla kur → sihirbaz → ilk kurulum ya da katılma
  → `~/TgDisk`'e dosya yaz/oku → oturumu kapat-aç, sürücü kendiliğinden gelsin → güncelleme.

## Uygulayıcıya kalan

Paket yapısı ayrıntıları (dpkg-deb düzeni, postinst içeriği), pystray arka uç seçimi ve
WebKit sürüm alt sınırı; seçilen değer plana yazılır.
