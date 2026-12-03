# Tepsi simgesi, otomatik güncelleme, sayfa kodları ve toplu yükleme uyarısı

Durum: tasarım (2026-12-03). Sürüm hedefi: 0.3.0.

## Amaç ve neden

TgDisk bugün arka planda görünmez çalışıyor: T: açılır, ama kullanıcı ne olup bittiğini,
yeni sürüm çıkıp çıkmadığını ya da yüklemelerin nerede olduğunu göremez. Yeni sürümü almak
için kurulum dosyasını elle bulup indirmek gerekiyor; iki bilgisayarı olan kullanıcı bunu iki kez
yapıyor. Ayrıca Gezgin'den T:'ye bir anda çok büyük ya da çok dosyalı bir kopya yapmak Telegram
hesabının kısıtlanmasına yol açabilir ve bugün hiçbir şey bunu söylemiyor.

Bu iş dört şeyi ekler:

1. **Tepsi simgesi**: saatin yanında, T: ile birlikte Windows açılışında gelen bir simge.
2. **Otomatik güncelleme**: yeni sürüm açılışta ve çalışırken bulunur, kullanıcıya sorulur,
   onay verilince indirilip kurulur.
3. **Güncellemeler penceresi ve sayfa kodları**: her sürümde neyin değiştiği kullanıcı dilinde
   listelenir; her sayfa ve pencerede tıklayınca kopyalanan bir kod (`S-0001`, `P-0001`) durur,
   böylece kullanıcı sorunu "S-0003'te" diye tarif edebilir.
4. **Toplu yükleme uyarısı**: sınırı aşan toplu yüklemede uyarı; cevap verilmezse güvenli
   hızda (günlük sınırla) devam, kullanıcı riski alırsa tam hız.

## Hedefler

- Windows açılışında T: ile birlikte tepsi simgesi gelir; sürücü açılamazsa simge yine gelir
  ve nedenini söyler (hatırlanan parola yok, ağ yok, WinFsp yok, sürücü harfi dolu).
- Yeni sürüm, sürücü açılınca bir kez ve sonra 6 saatte bir denetlenir. Bulununca bir pencere
  "TgDisk X çıktı" der, o sürümde değişenleri gösterir; **Şimdi güncelle** / **Sonra**.
  "Sonra" seçilirse simgede işaret ve menüde "Güncelleme var: X, yükle" kalır; bir sonraki
  açılışta yeniden sorulur.
- Güncelleme kullanıcının başka bir şey yapmasını gerektirmez: indirilir, doğrulanır, kurulur,
  T: yeniden açılır, simge "X sürümüne güncellendi, neler değişti?" der.
- Güncellemeler penceresi: sürümler yeniden eskiye; her maddede tür etiketi (Yeni özellik,
  İyileştirme, Düzeltme, Güvenlik), metin, "Yeri: …" ve sayfa kodu; arama ve türe göre süzme;
  okunmamış sürümler işaretli, "Tümünü okundu işaretle".
- Her sihirbaz sayfasının ve her pencerenin köşesinde kod çipi; tıklayınca panoya kopyalanır ve
  "Kopyalandı" görünür.
- Toplu yükleme sınırı aşılınca uyarı penceresi ve tepsi işareti; varsayılan güvenli hız.

## Hedef olmayanlar

