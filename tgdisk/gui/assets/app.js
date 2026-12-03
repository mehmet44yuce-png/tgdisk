"use strict";

// Python tarafı (tgdisk/gui/wizard.py → Wizard). Her çağrı {ok, ...} ya da {ok:false, error} döner.
const api = () => window.pywebview.api;

const $ = (id) => document.getElementById(id);
const pages = [...document.querySelectorAll("section[data-page]")];
let current = 0;
let info = { default_home: true };
let recovery = false;
let qrTimer = null;
let qrPolling = false;
let selectedChannel = null;
let done = null;
// "join": başka bilgisayardaki TgDisk'e katıl; "new": ilk kurulum (yeni kasa + kanal)
let mode = "join";

const FLOWS = {
  join: ["baslangic", "kod", "giris", "kanal", "parola", "kurulum", "bitti"],
  new: ["baslangic", "kod", "giris", "yeniparola", "anahtar", "kurulum", "bitti"],
};

const NEXT_LABEL = {
  baslangic: "Başla", kod: "Devam", giris: "Devam", kanal: "Devam",
  parola: "Kasayı aç", yeniparola: "Devam", anahtar: "Kanalı aç ve devam et",
  kurulum: "Kurulumu bitir", bitti: "Kapat",
};

// Sisteme özgü metinler: Windows metinleri HTML'de; Linux'ta işaretli öğeler bunlarla değişir
const OS_TEXT = {
  linux: {
    "glyph": "Tg",
    "join-intro": "Asıl bilgisayarınızdaki TgDisk dosyaları bu bilgisayarda da ev " +
      "klasörünüzdeki <b>TgDisk</b> klasöründe açılır. Bir bilgisayarda yaptığınız " +
      "değişiklik diğerinde de görünür.",
    "drive-label": "Klasör",
    "drive-save": "Klasörü değiştir",
    "autostart-label": "TgDisk klasörü oturum açılınca kendiliğinden bağlansın",
    "autostart-foreign": "Oturum açılışı başka bir TgDisk kurulumunu başlatıyor; buradan " +
      "değiştirilmez.",
    "remember-note": "Parolanız bu bilgisayarın parola kasasında (Anahtarlık) saklanır; " +
      "TgDisk klasörü bağlanırken sorulmaz.",
  },
};

// Cümle içindeki sözcükler (kurulu panel, bitiş sayfası)
const OS_WORDS = {
  windows: { thing: (d) => `${d} sürücüsü`, open: (d) => `${d} sürücüsünü aç`,
    fm: "Gezgin'de aç", ready: (d) => `${d} hazır. Dosyalarınızı Gezgin'de açabilirsiniz.`,
    late: (d) => `${d} henüz görünmedi. Biraz sonra Gezgin'de Bu bilgisayar altında ` +
      "görünür; görünmezse bilgisayarı yeniden başlatın." },
  linux: { thing: () => "TgDisk klasörü", open: () => "TgDisk klasörünü aç",
    fm: "Dosya yöneticisinde aç",
    ready: (d) => `${d} hazır. Dosyalarınızı dosya yöneticisinde açabilirsiniz.`,
    late: (d) => `${d} henüz bağlanmadı. Biraz bekleyin; olmazsa oturumu kapatıp açın.` },
};
let osName = "windows";
const W = () => OS_WORDS[osName] || OS_WORDS.windows;

function applyOs(os) {
  osName = os === "linux" ? "linux" : "windows";
  const t = OS_TEXT[osName];
  if (!t) return;
  document.querySelectorAll("[data-os-text]").forEach((el) => {
    const v = t[el.dataset.osText];
    if (v !== undefined) el.innerHTML = v;
  });
  $("drive-letter").hidden = true;
  $("drive-folder").hidden = false;
}

function page() { return pages[current].dataset.page; }

