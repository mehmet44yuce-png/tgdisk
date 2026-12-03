"use strict";

// Python tarafı: tgdisk/gui/windows.py → WindowApi.
const api = () => window.pywebview.api;
const $ = (id) => document.getElementById(id);
// pencere adı Python'dan gelir (state().name); dosya yolu adresinde sorgu dizesi taşınmaz
let NAME = "guncellemeler";
let pane = document.querySelector("section[data-pencere]");

function setError(msg) {
  const el = pane && pane.querySelector(".error");
  if (el) el.textContent = msg || "";
}

function gb(x) {
  return x >= 10 ? `${Math.round(x)} GB` : `${(x || 0).toFixed(1).replace(".", ",")} GB`;
}

function dateTr(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  const months = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
    "Eylül", "Ekim", "Kasım", "Aralık"];
  return `${d} ${months[m - 1]} ${y}`;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

async function copyKod(btn) {
  const kod = btn.dataset.kod || btn.textContent;
  const r = await api().copy_text(kod);
  const old = btn.textContent;
  btn.textContent = r && r.ok ? "Kopyalandı" : old;
  setTimeout(() => { btn.textContent = old; }, 1500);
}

$("win-kod").addEventListener("click", () => copyKod($("win-kod")));
$("close").addEventListener("click", () => api().close_window());

// ------------------------------------------------------------ P-0001 Güncellemeler

let log = null;
let filterType = "";
let unread = new Set();

function matches(item, q) {
  if (filterType && item.tur !== filterType) return false;
  if (!q) return true;
  const hay = `${item.metin} ${item.yer || ""} ${item.kod || ""}`.toLocaleLowerCase("tr");
  return hay.includes(q);
}

function renderLog() {
  const q = $("search").value.trim().toLocaleLowerCase("tr");
  const cards = $("cards");
  const list = $("version-list");
  cards.replaceChildren();
  list.replaceChildren();
  let shownItems = 0;
  let shownVersions = 0;
  for (const rel of log.items) {
    const items = rel.maddeler.filter((it) => matches(it, q));
    if (!items.length) continue;
    shownVersions += 1;
    shownItems += items.length;
    const id = `v-${rel.surum}`;
    const link = el("button", "version-link");
    link.type = "button";
    link.append(el("span", "vnum", rel.surum), el("span", "vdate", rel.tarih.slice(5).split("-").reverse().join(".")));
    if (unread.has(rel.surum)) link.classList.add("unread");
    link.addEventListener("click", () => document.getElementById(id).scrollIntoView({ behavior: "smooth" }));
    list.append(link);

    const block = el("article", "release");
    block.id = id;
    const head = el("div", "release-head");
    head.append(el("span", "vchip", `v${rel.surum}`), el("span", "rdate", dateTr(rel.tarih)));
    if (rel.baslik) head.append(el("span", "rtitle", rel.baslik));
    if (unread.has(rel.surum)) head.append(el("span", "new-badge", "Yeni"));
    block.append(head);
    for (const it of items) {
      const card = el("div", "item");
      const line = el("p", "item-line");
      line.append(el("span", `tag tag-${it.tur}`, log.turler[it.tur]), document.createTextNode(` ${it.metin}`));
      card.append(line);
      if (it.yer || it.kod) {
        const meta = el("p", "item-meta");
        if (it.yer) meta.append(el("span", "where", `Yeri: ${it.yer}`));
        if (it.kod) {
          const chip = el("button", "kod kod-light", it.kod);
          chip.type = "button";
          chip.dataset.kod = it.kod;
          chip.title = log.codes[it.kod] ? `${log.codes[it.kod]}: tıklayınca kopyalanır` : "";
          chip.addEventListener("click", () => copyKod(chip));
          meta.append(chip);
        }
        card.append(meta);
      }
      block.append(card);
    }
    cards.append(block);
  }
  if (!shownItems) cards.append(el("p", "muted empty", "Aramanızla eşleşen değişiklik yok. Aramayı temizleyin ya da başka bir tür seçin."));
  $("footer-count").textContent = `${shownVersions} sürüm · ${shownItems} madde`;
  $("mark-all").hidden = unread.size === 0;
}

function renderChips() {
  const chips = $("type-chips");
  chips.replaceChildren();
  const counts = {};
  let all = 0;
  for (const rel of log.items) for (const it of rel.maddeler) { counts[it.tur] = (counts[it.tur] || 0) + 1; all += 1; }
  const add = (key, label, n) => {
    const b = el("button", `chip${filterType === key ? " on" : ""}${key ? ` chip-${key}` : ""}`);
    b.type = "button";
    b.append(document.createTextNode(label + " "), el("span", "count", String(n)));
    b.addEventListener("click", () => { filterType = key; renderChips(); renderLog(); });
    chips.append(b);
  };
  add("", "Tümü", all);
  for (const [key, label] of Object.entries(log.turler)) if (counts[key]) add(key, label, counts[key]);
}

async function initLog() {
  log = await api().changelog();
  unread = new Set(log.unread);
  renderChips();
  renderLog();
  $("search").addEventListener("input", renderLog);
  $("mark-all").addEventListener("click", async () => {
    await api().mark_read([...unread]);
    unread = new Set();
    renderLog();
  });
}

// ------------------------------------------------------------ P-0002 Yeni sürüm