- Kod imzalama (SmartScreen uyarısı sürer).
- Sormadan güncelleme, sürüm atlama/geri alma, fark (delta) güncellemesi.
- Geliştirme kurulumunun (Python'dan çalışan, paketlenmemiş TgDisk) kendini güncellemesi: orada
  simge sürümü ve Güncellemeler'i gösterir, "güncelle" sunmaz.
- 0.2.0 kurulu bilgisayarlara güncellemenin kendiliğinden gelmesi: 0.2.0'da denetleyici yok;
  0.3.0 her bilgisayara bir kez elle kurulur, sonrası kendiliğinden gelir.
- Telegram'ın gerçek sınırlarını bilmek: Telegram sınır açıklamıyor; eşikler temkinli tahmindir
  ve ayarlanabilir.
- Tepsiden dosya gezme, yükleme listesi ayrıntısı, ayar ekranı (Ayarlar = mevcut sihirbaz).

## Karşı hedefler (teknik olarak çalışsa da başarısızlık sayılır)

- Güncelleme ya da kapatma sırasında bekleyen bir dosyanın kaybolması.
- Günlük sınır yüzünden yüklemenin sessizce durması: kullanıcı simgeden ne kadarın beklediğini
  ve ne zaman biteceğini her an görebilmeli.
- Herhangi bir anda konsol penceresinin açılıp kapanması.
- Güncelleme dosyasının bu deponun GitHub sürümü dışında bir yerden alınması ya da doğrulanmadan
  çalıştırılması.
- Güncellemeler kaydına, sürüm notlarına ya da koda kişisel ayrıntı girmesi (depo herkese açık).

## Kısıtlar

- Windows 10/11, kullanıcı başına kurulum (yönetici izni yok), mevcut Inno Setup kurulumu.
- Görünür konsol yok: tepsi, gizli çalışan arka plan sürücüsü sürecinin içinde; açılan her alt
  süreç `CREATE_NO_WINDOW`; pencereler pywebview (`TgDisk-Sihirbaz.exe`).
- Telegram'a görünen adlar değişmez (cihaz modeli, kanal adı).
- Kullanıcıya görünen bütün metin Türkçe, sade; ekranda ne olacağını söyler.
- Güncelleme kaynağı: `https://api.github.com/repos/mehmet44yuce-png/tgdisk/releases/latest`
  (yalnız HTTPS, yalnız bu depo). İndirilen kurulum dosyası, aynı sürümün `.sha256` dosyasıyla
  doğrulanmadan çalıştırılmaz.
- Bekleyen yüklemeler bitmeden sürücü kapatılmaz kuralı korunur; günlük sınırla bekleyen
  dosyalar için istisna aşağıda.

## Yaklaşımlar

**Kullanıcıya görünen yer (kullanıcı seçti: A).**
A) Saatin yanında sürekli tepsi simgesi + menü. B) Yalnızca Windows bildirimi, Güncellemeler'e
Başlat menüsünden ulaşılır. A seçildi: "Güncelleme var, tıkla" her zaman görünür bir yerde olsun.

**Uyarıya cevap verilmezse (kullanıcı seçti: A).**
A) Güvenli hızda devam (günlük sınır), "riski alıyorum" sınırı kaldırır. B) Cevap gelene kadar
tamamen dur. A seçildi: gece de iş ilerler, diğer bilgisayarda dosyalar yavaş yavaş görünür.

**Simge hangi süreçte (tasarım kararı).**
A) Arka plan sürücü sürecinin (`tgdisk mount --background`) içinde bir iş parçacığı. B) Ayrı,
kendi başına açılışta başlayan bir tepsi programı. A seçildi: tek açılış kaydı (mevcut gizli VBS),
sürücüyle aynı yaşam süresi, durum doğrudan bellekten okunur; güncellemede kurulum programının
sürücüyü durdurması simgeyi de kapatır, ayrı süreç kilidi kalmaz. B ikinci bir açılış kaydı ve
süreçler arası durum dosyası gerektirirdi. Bedeli: sürücü süreci çökerse simge de gider; bu
yüzden açılış hataları (sürücü hiç açılamadı) da simgede gösterilir ve arka plan döngüsünün
30 sn'lik yeniden deneme davranışı simgeyle birlikte sürer.

**Pencereler (tasarım kararı).**
Pencereler ayrı süreçte açılır: `TgDisk-Sihirbaz.exe --pencere <ad>` (geliştirme kurulumunda
`python -m tgdisk.gui --pencere <ad>`). pywebview ana iş parçacığını ister; sürücü süreci asyncio
döngüsünü tutar. Pencereler kısa ömürlüdür ve sürücü sürecinden durum dosyasıyla beslenir.