function show(name) {
  stopQr();
  current = pages.findIndex((p) => p.dataset.page === name);
  pages.forEach((p, i) => { p.hidden = i !== current; });
  const flow = FLOWS[mode];
  const step = flow.indexOf(name);
  document.querySelectorAll(".progress li").forEach((li, i) => {
    li.className = i < step ? "done" : i === step ? "now" : "";
  });
  $("band-step").textContent = `Adım ${step + 1} / ${flow.length}: ${pages[current].dataset.name}`;
  $("next").textContent = NEXT_LABEL[name];
  $("next").hidden = name === "giris";
  $("back").hidden = !["kod", "giris", "kanal", "parola"].includes(name);
  $("extra").hidden = true;
  setKod();
  setError("");
  const first = pages[current].querySelector("input, textarea");
  if (first) first.focus();
}

// sayfa kodu (S-0001 ...): kurulu bilgisayar görünümünde S-0008
function setKod() {
  const panel = $("installed-panel");
  const kod = page() === "baslangic" && !panel.hidden ? panel.dataset.kod
    : pages[current].dataset.kod;
  $("page-kod").textContent = kod;
}

$("page-kod").addEventListener("click", async () => {
  const chip = $("page-kod");
  const kod = chip.textContent;
  const r = await api().copy_text(kod);
  chip.textContent = r && r.ok ? "Kopyalandı" : kod;
  setTimeout(() => { chip.textContent = kod; }, 1500);
});

$("open-updates").addEventListener("click", () => api().open_window("guncellemeler"));

function setError(msg) {
  const el = pages[current].querySelector(".error");
  if (el) el.textContent = msg || "";
}

function busy(on) {
  document.querySelectorAll("footer button, main button").forEach((b) => { b.disabled = on; });
}

async function call(fn) {
  busy(true);
  try {
    const r = await fn();
    if (!r || !r.ok) setError(r ? r.error : "Yanıt alınamadı.");
    return r && r.ok ? r : null;
  } finally {
    busy(false);
  }
}

// ------------------------------------------------------------ başlangıç

async function init() {
  const r = await api().state();
  if (!r.ok) { setError(r.error); return; }
  info = r;
  $("band-version").textContent = r.version;
  applyOs(r.os);
  $("winfsp-note").hidden = r.winfsp;
  if (r.remember_ok === false) $("remember-note").hidden = true;
  $("autostart-row").hidden = !r.default_home;
  if (r.installed) renderInstalled(r);
}

// ------------------------------------------------------------ kurulu bilgisayar

function renderInstalled(r) {
  const drive = r.drive || "T:";
  $("start-title").textContent = "TgDisk bu bilgisayarda kurulu";
  $("join-intro").hidden = true;
  $("mode-box").hidden = true;
  // kurulu bilgisayarda ilerlenecek adım yok: "Adım 1 / 7" yanıltıyordu
  document.querySelector(".progress").hidden = true;
  $("band-step").textContent = "Kurulu: ayarlar";
  $("winfsp-note").hidden = true;
  $("installed-panel").hidden = false;
  // kapalı sürücü: ana düğme onu açar (küçük ikincil düğme gözden kaçıyordu)
  const canStart = !r.running && r.default_home && r.remembered && r.cache_ok !== false;
  $("next").textContent = canStart ? W().open(drive) : "Kapat";
  $("next").dataset.close = canStart ? "" : "1";
  $("next").dataset.start = canStart ? "1" : "";
  $("drive-status").textContent = r.running ? `${W().thing(drive)} açık.`
    : `${W().thing(drive)} şu an kapalı.`;
  $("start-now").hidden = true;
  $("tray-note").hidden = r.tray_ok !== false;
  const miss = $("cache-missing");
  miss.hidden = r.cache_ok !== false;
  miss.textContent = r.cache_ok === false
    ? `Geçici dosyaların diski (${r.cache_disk}) bu bilgisayarda bulunamadı; sürücü bu yüzden ` +
      "açılamıyor. Takılı değilse takın ya da aşağıdan başka bir disk seçin."
    : "";
  fillDisks($("cache-disk"), r);
  $("cache-disk").disabled = !r.default_home;
  $("cache-disk-save").hidden = !r.default_home;
  $("autostart-installed-row").hidden = !r.default_home || r.autostart === "foreign";
  $("autostart-installed").checked = r.autostart === "on";
  $("autostart-foreign").hidden = !r.default_home || r.autostart !== "foreign";
  $("remember-box").hidden = r.remembered || r.remember_ok === false;
  $("drive-folder").value = drive;
  $("drive-folder").disabled = !r.default_home;
  const sel = $("drive-letter");
  sel.replaceChildren(...(r.free_letters || [drive]).map((l) => new Option(l, l, false, l === drive)));
  sel.disabled = !r.default_home;
  $("drive-letter-save").hidden = !r.default_home;
  setKod();
  const extra = $("extra");
  extra.hidden = r.winfsp || !r.default_home;
  extra.textContent = "WinFsp'i kur";
  extra.onclick = async () => {
    $("start-busy").hidden = false;
    try {
      const w = await call(() => api().install_winfsp());
      if (w && !w.winfsp) setError("WinFsp kurulamadı. Windows izin penceresinde Evet'e " +
        "bastığınızdan emin olup yeniden deneyin.");
    } finally {
      $("start-busy").hidden = true;
    }
    refreshInstalled();
  };
}