async function initUpdate(s) {
  const u = s.update;
  $("new-current").textContent = `Bu bilgisayardaki sürüm: ${s.version}`;
  if (!u) {
    $("new-version").textContent = "TgDisk güncel";
    $("new-notes").replaceChildren(el("p", "muted", "Yeni bir sürüm yok ya da şu an denetlenemedi. Daha sonra yeniden denenir."));
    return;
  }
  $("new-version").textContent = `TgDisk ${u.version} çıktı`;
  const notes = $("new-notes");
  notes.replaceChildren();
  for (const rel of u.notes) {
    for (const it of rel.maddeler) {
      const p = el("p", "item-line");
      p.append(el("span", `tag tag-${it.tur}`, ({ yeni: "Yeni özellik", iyilestirme: "İyileştirme", duzeltme: "Düzeltme", guvenlik: "Güvenlik" })[it.tur] || it.tur), document.createTextNode(` ${it.metin}`));
      notes.append(p);
    }
  }
  if (!notes.children.length) notes.append(el("p", "muted", "Değişiklik listesi alınamadı; güncellemeden sonra Güncellemeler penceresinde görünür."));
  $("later").hidden = false;
  $("update-now").hidden = !s.packaged;
  if (!s.packaged) notes.append(el("p", "muted", "Bu bilgisayardaki TgDisk geliştirme kurulumu: yeni sürümü kaynak koddan alın."));
  $("later").addEventListener("click", () => api().later());
  $("update-now").addEventListener("click", async () => {
    setError("");
    $("update-now").disabled = $("later").disabled = true;
    const prog = $("update-progress");
    prog.hidden = false;
    prog.textContent = "İndiriliyor...";
    const timer = setInterval(async () => {
      const p = await api().progress();
      if (p.text) prog.textContent = p.text;
    }, 500);
    const r = await api().update_now();
    clearInterval(timer);
    if (!r.ok) {
      prog.hidden = true;
      setError(r.error);
      $("update-now").disabled = $("later").disabled = false;
    }
  });
}

// ------------------------------------------------------------ P-0003 Toplu yükleme

function initBulk(s) {
  const l = s.limit || {};
  const files = (l.bekleyen_dosya || 0).toLocaleString("tr-TR");
  $("bulk-amount").textContent = `${gb(l.bekleyen_gb)}, ${files} dosya yüklenmeyi bekliyor. Son 24 saatte ${gb(l.bugun_gb)} yüklendi.`;
  $("bulk-limit").textContent = `${gb(l.sinir_gb)} / ${(l.sinir_dosya || 0).toLocaleString("tr-TR")} dosya`;
  $("bulk-eta").textContent = l.tahmini_gun > 1 ? `bu iş yaklaşık ${Math.ceil(l.tahmini_gun)} günde biter.` : "bu iş bir gün içinde biter.";
  const space = $("bulk-space");
  if (l.bos_yer_gb !== undefined && l.bos_yer_gb !== null) {
    space.textContent = `Bekleyen dosyaların durduğu diskte ${gb(l.bos_yer_gb)} boş yer var.`;
    space.className = l.bos_yer_gb < (l.bekleyen_gb || 0) * 0.2 + 5 ? "warn" : "muted";
  }
  $("bulk-safe").hidden = false;
  $("bulk-risk").hidden = false;
  if (l.mod === "risk") $("bulk-risk").textContent = "Riski alıyorum (seçili)";
  $("bulk-safe").addEventListener("click", () => api().choose("guvenli"));
  $("bulk-risk").addEventListener("click", () => api().choose("risk"));
}

// ------------------------------------------------------------ P-0004 Kapat

function initStop(s) {
  const d = s.drive || {};
  const drive = d.drive || "T:";
  $("stop-title").textContent = `${drive} sürücüsünü kapat`;
  const n = d.pending || 0;
  const l = s.limit || {};
  $("stop-pending").textContent = n
    ? (l.mod === "guvenli" && l.bekleyen_gb
      ? `${n} dosya Telegram'a gönderilmeyi bekliyor. O an yüklenen dosya bitince kapanır; kalanlar sürücü yeniden açılınca kaldığı yerden yüklenir.`
      : `${n} dosya Telegram'a gönderilmeyi bekliyor. Hepsi bitince kapanır; bu biraz sürebilir.`)
    : "Bekleyen yükleme yok; sürücü hemen kapanır.";
  $("stop-confirm").hidden = false;
  $("stop-confirm").addEventListener("click", () => api().stop_drive());
}

// ------------------------------------------------------------ açılış

window.addEventListener("pywebviewready", async () => {
  const s = await api().state();
  NAME = s.name || NAME;
  pane = document.querySelector(`section[data-pencere="${NAME}"]`);
  pane.hidden = false;
  document.body.dataset.pencere = NAME;
  if (!s.ok) { setError(s.error); return; }
  document.title = s.title;
  $("win-title").textContent = s.title.replace("TgDisk: ", "");
  $("win-kod").textContent = s.kod;
  $("win-version").textContent = `Sürüm ${s.version}`;
  const subs = {
    guncellemeler: "Neler değişti? Sürüm sürüm, en yeniden eskiye.",
    "yeni-surum": "Yeni sürümde neler var?",
    toplu: "Telegram hesabınızı korumak için",
    kapat: "Bekleyen yüklemeler bitince kapanır",
  };
  $("win-sub").textContent = subs[NAME] || "";
  if (NAME === "guncellemeler") await initLog();
  else if (NAME === "yeni-surum") await initUpdate(s);
  else if (NAME === "toplu") initBulk(s);
  else if (NAME === "kapat") initStop(s);
});