**Sürüm notlarının kaynağı (tasarım kararı).**
Tek kaynak depodaki `tgdisk/gui/assets/guncellemeler.json`; programla birlikte paketlenir
(Güncellemeler penceresi bunu okur). Yeni sürüm penceresi, henüz kurulmamış sürümün notlarını
göstermek için aynı dosyanın o sürümün GitHub sürümüne eklenen kopyasını indirir (sürüm varlığı
`guncellemeler.json`). GitHub sürüm açıklaması ayrıştırılmaz.

## Tasarım

### 1. Tepsi simgesi

- Kitaplık: `pystray` (+ `Pillow`), yalnız `--background` modunda başlar.
- Simge durumları: normal; işaretli (güncelleme var); uyarı (toplu yükleme / güvenli hız);
  hata (sürücü açılamadı). Fare üstünde ipucu: "TgDisk: T: açık, 3 dosya yükleniyor" gibi.
- Menü (yukarıdan aşağı; koşullu satırlar yalnız gerektiğinde):
  - `Güncelleme var: X, yükle` (yeni sürüm varsa; paketlenmiş kurulumda)
  - `Toplu yükleme: güvenli hızda (bugün 12 / 20 GB)` → uyarı penceresini açar (sınır devredeyse)
  - `T: sürücüsünü aç` (Gezgin'de; sürücü açıksa)
  - `Durum: …` (salt bilgi: hazır / N dosya yükleniyor / eşitleniyor / Telegram bekletmesi / hata
    nedeni)
  - `Güncellemeler` (okunmamış varsa "(N yeni)")
  - `Ayarlar` → kurulum sihirbazı
  - `Sürücüyü kapat` → onay sorusu (pencere), sonra mevcut durdurma (yüklemeler bitince)
- Simgeye çift tık: sürücü açıksa Gezgin'de T:, değilse Durum'un gösterdiği nedene uygun pencere
  (ör. hatırlanan parola yoksa sihirbaz).
- Bildirimler (Windows balonu): güncelleme bulundu, güncelleme tamamlandı, toplu yükleme
  uyarısı, sürücü açılamadı. Balona tıklamaya güvenilmez; metin "simgeye tıklayın" der.

### 2. Otomatik güncelleme

- Denetleme: sürücü hazır olunca (ya da açılamadıysa, ağ varsa) bir kez, sonra 6 saatte bir.
  `releases/latest` → `tag_name` (`v0.3.0`), varlıklar `TgDisk-Kurulum-<v>.exe`,
  `TgDisk-Kurulum-<v>.exe.sha256`, `guncellemeler.json`. Sürüm karşılaştırması sayısal
  (`0.10.0 > 0.9.0`). Ağ hatası sessizce bir sonraki denemeye kalır (günlüğe yazılır).
- Bulununca: açılıştaki ilk denetlemede pencere `P-0002 Yeni sürüm` kendiliğinden açılır;
  çalışırken bulunursa yalnız simge işareti + balon (çalışan kullanıcının önüne pencere
  açılmaz). "Sonra" o oturum için sormaz; bir sonraki açılışta yine sorar.
- **Şimdi güncelle** akışı (pencerede ilerleme metniyle):
  1. Kurulum dosyasını ve `.sha256`'yı `%TEMP%\TgDisk\guncelleme\` altına indir, özeti
     doğrula; tutmazsa sil, "İndirilen dosya bozuk, yeniden deneyin" de.
  2. Kurulum programını `/SILENT /SUPPRESSMSGBOXES /NORESTART` ile başlat (kurulum ilerleme
     penceresi görünür, soru sormaz) ve pencereyi kapat.
  3. Kurulum programı mevcut akışla sürücüyü durdurur, dosyaları değiştirir, açılış kaydını
     yeniler ve sürücüyü yeniden başlatır.
  4. Yeni süreç, veri klasöründeki "son görülen sürüm" önceki sürümden farklıysa balon gösterir:
     "TgDisk X sürümüne güncellendi. Neler değişti? Simgeye tıklayın."
- Sürüm notu penceresi ve kurulum sırasında açık kalan TgDisk pencereleri dosya kilidi
  bırakmamalı: kurulum programı açık `TgDisk-Sihirbaz.exe` pencerelerini kapatır (Inno
  `CloseApplications`) ya da güncelleme penceresi kurulumu başlatmadan önce kapanır.
- Güncelleme sırasında bekleyen yüklemeler: kurulum programının durdurma adımı yalnız
  **şu anda yüklenmekte olan** dosyayı bekler; günlük sınır yüzünden kuyrukta bekleyenler
  yeniden açılıştan sonra kaldığı yerden yüklenir (bkz. 4. bölüm "Kapatma ve kuyruk").
- Geliştirme kurulumu (paketlenmemiş): denetleme yapılır, menüde "Yeni sürüm X yayında
  (geliştirme kurulumu: git ile alın)" bilgisi; güncelleme düğmesi yok.

### 3. Güncellemeler penceresi ve sayfa kodları

- `P-0001 Güncellemeler`: başlıkta "Güncellemeler", alt satır "Neler değişti? Sürüm sürüm, en
  yeniden eskiye.", sağda güncel sürüm. Arama kutusu; tür çipleri sayılarıyla (Tümü, Yeni
  özellik, İyileştirme, Düzeltme, Güvenlik). Solda sürüm listesi (tıklayınca kayar), sağda
  sürüm kartları: sürüm çipi + tarih; her madde: tür etiketi, metin, "Yeri: …", kod çipi. Altta
  "N sürüm · M madde", **Tümünü okundu işaretle**, **Kapat**.