function fillDisks(sel, r) {
  const opts = [new Option("TgDisk klasörü (C:, önerilen)", "", false, !r.cache_disk)];
  for (const d of r.disks || []) {
    if (d.drive === "C:") continue;
    opts.push(new Option(`${d.drive} (${Math.round(d.free_gb)} GB boş)`, d.drive, false,
      d.drive === r.cache_disk));
  }
  if (r.cache_disk && !(r.disks || []).some((d) => d.drive === r.cache_disk)) {
    opts.push(new Option(`${r.cache_disk} (bulunamadı)`, r.cache_disk, false, true));
  }
  sel.replaceChildren(...opts);
}

async function startDrive() {
  const r = await call(() => api().start_now());
  if (!r) return;
  if (!r.started) { refreshInstalled(); return; }
  $("next").textContent = "Kapat";
  $("next").dataset.close = "1";
  $("next").dataset.start = "";
  $("drive-status").textContent = `${W().thing(r.drive)} açılıyor...`;
  waitForDrive(r.drive, 0, $("drive-status"));
}

$("cache-disk-save").addEventListener("click", async () => {
  const r = await call(() => api().set_cache_disk($("cache-disk").value));
  if (!r) return;
  if (!r.restart) { refreshInstalled(); return; }
  $("drive-status").textContent = "Sürücü kapanıyor, yeni diskle yeniden açılacak...";
  for (let i = 0; i < 600; i++) {
    await new Promise((res) => setTimeout(res, 2000));
    const s = await api().state();
    if (s.ok && !s.running) { info = s; renderInstalled(s); startDrive(); return; }
  }
  refreshInstalled();
});

async function refreshInstalled() {
  const r = await api().state();
  if (r.ok) { info = r; renderInstalled(r); }
}

$("start-now").addEventListener("click", async () => {
  const r = await call(() => api().start_now());
  if (!r) return;
  $("start-now").hidden = true;
  if (!r.started) { refreshInstalled(); return; }
  $("drive-status").textContent = `${W().thing(r.drive)} açılıyor...`;
  waitForDrive(r.drive, 0, $("drive-status"));
});

$("autostart-installed").addEventListener("change", async () => {
  const box = $("autostart-installed");
  const r = await call(() => api().set_autostart(box.checked));
  if (!r) { box.checked = !box.checked; return; }
  refreshInstalled();
});

$("remember-btn").addEventListener("click", async () => {
  const pw = $("remember-pw").value;
  if (!pw) { setError("Parolayı yazın."); return; }
  if (await call(() => api().remember_password(pw, false))) {
    $("remember-pw").value = "";
    refreshInstalled();
  }
});