- Veri: `tgdisk/gui/assets/guncellemeler.json`

  ```json
  [{"surum": "0.3.0", "tarih": "2026-12-03", "baslik": "Tepsi simgesi ve güncellemeler",
    "maddeler": [{"tur": "yeni", "metin": "…", "yer": "Tepsi simgesi > Güncellemeler",
                  "kod": "P-0001"}]}]
  ```

  `tur` ∈ {`yeni`, `iyilestirme`, `duzeltme`, `guvenlik`}; `metin` kullanıcı dilinde, en az 15
  karakter; `kod` isteğe bağlı ama verilirse kayıtlı bir kod olmalı. İlk içerik: 0.1.0 (komut
  satırı), 0.2.0 (kurulum programı, iki bilgisayar), 0.3.0 (bu iş).
- Okundu bilgisi: veri klasöründe `okunan-surumler.json`; tepsi "(N yeni)" sayısını buradan
  hesaplar.
- Sayfa kodları: `tgdisk/gui/assets/kodlar.json` tek kayıt; kod hiçbir zaman yeniden kullanılmaz.
  - Sihirbaz sayfaları: `S-0001` Başlangıç, `S-0002` Kurulum kodu, `S-0003` Telegram girişi,
    `S-0004` Kanal, `S-0005` Parola, `S-0006` Ayarlar, `S-0007` Bitti, `S-0008` Kurulu
    bilgisayar (Başlangıç sayfasının kurulu bilgisayar görünümü).
  - Pencereler: `P-0001` Güncellemeler, `P-0002` Yeni sürüm, `P-0003` Toplu yükleme uyarısı,
    `P-0004` Sürücüyü kapat onayı.
  - Çip: sağ üst köşede küçük, eş aralıklı yazı + kopyala simgesi; tıklayınca panoya kopyalar,
    1,5 sn "Kopyalandı". Klavyeyle de seçilebilir.
- Sihirbazın üst şeridinde sürüm ve **Güncellemeler** bağlantısı (P-0001'i açar).
- Yayın kuralı: her sürüm `guncellemeler.json`'da kaydıyla çıkar; test, `__version__` için kayıt
  olmasını ister. Yayın varlıkları: kurulum dosyası, `.sha256`, `guncellemeler.json`.

### 4. Toplu yükleme uyarısı ve güvenli hız

- Ayarlar (`config.json`, varsayılanlar): `gunluk_sinir_gb` 20, `gunluk_sinir_dosya` 2000
  (uyarı eşiği de bunlardır; bkz. "Okuyucu kontrolünden sonra verilen kararlar" 5).
  Pencere: son 24 saat (kayan).
- Ölçüm: son 24 saatte Telegram'a yüklenen bayt ve dosya (kalıcı kayıt, yeniden açılışta
  kaybolmaz) + rclone kuyruğunda bekleyen bayt ve dosya.