$("drive-letter-save").addEventListener("click", async () => {
  const letter = osName === "linux" ? $("drive-folder").value : $("drive-letter").value;
  const r = await call(() => api().set_drive_letter(letter));
  if (!r) return;
  if (!r.restart) { refreshInstalled(); return; }
  // açık sürücü kapanıyor (bekleyen yüklemeler bitince); kapanınca yeni harfle aç
  $("drive-status").textContent = `Sürücü kapanıyor, sonra ${r.drive} olarak açılacak. ` +
    "Bekleyen yüklemeler varsa bitmeleri beklenir.";
  for (let i = 0; i < 600; i++) {
    await new Promise((res) => setTimeout(res, 2000));
    const s = await api().state();
    if (s.ok && !s.running) {
      const st = await call(() => api().start_now());
      if (st && st.started) waitForDrive(st.drive, 0, $("drive-status"));
      else refreshInstalled();
      return;
    }
  }
  refreshInstalled();
});

$("show-code").addEventListener("click", async () => {
  const r = await call(() => api().show_code());
  if (!r) return;
  $("code-out").value = r.code;
  $("code-out").hidden = false;
  $("code-out-note").hidden = false;
  $("code-out").select();
});

// ------------------------------------------------------------ kurulum kodu

$("manual-toggle").addEventListener("click", () => {
  $("manual").hidden = !$("manual").hidden;
});
$("open-telegram-site").addEventListener("click", () => api().open_url("https://my.telegram.org"));
$("open-telegram-site2").addEventListener("click", () => $("open-telegram-site").click());

function enterCodePage() {
  mode = $("mode-new").checked ? "new" : "join";
  $("new-api").hidden = mode !== "new";
  $("join-code").hidden = mode === "new";
  $("manual").hidden = mode !== "new";
  show("kod");
}

async function submitCode() {
  const code = mode === "new" ? "" : $("code").value.trim();
  if (mode !== "new" && (code || $("manual").hidden)) {
    if (!code) { setError("Kurulum kodunu yapıştırın."); return; }
    if (!(await call(() => api().set_code(code)))) return;
  } else if (!(await call(() => api().set_api($("api-id").value, $("api-hash").value)))) {
    return;
  }
  show("giris");
  selectTab("qr");
}

// ------------------------------------------------------------ Telegram girişi

function selectTab(which) {
  $("tab-qr").setAttribute("aria-selected", String(which === "qr"));
  $("tab-phone").setAttribute("aria-selected", String(which === "phone"));
  $("pane-qr").hidden = which !== "qr";
  $("pane-phone").hidden = which !== "phone";
  $("twofa-step").hidden = true;
  setError("");
  if (which === "qr") startQr();
  else {
    stopQr();
    api().cancel();
    $("phone-step").hidden = false;
    $("code-step").hidden = true;
    $("phone").focus();
  }
}

$("tab-qr").addEventListener("click", () => selectTab("qr"));
$("tab-phone").addEventListener("click", () => selectTab("phone"));
$("qr-again").addEventListener("click", () => startQr());

function stopQr() {
  if (qrTimer) clearInterval(qrTimer);
  qrTimer = null;
}

async function startQr() {
  stopQr();
  $("qr-expired").hidden = true;
  $("qr").innerHTML = '<span class="muted">QR kodu hazırlanıyor...</span>';
  const r = await call(() => api().qr_start());
  if (!r) { $("qr").innerHTML = ""; return; }
  $("qr").innerHTML = r.svg;            // Python'un yerelde çizdiği SVG
  qrTimer = setInterval(pollQr, 1500);
}

async function pollQr() {
  if (qrPolling) return;
  qrPolling = true;
  try {
    const r = await api().qr_poll();
    if (!r.ok) { stopQr(); setError(r.error); return; }
    if (r.status === "waiting") { if (r.svg) $("qr").innerHTML = r.svg; return; }
    stopQr();
    if (r.status === "expired") { $("qr").innerHTML = ""; $("qr-expired").hidden = false; }
    else loginStep(r);
  } finally {
    qrPolling = false;
  }
}