- Tetik: (yüklenen + bekleyen) bayt ya da dosya eşiği aşarsa "toplu yükleme" durumu açılır:
  `P-0003` penceresi kendiliğinden açılır, simge uyarı durumuna geçer, balon gösterilir.
- `P-0003`: "Büyük toplu yükleme: 85 GB, 12.400 dosya bekliyor." / "Bunu bir anda göndermek
  Telegram hesabınızın kısıtlanmasına yol açabilir. Güvenli hızda günde en çok 20 GB / 2.000
  dosya yüklenir; bu iş yaklaşık 5 günde biter." / ayrı hesap ve başka kopya hatırlatması /
  ön bellek diskinde kalan boş yer (yetmiyorsa kırmızı uyarı). Düğmeler: **Güvenli hızda
  yükle** (varsayılan), **Riski alıyorum, hepsini yükle**.
- Cevap verilmezse güvenli hız geçerlidir. "Riski alıyorum" sınırı bu toplu iş için kaldırır;
  kuyruk boşalınca durum sıfırlanır ve bir sonraki toplu işte yeniden sorulur. Tepsi
  menüsündeki satır hangi kipte olunduğunu ve bugünkü miktarı her an gösterir; satıra
  tıklamak pencereyi yeniden açar (kip değiştirilebilir).
- Uygulama yeri: günlük sınır, dosyanın Telegram'a gönderildiği yerde (WebDAV PUT → `put_stream`)
  uygulanır; sınıra ulaşılınca yeni dosyanın Telegram'a gönderilmesi pencere açılana dek
  ertelenir. Erteleme biçimi (PUT'u bekletmek ya da geçici hata döndürüp rclone'un yeniden
  denemesine bırakmak) uygulayıcının kararıdır, ancak şu koşullarla: dosya kaybolmaz, rclone
  vazgeçmez (yeniden deneme hiç bitmez), bekleme süresince Gezgin'de dosya görünür kalır ve
  açılabilir. Bu, gerçek rclone ile denenerek kanıtlanır.
- Kapatma ve kuyruk: güvenli hızda bekleyen dosyalar varken "Sürücüyü kapat" ve güncelleme
  yalnız o an yüklenen dosyayı bekler; kalanlar rclone ön belleğinde durur ve yeniden açılışta
  yüklenmeye devam eder. Bu da gerçek rclone ile denenir (kapat → aç → bekleyen dosya yüklenir
  ve doğrulanır). Kanıtlanamazsa: kapatma eskisi gibi hepsini bekler, ama `P-0004` onay penceresi
  "N GB bekliyor, kapatma güvenli hızla yaklaşık X sürer" der ve kullanıcıya vazgeçme sunar.
- Komut satırı: `tgdisk put -r` başlamadan toplamı hesaplar; eşik aşılırsa aynı uyarıyı yazar ve
  "Devam edilsin mi? [e/H]" sorar; `--evet` soruyu atlar. Komut satırı yüklemesine günlük sınır
  uygulanmaz (kullanıcı orada riski açıkça kabul eder).

## Okuyucu kontrolünden sonra verilen kararlar (tasarımcının kararı)

1. **Yayın.** `packaging/build.py` kurulum dosyasının yanına `TgDisk-Kurulum-<v>.exe.sha256`
   yazar ve `guncellemeler.json`'u `dist/`'e kopyalar. Yeni `packaging/publish.py` üç varlığı
   `gh release create v<v>` ile yükler (taslak/ön sürüm değil; GitHub'ın `latest`'i bunları zaten
   döndürmez), önce `__version__` ile `guncellemeler.json` kaydının ve etiketin tuttuğunu denetler.
   `.sha256` yalnız bozuk indirmeyi yakalar; depo hesabı ele geçirilirse koruma vermez. Bu,
   imzasız dağıtımın bilinen sınırı olarak kabul edildi (README'de yazılır).
2. **Kapattıktan sonra yeniden açma.** Başlat menüsüne **TgDisk** kısayolu eklenir:
   `tgdisk.exe start` (gizli). Sihirbazın kurulu bilgisayar görünümündeki (S-0008) "Sürücüyü
   başlat" düğmesi zaten var. `P-0004` onay penceresi "Yeniden açmak için Başlat menüsünde
   TgDisk'e tıklayın" der. Süreç çökerse aynı yol geçerlidir; açılış kaydı bir sonraki girişte
   yine başlatır.
3. **"Sonra".** Yalnız bellekte tutulur: süreç yeniden başlayınca (Windows açılışı, güncelleme,
   kapat-aç) yeni sürüm penceresi yeniden açılır. 6 saatlik denetleme pencere açmaz, yalnız
   işaret ve balon (ilk bulunuşta bir kez).
4. **Komut satırı yüklemeleri sayılır.** 24 saatlik kayıt `core.Disk.put_stream` içinde, dizin
   veritabanında tutulur; böylece komut satırı da sürücü de aynı kayda yazar. Komut satırı
   sınırlanmaz ama yüklediği miktar sürücünün 24 saatlik toplamına girer.
5. **Toplu iş ve eşik.** Ayrı uyarı eşiği yok: yalnız `gunluk_sinir_gb` (20) ve
   `gunluk_sinir_dosya` (2000). Uyarı, sınırın ilk devreye gireceği anda (son 24 saatte
   yüklenen + bekleyen > sınır) çıkar. "Riski alıyorum" kuyruk boşalınca **ya da** 24 saat
   dolunca (hangisi önce) biter; sonra sınır yeniden geçerlidir ve bir sonraki aşımda yeniden
   sorulur.
6. **rclone denemesi kapıdır.** Planın ilk görevi gerçek rclone ile iki denemedir: (a) ertelenen
   PUT'un vazgeçilmeden yeniden denenmesi, (b) kapat-aç sonrası ön bellekte bekleyen yüklemenin
   sürmesi. (a) tutmazsa günlük sınır PUT'u bekleterek uygulanır (rclone `--timeout 6h` içinde
   kalacak şekilde kısa aralıklarla); (b) tutmazsa kapatma ve güncelleme eskisi gibi her şeyi
   bekler ve `P-0004` / `P-0002` bekleyen miktarı ve tahmini süreyi gösterip vazgeçme sunar.
7. **Pencere süreçleri.** Kurulum programını `P-0002` penceresinin süreci başlatır (sürücü süreci
   değil; kurulum sürücüyü kapatacaktır), kurulumu başlattıktan sonra kendini kapatır; kurulum
   programı bu sürece bağlı değildir (iş nesnesi dışı). Her pencere adı için tek örnek: adlı
   Windows muteksi; ikinci açılış var olan pencereyi öne getirir ve çıkar. Sürücü süreci pencere
   açarken `CREATE_NO_WINDOW` kullanır.

## Uygulayıcıya bırakılanlar

- Simge çizimi (mevcut `tgdisk.ico` temel alınır), pencerelerin görsel ayrıntısı (sihirbazın
  renk ve yazı sistemi kullanılır).
- Pencereler arası durum alışverişinin biçimi (mevcut `mount.status.json` genişletilebilir).
- Yüklenen miktar kaydının yeri (dizin veritabanında küçük bir tablo ya da veri klasöründe dosya).
- Bekleyen bayt sayısının rclone'dan nasıl okunacağı (`vfs/queue` ya da ön bellek klasörü).

## Riskler ve dikkat

- rclone'un ertelenen/yarım kalan yüklemeleri yeniden açılışta sürdürmesi bu tasarımın
  dayanağıdır; ilk iş olarak denenmeli.
- Sürücü süreci içinde tepsi iş parçacığı: sürücü kapanırken simge temizlenmeli (Windows'ta
  ölü simge kalmasın).
- Güncelleme sırasında ağ kesilirse yarım dosya çalıştırılmaz; bir sonraki denemede yeniden
  indirilir.