function loginStep(r) {
  if (r.status === "password") {
    $("twofa-step").hidden = false;
    $("twofa").focus();
  } else if (r.status === "done") {
    if (mode === "new") show("yeniparola");
    else enterChannels();
  }
}

$("send-code").addEventListener("click", async () => {
  const r = await call(() => api().phone_start($("phone").value));
  if (!r) return;
  $("phone-step").hidden = true;
  $("code-step").hidden = false;
  $("code-sent").textContent = `${r.phone} numarasına Telegram'dan bir kod gönderildi. ` +
    "Kod, telefonunuzdaki Telegram uygulamasına gelir.";
  $("tg-code").focus();
});

$("check-code").addEventListener("click", async () => {
  const r = await call(() => api().phone_code($("tg-code").value));
  if (r) { $("code-step").hidden = r.status === "password"; loginStep(r); }
});

$("check-twofa").addEventListener("click", async () => {
  const r = await call(() => api().twofa($("twofa").value));
  if (r) loginStep(r);
});

// ------------------------------------------------------------ kanal

async function enterChannels() {
  show("kanal");
  const box = $("channels");
  box.textContent = "";
  const r = await call(() => api().channels());
  if (!r) {
    const extra = $("extra");             // ağ hatası: girişi baştan yapmadan yeniden dene
    extra.textContent = "Yeniden dene";
    extra.hidden = false;
    extra.onclick = enterChannels;
    return;
  }
  selectedChannel = r.selected;
  for (const ch of r.channels) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "radio";
    input.name = "channel";
    input.checked = ch.index === r.selected;
    input.addEventListener("change", () => { selectedChannel = ch.index; });
    const span = document.createElement("span");
    span.textContent = ch.title || "(adsız kanal)";      // Telegram'dan gelen ad: metin olarak
    label.append(input, span);
    box.append(label);
  }
}

async function submitChannel() {
  if (selectedChannel === null) { setError("Listeden bir kanal seçin."); return; }
  if (await call(() => api().choose_channel(selectedChannel))) show("parola");
}

// ------------------------------------------------------------ parola

$("rk-toggle").addEventListener("click", () => {
  recovery = !recovery;
  $("pw-box").hidden = recovery;
  $("rk-box").hidden = !recovery;
  $("rk-toggle").textContent = recovery ? "Parolamla gireceğim"
    : "Parolamı unuttum, kurtarma anahtarıyla gireceğim";
});

async function submitUnlock() {
  const secret = recovery ? $("vault-rk").value : $("vault-pw").value;
  if (!secret) { setError(recovery ? "Kurtarma anahtarını yazın." : "Parolayı yazın."); return; }
  $("unlock-busy").hidden = false;
  try {
    if (await call(() => api().unlock(secret, recovery))) {
      $("vault-pw").value = "";
      $("vault-rk").value = "";
      const s = await api().state();
      if (s.ok) {
        fillDisks($("setup-cache-disk"), s);
        $("setup-cache-row").hidden = !s.default_home;
      }
      show("kurulum");
    }
  } finally {
    $("unlock-busy").hidden = true;
  }
}

// ------------------------------------------------------------ ilk kurulum

async function fillSetupDisks() {
  const s = await api().state();
  if (s.ok) {
    fillDisks($("setup-cache-disk"), s);
    $("setup-cache-row").hidden = !s.default_home;
  }
}

async function submitNewPassword() {
  const r = await call(() => api().new_vault($("new-pw").value, $("new-pw2").value));
  if (!r) return;
  $("new-pw").value = "";
  $("new-pw2").value = "";
  $("rk-out").textContent = r.recovery;
  $("rk-saved").checked = false;
  show("anahtar");
}

$("rk-copy").addEventListener("click", async () => {
  const r = await api().copy_text($("rk-out").textContent);
  $("rk-copy").textContent = r && r.ok ? "Kopyalandı" : "Kopyala";
  setTimeout(() => { $("rk-copy").textContent = "Kopyala"; }, 1500);
});

async function submitCreate() {
  if (!$("rk-saved").checked) {
    setError("Devam etmeden önce kurtarma anahtarını kaydettiğinizi onaylayın.");
    return;
  }
  $("create-busy").hidden = false;
  try {
    if (await call(() => api().create_new(true))) {
      $("rk-out").textContent = "";
      await fillSetupDisks();
      show("kurulum");
    }
  } finally {
    $("create-busy").hidden = true;
  }
}

// ------------------------------------------------------------ bitiş

async function submitFinish() {
  const disk = $("setup-cache-row").hidden ? "" : $("setup-cache-disk").value;
  if (disk && !(await call(() => api().set_cache_disk(disk)))) return;
  const r = await call(() => api().finish(info.default_home && $("autostart").checked));
  if (!r) return;
  done = r;
  show("bitti");
  renderDone();
}

function renderDone() {
  const r = done;
  $("done-warning").hidden = !r.warning;
  $("done-warning").textContent = r.warning || "";
  const extra = $("extra");
  if (r.started) {
    $("done-title").textContent = "Kurulum tamam";
    $("done-status").textContent = `${W().thing(r.drive)} hazırlanıyor...`;
    waitForDrive(r.drive, 0, $("done-status"));
  } else if (r.warning && r.warning.includes("WinFsp")) {
    $("done-status").textContent = "Dosyalarınız bu bilgisayara bağlandı. Sürücünün " +
      "açılması için bir bileşen daha gerekiyor.";
    extra.textContent = "WinFsp'i kur";
    extra.hidden = false;
    extra.onclick = installWinfsp;
  } else {
    $("done-status").textContent = "Dosyalarınız bu bilgisayara bağlandı.";
  }
}

async function waitForDrive(drive, tries, status) {
  const r = await api().drive_ready();
  if (r.ok && r.ready) {
    status.textContent = W().ready(drive);
    const extra = $("extra");
    extra.textContent = W().fm;
    extra.hidden = false;
    extra.onclick = () => api().open_drive();
    return;
  }
  if (tries >= 45) {
    status.textContent = W().late(drive);
    return;
  }
  setTimeout(() => waitForDrive(drive, tries + 1, status), 2000);
}

async function installWinfsp() {
  $("winfsp-busy").hidden = false;
  try {
    const r = await call(() => api().install_winfsp());
    if (!r) return;
    if (!r.winfsp) {
      setError("WinFsp kurulamadı. Windows izin penceresinde Evet'e bastığınızdan emin olup " +
        "yeniden deneyin.");
      return;
    }
    const again = await call(() => api().finish(info.default_home && $("autostart").checked));
    if (again) { done = again; renderDone(); }
  } finally {
    $("winfsp-busy").hidden = true;
  }
}

// ------------------------------------------------------------ düğmeler

$("next").addEventListener("click", () => {
  if ($("next").dataset.start) { startDrive(); return; }
  if ($("next").dataset.close || page() === "bitti") { api().close_window(); return; }
  ({
    baslangic: enterCodePage,
    kod: submitCode,
    kanal: submitChannel,
    parola: submitUnlock,
    yeniparola: submitNewPassword,
    anahtar: submitCreate,
    kurulum: submitFinish,
  })[page()]();
});

$("back").addEventListener("click", () => {
  // kanal → giriş: yanlış hesapla girildiyse oturum kapatılır, giriş baştan yapılır
  const prev = { kod: "baslangic", giris: "kod", kanal: "giris", parola: "kanal" }[page()];
  if (page() === "giris" || page() === "kanal") api().cancel();
  if (prev === "kanal") enterChannels();
  else if (prev === "giris") { show("giris"); selectTab("qr"); }
  else show(prev);
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.target.tagName === "TEXTAREA") return;
  const id = e.target.id;
  const target = { phone: "send-code", "tg-code": "check-code", twofa: "check-twofa" }[id];
  if (target) $(target).click();
  else if (!$("next").hidden && !$("next").disabled) $("next").click();
});

window.addEventListener("pywebviewready", () => { show("baslangic"); init(); });
