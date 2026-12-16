"use strict";

const tg = window.Telegram && Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const initData = tg ? tg.initData : "";

const PERIODS = {day: "День", week: "Неделя", month: "Месяц", year: "Год", all: "Всё"};
const ICONS = {"Сверка": "⚖️", "Продукты": "🛒", "Кафе и рестораны": "☕", "Транспорт": "🚕", "Жильё": "🏠", "Здоровье": "💊",
  "Развлечения": "🎬", "Машина": "🚗", "Семья": "👨‍👩‍👧", "Дом и быт": "🛋️", "Красота и уход": "💈", "Одежда": "👕", "Связь": "📱", "Подарки": "🎁", "Образование": "📚", "Прочее": "🧾", "Доход": "💰", "Копилка": "🐷", "Из копилки": "🐷"};
const COLORS = {"Продукты": "#34a853", "Кафе и рестораны": "#f59e0b", "Транспорт": "#3b82f6", "Жильё": "#8b5cf6",
  "Здоровье": "#ef4444", "Машина": "#0d9488", "Семья": "#f43f5e", "Дом и быт": "#a16207", "Красота и уход": "#d946ef", "Развлечения": "#ec4899", "Одежда": "#14b8a6", "Связь": "#6366f1", "Подарки": "#f97316",
  "Образование": "#0ea5e9", "Прочее": "#94a3b8", "Доход": "#2fa35a", "Копилка": "#e879a9", "Из копилки": "#e879a9"};
const EXTRA = ["Доход", "Копилка", "Из копилки"];
const KIND_TITLE = {expense: "Расход", income: "Доход", saving: "В копилку", unsave: "Из копилки", adjust: "Сверка баланса"};
const MON = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

const S = {
  hide: localStorage.getItem("hideSums") === "1",
  page: "overview", period: "day", back: 0, custom: [], saved: {overview: {period: "day", back: 0}, history: {period: "month", back: 0}}, sum: null, cur: "₾", cats: [], today: null,
  view: {code: "GEL", symbol: "", rate: 1, source: ""},   // the main currency, as the server keeps it
  calc: {amount: "100", from: localStorage.getItem("calcFrom") || "USD", to: localStorage.getItem("calcTo") || "GEL"},
  rateTab: "fiat", rateIn: {fiat: localStorage.getItem("rateFiat") || "GEL", crypto: localStorage.getItem("rateCrypto") || "USD"},
  hist: {q: "", kind: "", category: "", from: "", to: "", min: "", max: "", adv: false, totals: null, items: [], more: false, loading: false}, currencies: null,
};

const $ = id => document.getElementById(id);

/* ---------- look: theme and colours the user picked, kept on this device ---------- */
const LOOK_PARTS = [["button", "Кнопки и вкладки"], ["hero", "Карточка баланса"], ["piggy", "Карточка копилки"], ["cards", "Таблички и списки"]];
const SWATCHES = [["#6a5cff", "фиолетовый"], ["#2f7bff", "синий"], ["#0fa3a3", "бирюзовый"], ["#22a355", "зелёный"], ["#ffc21a", "жёлтый"],
  ["#ff8a1f", "оранжевый"], ["#e5484d", "красный"], ["#e8559a", "розовый"], ["#4a4f5c", "графит"]];
const HEX = /^#[0-9a-f]{6}$/i;
const LOOK = (() => {
  let v = {}; try { v = JSON.parse(localStorage.getItem("look")) || {}; } catch (e) {}
  const out = {mode: ["light", "dark"].includes(v.mode) ? v.mode : "auto"};
  for (const [k] of LOOK_PARTS) out[k] = HEX.test(v[k]) ? v[k] : "";
  return out;
})();
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const toHex = c => "#" + c.map(x => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, "0")).join("");
const mix = (a, b, share) => toHex(rgb(a).map((x, i) => x + (rgb(b)[i] - x) * share));
const alpha = (hex, a) => "rgba(" + rgb(hex).join(",") + "," + a + ")";
const bright = hex => { const [r, g, b] = rgb(hex); return (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.62; };   // needs dark text
const gradient = hex => "linear-gradient(135deg, " + mix(hex, "#ffffff", .16) + " 0%, " + hex + " 55%, " + mix(hex, "#000000", .14) + " 100%)";
const onColor = hex => bright(hex) ? "#1b1b1f" : "#ffffff";

function applyLook() {
  const root = document.documentElement, st = root.style;
  if (LOOK.mode === "auto") delete root.dataset.theme; else root.dataset.theme = LOOK.mode;
  const system = tg && tg.colorScheme ? tg.colorScheme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  const dark = LOOK.mode === "auto" ? system : LOOK.mode === "dark";
  const set = (name, value) => value ? st.setProperty(name, value) : st.removeProperty(name);
  const b = LOOK.button, h = LOOK.hero, p = LOOK.piggy, c = LOOK.cards;
  // text of the chosen colour must stay readable on the page behind it
  const ink = b && (bright(b) && !dark ? mix(b, "#000000", .45) : !bright(b) && dark ? mix(b, "#ffffff", .3) : b);
  set("--brand", b && gradient(b)); set("--on-brand", b && onColor(b)); set("--accent", ink); set("--pick", ink);
  set("--pick-soft", b && alpha(b, .18)); set("--glow", b && "0 8px 22px " + alpha(b, .35));
  if (b) root.dataset.brand = "own"; else delete root.dataset.brand;   // «Мой путь» keeps its green only without one
  set("--hero", h && gradient(h)); set("--on-hero", h && onColor(h));
  set("--veil", h && (bright(h) ? "rgba(0,0,0,.09)" : "rgba(255,255,255,.19)")); set("--hero-glow", h && "0 8px 22px " + alpha(h, .35));
  set("--piggy", p && gradient(p)); set("--on-piggy", p && onColor(p)); set("--piggy-ink", p && (bright(p) ? mix(p, "#000000", .55) : p));
  set("--piggy-veil", p && (bright(p) ? "rgba(0,0,0,.09)" : "rgba(255,255,255,.24)")); set("--piggy-glow", p && "0 8px 22px " + alpha(p, .35));
  set("--card", c && mix(dark ? "#1c1c1f" : "#ffffff", c, dark ? .24 : .16));
  if (tg) {   // the Telegram header around the app follows the page
    const bg = LOOK.mode === "auto" ? "bg_color" : LOOK.mode === "dark" ? "#17171a" : "#ffffff";
    try { tg.setHeaderColor(bg); tg.setBackgroundColor(bg); } catch (e) {}
  }
}
function saveLook() { try { localStorage.setItem("look", JSON.stringify(LOOK)); } catch (e) {} applyLook(); }
function openLook() {
  openSheet(sh => {
    const draw = () => {
      sh.replaceChildren(el("div", "grab"), el("h3", "", "Оформление"), el("div", "label", "Тема"));
      const seg = el("div", "seg");
      for (const [k, v] of [["auto", "Как в Telegram"], ["light", "☀️ Светлая"], ["dark", "🌙 Тёмная"]]) {
        const btn = el("button", LOOK.mode === k ? "on" : "", v); btn.type = "button";
        btn.onclick = () => { LOOK.mode = k; haptic("tap"); saveLook(); draw(); };
        seg.append(btn);
      }
      sh.append(seg);
      for (const [part, title] of LOOK_PARTS) {
        const box = el("div", "swatches");
        const choose = hex => { LOOK[part] = hex; haptic("tap"); saveLook(); draw(); };
        const std = el("button", "sw" + (!LOOK[part] ? " on" : ""), "↺"); std.type = "button"; std.setAttribute("aria-label", "стандартный"); std.onclick = () => choose("");
        box.append(std);
        for (const [hex, name] of SWATCHES) {
          const sw = el("button", "sw" + (LOOK[part] === hex ? " on" : "")); sw.type = "button"; sw.setAttribute("aria-label", name);
          sw.style.background = hex; sw.onclick = () => choose(hex); box.append(sw);
        }
        const custom = LOOK[part] && !SWATCHES.some(x => x[0] === LOOK[part]);
        const own = el("label", "sw" + (custom ? " on" : ""), "🎨"), picker = input("color", LOOK[part] || "#6a5cff");
        if (custom) own.style.background = LOOK[part];
        picker.setAttribute("aria-label", "свой цвет"); picker.onchange = () => choose(picker.value);
        own.append(picker); box.append(own);
        sh.append(el("div", "label", title), box);
      }
      const reset = el("button", "btn ghost", "Вернуть как было"); reset.style.marginTop = "18px";
      reset.onclick = () => { LOOK.mode = "auto"; for (const [k] of LOOK_PARTS) LOOK[k] = ""; saveLook(); draw(); };
      sh.append(reset, el("div", "hint", "↺ — стандартный цвет, 🎨 — любой свой. Выбор запоминается на этом устройстве."));
    };
    draw();
  });
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
const plain = n => Number(n).toLocaleString("ru-RU", {maximumFractionDigits: Math.abs(n) < 1 ? 8 : 2});
const fmt = n => S.hide ? "•••" : plain(n);   // every sum of the user's money goes through here; rates and percents use plain
/* main currency: the server keeps every sum in lari; it is *shown* and *typed* in the chosen one */
const V = n => n / S.view.rate;
const round2 = n => Math.round(n * 100) / 100;
const L = n => S.view.code === "GEL" ? n : round2(n * S.view.rate);          // typed → lari
const shownNum = n => S.view.code === "GEL" ? n : round2(V(n));               // lari → into an input
const mainDefault = () => S.view.code === "GEL" ? "" : S.view.code;           // for pickers whose lari is ""
const isOwn = r => S.view.code !== "GEL" && r.currency === S.view.code;      // entered in the main currency: show it exactly
const setMain = m => { S.view = {code: m.code, symbol: m.symbol, rate: m.rate, source: m.source, broken: m.broken}; };
const vsym = () => S.view.code === "GEL" ? S.cur : S.view.symbol;
const money = n => fmt(V(n)) + " " + vsym();
const curName = c => c.symbol && c.symbol !== c.code ? c.symbol + " " + c.code : c.code;   // not «USDT USDT»
const color = c => COLORS[c] || "#94a3b8";
const haptic = t => { try { if (tg && tg.HapticFeedback) t === "tap" ? tg.HapticFeedback.selectionChanged() : tg.HapticFeedback.notificationOccurred(t); } catch (e) {} };

function niceDate(iso) {            // 2026-12-09 -> "9 дек"
  const [, m, d] = iso.split("-").map(Number);
  return d + " " + MON[m - 1];
}
function dayTitle(iso) {
  if (iso === S.today) return "Сегодня, " + niceDate(iso);
  if (S.today) {
    const y = new Date(S.today + "T00:00:00Z"); y.setUTCDate(y.getUTCDate() - 1);
    if (iso === y.toISOString().slice(0, 10)) return "Вчера, " + niceDate(iso);
  }
  return niceDate(iso) + " " + iso.slice(0, 4);
}

let toastTimer;
function toast(msg, actionLabel, action) {
  const t = $("toast"); t.replaceChildren(el("span", "", msg));
  if (actionLabel) {
    const b = el("button", "", actionLabel);
    b.onclick = () => { t.classList.remove("on"); action(); };
    t.append(b);
  }
  t.classList.add("on"); clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("on"), actionLabel ? 6000 : 2400);
}

async function api(path, opts = {}) {
  const r = await fetch(path, {...opts, headers: {"X-Init-Data": initData, "Content-Type": "application/json", ...(opts.headers || {})}});
  let data = {}; try { data = await r.json(); } catch (e) {}
  if (!r.ok) { const err = new Error(data.error || r.status); err.status = r.status; throw err; }
  return data;
}
const send = (method, path, body) => api(path, {method, body: body ? JSON.stringify(body) : undefined});

function fatal(err) {
  document.querySelector(".wrap").replaceChildren(el("div", "empty",
    err.status === 401 ? "Откройте приложение из Telegram через бота @Domkapitalbot" : "Не удалось загрузить данные. Потяните вниз и откройте заново."));
  $("sheetBg").classList.remove("on");
}

/* ---------- bottom sheet ---------- */
function openSheet(build) {
  const sh = $("sheet"); sh.replaceChildren(el("div", "grab")); build(sh);
  $("sheetBg").classList.add("on");
  if (tg && tg.BackButton) { tg.BackButton.show(); tg.BackButton.onClick(closeSheet); }
}
function closeSheet() {
  closePick();
  $("sheetBg").classList.remove("on");
  if (tg && tg.BackButton) { tg.BackButton.offClick(closeSheet); tg.BackButton.hide(); }
}
$("sheetBg").onclick = e => { if (e.target === $("sheetBg")) closeSheet(); };
document.addEventListener("keydown", e => { if (e.key === "Escape") closeSheet(); });

/* our own currency list instead of the phone's: ordinary money and crypto apart */
function closePick() { document.querySelectorAll(".pick-bg").forEach(x => x.remove()); }
/* Russian words people type for coins whose names are English */
const SEARCH_WORDS = {BTC: "биткоин биткойн", ETH: "эфир эфириум", USDT: "тезер юсдт", USDC: "юсдс", TON: "тон тонкоин",
  SOL: "солана сол", BNB: "бнб бинанс", XRP: "рипл", LTC: "лайткоин", DOGE: "доге догикоин", USD: "бакс",
  UZS: "сум сумы узбек", CNY: "юань китай", KZT: "тенге казах", GEL: "лари грузия", RUB: "рубль россия"};
/* money and crypto on separate tabs; the search looks through both, so long lists need no scrolling */
function openCurList(list, chosen, onPick) {
  closePick();
  const bg = el("div", "sheet-bg pick-bg on"), sh = el("div", "sheet picker");
  const head = el("div", "pickhead"), body = el("div");
  const search = input("search", "", {placeholder: "Поиск: доллар, евро, биткоин…", autocapitalize: "off"});
  search.className = "picksearch";
  const seg = el("div", "seg");
  let crypto = !!(list.find(c => c.code === chosen) || {}).crypto;
  const tabs = [["💵 Валюты", false], ["🪙 Крипта", true]].map(([title, isCrypto]) => {
    const b = el("button", "", title); b.type = "button";
    b.onclick = () => { haptic("tap"); crypto = isCrypto; search.value = ""; draw(); };
    seg.append(b); return [b, isCrypto];
  });
  const row = c => {
    const r = el("button", "rec cur" + (c.code === chosen ? " on" : "")); r.type = "button";
    const main = el("div", "main"); main.append(el("div", "d", c.name || c.code), el("div", "m", c.code));
    const mark = c.symbol && c.symbol.length <= 2 ? c.symbol : c.code[0];
    r.append(el("div", "ico" + (c.crypto ? " coin" : ""), mark), main, el("div", "tick", c.code === chosen ? "✓" : ""));
    r.onclick = () => { haptic("tap"); bg.remove(); onPick(c.code); };
    return r;
  };
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    tabs.forEach(([b, isCrypto]) => b.classList.toggle("on", !q && isCrypto === crypto));
    const part = list.filter(c => q ? [c.code, c.name, c.symbol, SEARCH_WORDS[c.code]].join(" ").toLowerCase().includes(q) : !!c.crypto === crypto);
    const card = el("div", "card flush"); part.forEach(c => card.append(row(c)));
    body.replaceChildren(part.length ? card : el("div", "empty", "Ничего не нашлось"));
    sh.scrollTop = 0;
  };
  search.oninput = draw;
  head.append(el("div", "grab"), search, seg); sh.append(head, body); draw();
  bg.onclick = e => { if (e.target === bg) bg.remove(); };
  bg.append(sh); document.body.append(bg);
  const on = sh.querySelector(".cur.on"); if (on) on.scrollIntoView({block: "nearest"});
}
/* looks like a select and has `.value` and `.onchange` like one; `base` is the value that stands for lari */
function curPicker(value, {base = "GEL", list = ensureCurrencies} = {}) {
  const b = el("button", "cursel"); b.type = "button";
  let v = value, items = [];
  const code = () => v === base ? "GEL" : v;
  const paint = () => {
    const c = items.find(x => x.code === code()) || {code: code(), symbol: code() === "GEL" ? S.cur : ""};
    b.textContent = (c.symbol && c.symbol !== c.code ? c.symbol + " " : "") + c.code;
  };
  Object.defineProperty(b, "value", {get: () => v, set: x => { v = x; paint(); }});
  const ready = list().then(l => { items = l; paint(); });
  b.onclick = async () => {
    await ready;
    openCurList(items, code(), picked => { b.value = picked === "GEL" ? base : picked; if (b.onchange) b.onchange(); });
  };
  paint(); return b;
}
function field(label, input, cls) {
  const l = el("label", "field" + (cls ? " " + cls : "")); l.append(el("span", "", label), input); return l;
}
function input(type, value, attrs = {}) {
  const i = el("input"); i.type = type; i.value = value ?? ""; Object.assign(i, attrs); return i;
}
/* ---------- own categories ---------- */
const BUILTIN_ICONS = {...ICONS};
const PALETTE = ["#e11d48", "#0d9488", "#7c3aed", "#ca8a04", "#2563eb", "#c026d3", "#65a30d", "#ea580c", "#0891b2", "#be123c", "#4f46e5", "#15803d"];
const ICON_SET = [
  ["Еда и напитки", "🍎 🥦 🍞 🥩 🐟 🧀 🍕 🍔 🌭 🥗 🍣 🍜 🍰 🍫 🍦 🍷 🍺 🥤 🧃 🍵"],
  ["Дом", "🛋️ 🛏️ 🚿 🧹 🧺 🧽 💡 🔌 💧 🔥 🔧 🔨 🪛 🪴 🖼️ 🔑 🧯 📦"],
  ["Семья и дети", "👶 🧸 🍼 🎒 🧒 👵 👨‍👩‍👧 💍 💐 🎂 🎓 🪁"],
  ["Питомцы", "🐶 🐱 🐠 🐦 🐹 🐰 🦴 🐾"],
  ["Транспорт и поездки", "🚗 🚌 🚇 🚲 🛴 🏍️ ⛽ 🅿️ 🛞 ✈️ 🚆 🚢 🏨 🧳 🗺️ 🏖️"],
  ["Покупки и красота", "👗 👟 👜 🕶️ ⌚ 💄 💅 💇 🧴 🪒 💎 🛍️"],
  ["Здоровье и спорт", "🦷 👓 💉 🩺 🧘 🏋️ ⚽ 🏀 🎾 🏊 🚴 🥊"],
  ["Отдых и хобби", "🎮 🎧 🎸 🎤 🎨 📷 🎲 🎣 🏕️ 🎟️ 🎭 🎳 🪩 🌱"],
  ["Работа и деньги", "💼 💻 🖨️ 📈 🏦 💳 🧮 ✏️ 📎 🧾 ⚖️ 🏛️"],
  ["Разное", "❤️ ⭐ 🎉 🙏 ⛪ 🤝 🚬 🌍 📮 🔔 ☂️ 🧩"],
];
function applyCustom(list) {
  if (!list) return;
  for (const c of S.custom) if (!list.some(x => x.name === c.name)) { delete ICONS[c.name]; delete COLORS[c.name]; }
  S.custom = list;
  for (const c of list) { ICONS[c.name] = c.icon; COLORS[c.name] = PALETTE[c.id % PALETTE.length]; }
}
const builtinNames = () => Object.keys(BUILTIN_ICONS).filter(n => !EXTRA.includes(n) && n !== "Из копилки");
async function reloadCategories() {
  const r = await api("/api/summary?period=day");
  applyCustom(r.custom_categories); S.cats = r.all_categories;
}
/* name + icon picker; icons already taken by other categories cannot be chosen again */
function catEditor(existing, onDone) {
  const box = el("div", "adv"), name = input("text", existing ? existing.name : "", {maxLength: 24, placeholder: "Например: Питомцы"});
  const words = input("text", existing ? existing.keywords : "", {placeholder: "корм, ветеринар", autocapitalize: "off"});
  const taken = new Set(Object.entries(ICONS).filter(([n]) => !existing || n !== existing.name).map(([, i]) => i));
  let icon = existing ? existing.icon : ICON_SET.flatMap(g => g[1].split(" ")).find(i => !taken.has(i));
  box.append(field("Название категории", name), field("Слова-подсказки через запятую (необязательно)", words));
  const lib = el("div", "iconlib");
  for (const [title, icons] of ICON_SET) {
    lib.append(el("div", "hint", title));
    const grid = el("div", "icons");
    for (const i of icons.split(" ")) {
      const b = el("button", i === icon ? "on" : "", i); b.type = "button"; b.disabled = taken.has(i);
      b.onclick = () => { lib.querySelectorAll("button").forEach(x => x.classList.remove("on")); b.classList.add("on"); icon = i; haptic("tap"); };
      grid.append(b);
    }
    lib.append(grid);
  }
  box.append(lib);
  const save = el("button", "btn", existing ? "Сохранить категорию" : "Создать категорию"); save.type = "button";
  save.onclick = async () => {
    if (!name.value.trim()) return toast("Введите название");
    save.disabled = true;
    try {
      const body = {name: name.value, icon, keywords: words.value};
      const saved = await send(existing ? "PATCH" : "POST", existing ? "/api/categories/" + existing.id : "/api/categories", body);
      await reloadCategories(); haptic("success"); onDone(saved);
    } catch (e) { toast(e.message === "duplicate" ? "Такая категория уже есть" : "Не получилось сохранить"); }
    finally { save.disabled = false; }
  };
  box.append(save);
  if (existing) {
    const del = el("button", "btn danger", "Удалить категорию"); del.type = "button"; let sure = false;
    del.onclick = async () => {
      if (!sure) { sure = true; del.textContent = "Точно удалить? Записи перейдут в «Прочее»"; return; }
      try { await send("DELETE", "/api/categories/" + existing.id); await reloadCategories(); haptic("success"); onDone(null); }
      catch (e) { toast("Не получилось удалить"); }
    };
    box.append(del);
  }
  return box;
}
function openCategories() {
  openSheet(sh => {
    sh.append(el("h3", "", "Категории"));
    const body = el("div"); sh.append(body);
    const list = () => {
      body.replaceChildren(el("div", "hint", "Свои категории"));
      const card = el("div", "card flush");
      if (!S.custom.length) card.append(el("div", "empty", "Своих категорий пока нет."));
      for (const c of S.custom) {
        const row = el("button", "rec"), ico = el("div", "ico", c.icon), main = el("div", "main");
        ico.style.background = color(c.name) + "26";
        main.append(el("div", "d", c.name), el("div", "m", c.keywords || "нажмите, чтобы изменить"));
        row.append(ico, main); row.onclick = () => edit(c); card.append(row);
      }
      const add = el("button", "btn", "＋ Новая категория"); add.onclick = () => edit(null);
      body.append(card, add, el("div", "hint", "Встроенные: " + builtinNames().map(n => BUILTIN_ICONS[n] + " " + n).join(", ")));
    };
    const edit = c => {
      const back = el("button", "more", "‹ К списку"); back.onclick = list;
      body.replaceChildren(back, catEditor(c, () => { list(); refresh(true); }));
    };
    reloadCategories().then(list).catch(() => toast("Не удалось загрузить"));
  });
}

function catChips(selected, onPick, list) {
  const box = el("div", "cats");
  for (const c of list || S.cats) {
    const b = el("button", c === selected ? "on" : ""); b.type = "button";
    b.append(el("span", "", ICONS[c] || "🧾"), el("span", "", c));
    b.onclick = () => { box.querySelectorAll("button").forEach(x => x.classList.remove("on")); b.classList.add("on"); onPick(c); haptic("tap"); };
    box.append(b);
  }
  const add = el("button", "newcat"); add.type = "button"; add.append(el("span", "", "＋"), el("span", "", "Новая"));
  add.onclick = () => {
    if (add.editor) { add.editor.remove(); add.editor = null; return; }
    add.editor = catEditor(null, saved => {
      add.editor.remove(); add.editor = null;
      const b = el("button"); b.type = "button"; b.append(el("span", "", saved.icon), el("span", "", saved.name));
      b.onclick = () => { box.querySelectorAll("button").forEach(x => x.classList.remove("on")); b.classList.add("on"); onPick(saved.name); };
      box.insertBefore(b, add); b.onclick(); toast("Категория создана");
    });
    box.after(add.editor);
  };
  box.append(add);
  return box;
}
const num = v => parseFloat(String(v).replace(/\s/g, "").replace(",", "."));

function repeatSelect() {
  const sel = el("select");
  for (const [v, t] of [["", "Не повторять"], ["week", "Каждую неделю"], ["month", "Каждый месяц"]]) sel.append(new Option(t, v));
  return sel;
}
function openRecurring() {
  openSheet(async sh => {
    sh.append(el("h3", "", "Повторяющиеся платежи"));
    const box = el("div", "card flush"); sh.append(box);
    sh.append(el("div", "hint", "Добавить: в форме новой записи выберите «Повторять», или напишите боту «каждый месяц 5 числа аренда 1200»."));
    const add = el("button", "btn", "＋ Добавить"); add.onclick = () => openAdd("expense"); sh.append(add);
    const load = async () => {
      let rules; try { rules = (await api("/api/recurring")).rules; } catch (e) { return toast("Не удалось загрузить"); }
      box.replaceChildren();
      if (!rules.length) box.append(el("div", "empty", "Пока ничего не повторяется."));
      for (const r of rules) {
        const row = el("div", "rec"), ico = el("div", "ico", ICONS[r.category] || "🔁"), main = el("div", "main");
        main.append(el("div", "d", r.description), el("div", "m", r.when + " · следующий " + niceDate(r.next_date)));
        const del = el("button", "viewdel", "✕"); del.setAttribute("aria-label", "Отключить");
        del.onclick = async () => { try { await send("DELETE", "/api/recurring/" + r.id); haptic("success"); toast("Отключено"); load(); } catch (e) { toast("Не получилось"); } };
        row.append(ico, main, el("div", "a", money(r.amount)), del); box.append(row);
      }
    };
    load();
  });
}

/* ---------- records ---------- */
function recRow(r, withDate) {
  const b = el("button", "rec");
  const ico = el("div", "ico", ICONS[r.category] || "🧾"); ico.style.background = color(r.category) + "26";
  const main = el("div", "main");
  const meta = el("div", "m", (withDate ? niceDate(r.date) : r.time) + " · " + r.category);
  if (r.currency) meta.append(" · ", el("span", "fx", fmt(r.orig_amount) + " " + r.symbol + " × " + plain(r.rate)));
  main.append(el("div", "d", r.description), meta);
  if (r.tags || r.note) main.append(el("div", "m tags", [r.tags.split(" ").filter(Boolean).map(t => "#" + t).join(" "), r.note].filter(Boolean).join(" · ")));
  // on the piggy page a deposit is a plus; everywhere else it is money leaving the balance
  const plus = r.kind === "adjust" ? r.amount > 0 : r.kind === "income" || r.kind === (S.page === "piggy" ? "saving" : "unsave");
  b.append(ico, main, el("div", "a" + (r.kind === "income" ? " pos" : ""), (plus ? "+" : "−") + (isOwn(r) ? fmt(Math.abs(r.orig_amount)) + " " + vsym() : money(Math.abs(r.amount)))));
  b.onclick = () => openEdit(r);
  return b;
}

async function removeRecord(r) {
  try {
    await send("DELETE", "/api/records/" + r.id);
    closeSheet(); haptic("success"); refresh(true);
    if (r.kind === "adjust") return toast("Сверка удалена");
    toast("Удалено", "Отменить", async () => {
      await send("POST", "/api/records", {amount: r.currency ? r.orig_amount : r.amount, currency: r.currency,
        rate: r.rate, usd_rate: r.usd_rate, envelope: r.envelope, description: r.description, category: r.category, kind: r.kind, date: r.date, time: r.time, tags: r.tags, note: r.note}).catch(() => toast("Не удалось вернуть"));
      refresh(true);
    });
  } catch (e) { toast("Не получилось удалить"); }
}
/* a history row with its own delete button: the first tap asks, the second deletes */
function binIcon() {
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), path = document.createElementNS(NS, "path");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", "M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13M10 11v5M14 11v5");
  svg.append(path); return svg;
}
function delRow(r, withDate) {
  const wrap = el("div", "recwrap"), del = el("button", "recdel");
  del.type = "button"; del.setAttribute("aria-label", "Удалить запись");
  let timer = null;
  const calm = () => { timer = null; del.replaceChildren(binIcon()); del.classList.remove("sure"); };
  del.append(binIcon());
  del.onclick = () => {
    if (!timer) { del.textContent = "Удалить?"; del.classList.add("sure"); haptic("tap"); timer = setTimeout(calm, 3000); return; }
    clearTimeout(timer); calm(); del.disabled = true; removeRecord(r).finally(() => del.disabled = false);
  };
  wrap.append(recRow(r, withDate), del); return wrap;
}

function allLine(box) {
  const line = el("label", "checkline"); line.append(box, el("span", "", "Вывел всё: остаток этой валюты списать"));
  return line;
}

function openEdit(r) {
  openSheet(sh => {
    sh.append(el("h3", "", KIND_TITLE[r.kind] || "Запись"));
    if (r.kind === "adjust") {
      sh.append(el("div", "hint", niceDate(r.date) + ": поправка " + (r.amount > 0 ? "+" : "−") + money(Math.abs(r.amount)) + ". Не считается ни расходом, ни доходом."));
      const gone = el("button", "btn danger", "Удалить сверку"); gone.onclick = () => removeRecord(r); sh.append(gone); return;
    }
    const own = isOwn(r), before = own ? r.orig_amount : shownNum(r.amount);
    const amount = input("text", before, {inputMode: "decimal"});
    const desc = input("text", r.description, {maxLength: 100});
    const date = input("date", r.date);
    let cat = r.category;
    const sale = r.kind === "unsave" && !!r.currency && !own;   // a coin or foreign money taken out of the piggy bank
    const got = sale ? input("text", "", {inputMode: "decimal", placeholder: plain(round2(shownNum(r.amount)))}) : null;
    const all = sale ? input("checkbox", "") : null;
    if (sale) sh.append(field("Получил на руки, " + vsym(), got, "big"), allLine(all), field("Описание", desc));
    else sh.append(field("Сумма, " + vsym(), amount, "big"), field("Описание", desc));
    let rate = null;
    if (sale) sh.append(el("div", "hint", "Выведено: " + fmt(r.orig_amount) + " " + r.symbol + " по " + plain(round2(r.rate)) + " " + S.cur + " за 1 " + r.symbol));
    else if (r.currency && !own) {
      rate = input("text", r.rate, {inputMode: "decimal"});
      sh.append(field("Исходная сумма: " + fmt(r.orig_amount) + " " + r.symbol + ". Курс (" + S.cur + " за 1 " + r.symbol + ")", rate));
    }
    sh.append(el("div", "hint", "Категория (можно перевести запись в «Доход» или «Копилку»)"));
    sh.append(catChips(cat, c => cat = c, [...S.cats, ...EXTRA]));
    sh.append(field("Дата", date));
    const tags = input("text", r.tags, {placeholder: "отпуск ремонт", autocapitalize: "off"});
    const note = input("text", r.note, {maxLength: 200});
    sh.append(field("Теги (через пробел)", tags), field("Заметка", note));
    const rep = repeatSelect();
    sh.append(field("Повторять эту запись", rep));
    const save = el("button", "btn", "Сохранить");
    save.onclick = async () => {
      const a = num(amount.value);
      if (!(a > 0)) return toast("Введите сумму больше нуля");
      const body = {};
      const newRate = rate ? num(rate.value) : null;
      if (rate && !(newRate > 0)) return toast("Введите курс больше нуля");
      if (sale && all.checked) body.all = true;
      if (sale && got.value.trim()) {
        if (!(num(got.value) > 0)) return toast("Введите, сколько получили");
        body.received = L(num(got.value));
      }
      else if (rate && newRate !== r.rate) body.rate = newRate;      // the server re-prices the original sum
      else if (!sale && a !== before) body.amount = own ? round2(a * r.rate) : L(a);
      if (desc.value.trim() && desc.value.trim().toLowerCase() !== r.description) body.description = desc.value.trim();
      if (cat !== r.category) body.category = cat;
      if (date.value && date.value !== r.date) body.date = date.value;
      if (tags.value.trim() !== r.tags) body.tags = tags.value;
      if (note.value.trim() !== r.note) body.note = note.value;
      if (!Object.keys(body).length && !rep.value) return closeSheet();
      try {
        if (Object.keys(body).length) await send("PATCH", "/api/records/" + r.id, body);
        if (rep.value) await send("POST", "/api/recurring", {record_id: r.id, period: rep.value});
        haptic("success"); closeSheet(); toast("Сохранено"); refresh(true); }
      catch (e) { toast("Не получилось сохранить"); }
    };
    const again = el("button", "btn ghost", "🔁 Повторить сегодня");
    again.onclick = async () => {
      try {
        await send("POST", "/api/records", {amount: r.currency ? r.orig_amount : r.amount, currency: r.currency, rate: r.rate,
          description: r.description, category: r.category, kind: r.kind, date: S.today, tags: r.tags, note: r.note});
        closeSheet(); haptic("success"); toast("Запись повторена"); refresh(true);
      } catch (e) { toast("Не получилось повторить"); }
    };
    const del = el("button", "btn danger", "Удалить запись");
    del.onclick = () => removeRecord(r);
    sh.append(save, again, del);
  });
}

function openAdd(presetKind) {
  openSheet(sh => {
    sh.append(el("h3", "", "Новая запись"));
    const mode = el("div", "seg"); mode.style.marginBottom = "12px";
    const body = el("div");
    const tabs = {text: el("button", "on", "Текстом"), form: el("button", "", "Формой")};
    mode.append(tabs.text, tabs.form);
    const show = m => { Object.entries(tabs).forEach(([k, b]) => b.classList.toggle("on", k === m)); body.replaceChildren(); m === "text" ? textMode(body) : formMode(body, presetKind); };
    tabs.text.onclick = () => show("text"); tabs.form.onclick = () => show("form");
    sh.append(mode, body); show(presetKind ? "form" : "text");
  });
}
function textMode(box) {
  const t = input("text", "", {placeholder: "кофе 8 · такси 12 и продукты 64", autocomplete: "off", enterKeyHint: "send"});
  box.append(field("Напишите как в чате", t));
  box.append(el("div", "hint", "Примеры: «вчера обед 350», «+50000 зарплата», «в копилку 100», «куртка 50 usd по курсу 2.7», «в копилку 0.01 btc», «такси 12 #отпуск (из аэропорта)», «каждый месяц 5 числа аренда 1200»"));
  const go = el("button", "btn", "Добавить");
  const submit = async () => {
    const text = t.value.trim(); if (!text) return;
    go.disabled = true;
    try {
      const r = await send("POST", "/api/records", {text});
      haptic("success"); closeSheet(); toast(r.shopping != null ? "Добавил в список покупок: " + r.shopping : r.added > 1 ? "Добавлено записей: " + r.added : "Добавлено"); refresh(true);
    } catch (e) {
      toast(e.message === "no_amounts" ? "Не нашёл сумму. Пример: кофе 8" : e.message === "no_rate" ? "Не нашёл курс валюты. Добавьте: «по курсу 2.7»" : "Не получилось добавить");
    } finally { go.disabled = false; }
  };
  go.onclick = submit; t.onkeydown = e => { if (e.key === "Enter") submit(); };
  box.append(go); setTimeout(() => t.focus(), 50);
}
async function ensureCurrencies() {
  if (!S.currencies) { try { S.currencies = (await api("/api/settings")).currencies; } catch (e) { S.currencies = []; } }
  return S.currencies;
}
function formMode(box, presetKind) {
  let kind = presetKind || "expense", cat = "Продукты";
  const seg = el("div", "seg four"); seg.style.marginBottom = "12px";
  const kinds = [["expense", "Расход"], ["income", "Доход"], ["saving", "В копилку"], ["unsave", "Из копилки"]];
  const kb = Object.fromEntries(kinds.map(([k, t]) => [k, el("button", k === kind ? "on" : "", t)]));
  Object.values(kb).forEach(b => seg.append(b));
  const amount = input("text", "", {inputMode: "decimal", placeholder: "0"});
  const amountField = field("Сумма, " + vsym(), amount, "big");
  const desc = input("text", "", {placeholder: "Например: кофе", maxLength: 100});
  const date = input("date", S.today || new Date().toISOString().slice(0, 10));
  const catBox = el("div"); const drawCats = () => { catBox.replaceChildren(el("div", "hint", "Категория"), catChips(cat, c => cat = c)); };
  drawCats();
  // currency: «₾» is the base; any other asks for a rate (optional, the market rate is filled in otherwise)
  const curSel = curPicker(S.view.code);
  const rate = input("text", "", {inputMode: "decimal", placeholder: "авто"});
  const rateField = field("Курс", rate); rateField.hidden = true;
  const curField = field("Валюта", curSel);
  const row = el("div", "rate-row"); row.append(curField, rateField);
  const got = input("text", "", {inputMode: "decimal", placeholder: "если знаете точно"});
  const all = input("checkbox", "");
  const sale = el("div"); sale.append(field("Получил на руки, " + vsym(), got), allLine(all));
  const isSale = () => kind === "unsave" && curSel.value !== "GEL" && curSel.value !== S.view.code;
  const drawSale = () => { sale.hidden = !isSale(); };
  const sym = () => { if (curSel.value === "GEL") return S.cur; if (curSel.value === S.view.code) return vsym(); const c = (S.currencies || []).find(x => x.code === curSel.value); return c ? c.symbol : curSel.value; };
  curSel.onchange = async () => {
    const foreign = curSel.value !== "GEL" && curSel.value !== S.view.code;
    rateField.hidden = !foreign; rate.value = ""; drawSale();
    amountField.firstChild.textContent = "Сумма, " + sym();
    if (!foreign) return;
    rateField.firstChild.textContent = "Курс: " + S.cur + " за 1 " + sym() + " (необязательно)";
    try { const r = await api("/api/rate?code=" + curSel.value); rate.placeholder = plain(r.rate) + " · " + r.source; }
    catch (e) { rate.placeholder = "введите курс"; }
  };
  if (S.trip && kind === "expense") { curSel.value = S.trip.code; curSel.onchange(); }
  const setKind = k => {
    kind = k; Object.entries(kb).forEach(([x, b]) => b.classList.toggle("on", x === k));
    drawSale(); catBox.hidden = k !== "expense"; desc.placeholder = k === "expense" ? "Например: кофе" : "Необязательно";
  };
  Object.entries(kb).forEach(([k, b]) => b.onclick = () => setKind(k));
  const tags = input("text", "", {placeholder: "отпуск ремонт", autocapitalize: "off"});
  const note = input("text", "", {maxLength: 200});
  const rep = repeatSelect();
  const save = el("button", "btn", "Сохранить");
  save.onclick = async () => {
    let a = num(amount.value);
    if (!(a > 0) && isSale() && all.checked) a = 1e-8;   // «everything»: the server knows how much that is
    if (!(a > 0)) return toast("Введите сумму больше нуля");
    const body = {amount: a, description: desc.value.trim(), category: cat, kind, date: date.value, tags: tags.value, note: note.value};
    if (rep.value) body.repeat = rep.value;
    if (isSale()) {
      if (all.checked) body.all = true;
      if (num(got.value) > 0) body.received = L(num(got.value));
    }
    if (curSel.value !== "GEL") { body.currency = curSel.value; const rv = num(rate.value); if (rv > 0) body.rate = rv; }
    save.disabled = true;
    try {
      await send("POST", "/api/records", body);
      haptic("success"); closeSheet(); toast("Добавлено"); refresh(true);
    } catch (e) { toast(e.message === "no_rate" ? "Не нашёл курс, введите его вручную" : "Не получилось добавить"); } finally { save.disabled = false; }
  };
  box.append(seg, amountField, row, sale, field("Описание (необязательно)", desc), catBox, field("Дата", date), field("Повторять", rep), field("Теги (необязательно)", tags), field("Заметка (необязательно)", note), save);
  setKind(kind);
  setTimeout(() => amount.focus(), 50);
}

/* ---------- overview ---------- */
function seriesCaption(period, key) {
  if (period === "year" || period === "all") { const [y, m] = key.split("-").map(Number); return MON[m - 1] + " " + y; }
  return niceDate(key);
}

/* «how much do you really have?»: cash and card are added up */
function openReconcile(balance) {
  openSheet(sh => {
    sh.append(el("h3", "", "Сверить баланс"), el("div", "hint", "Напишите, сколько денег есть на самом деле. Сейчас в приложении: " + plain(shownNum(balance)) + " " + vsym()));
    const cash = input("text", "", {inputMode: "decimal", placeholder: "0"}), card = input("text", "", {inputMode: "decimal", placeholder: "0"});
    const row = el("div", "rate-row"); row.append(field("Наличные, " + vsym(), cash), field("На карте, " + vsym(), card));
    const out = el("div", "calcres"), spent = input("checkbox", ""), check = el("label", "checkline");
    check.append(spent, el("span", "", "Это были траты: записать в расходы")); check.hidden = true;
    const total = () => cash.value.trim() || card.value.trim() ? (num(cash.value) || 0) + (num(card.value) || 0) : null;
    cash.oninput = card.oninput = () => {
      const t = total(), d = t == null ? null : round2(t - round2(shownNum(balance)));
      out.textContent = d == null ? "" : d ? "Разница: " + (d > 0 ? "+" : "−") + plain(Math.abs(d)) + " " + vsym() : "Всё сходится ✓";
      check.hidden = !(d < 0);
    };
    const save = el("button", "btn", "Сверить");
    save.onclick = async () => {
      const t = total();
      if (t == null || !(t >= 0)) return toast("Введите сумму");
      save.disabled = true;
      try { await send("POST", "/api/reconcile", {actual: round2(t - round2(shownNum(balance))) ? L(t) : balance, as_expense: !check.hidden && spent.checked}); haptic("success"); closeSheet(); toast("Баланс сверён"); refresh(true); }
      catch (e) { toast("Не получилось сверить"); } finally { save.disabled = false; }
    };
    sh.append(row, out, check, save);
  });
}
function eyeButton() {
  const b = el("button", "eye"); b.type = "button"; b.setAttribute("aria-label", S.hide ? "Показать суммы" : "Скрыть суммы");
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"); svg.setAttribute("viewBox", "0 0 24 24");
  const add = (tag, attrs) => { const n = document.createElementNS(ns, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); svg.append(n); };
  add("path", {d: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z"}); add("circle", {cx: 12, cy: 12, r: 3});
  if (S.hide) add("path", {d: "M4 4l16 16"});
  b.append(svg);
  b.onclick = () => { S.hide = !S.hide; try { localStorage.setItem("hideSums", S.hide ? "1" : "0"); } catch (e) {} haptic("tap"); refresh(); };
  return b;
}
/* a picture for each thing on the shopping list, by the first word that fits (order matters) */
const GOODS = [["болгарск|перец|перц", "🫑"], ["яйц|яиц", "🥚"], ["картош|картоф", "🥔"], ["лук", "🧅"], ["помидор|томат", "🍅"],
  ["огур", "🥒"], ["морков", "🥕"], ["чеснок", "🧄"], ["мят", "🌿"], ["зелен|петруш|укроп|кинз|салат|капуст|шпинат", "🥬"],
  ["имбир", "🫚"], ["баклажан", "🍆"], ["гриб|шампиньон", "🍄"], ["маргарин|сливочн|масло сливоч", "🧈"], ["масл", "🫗"],
  ["молок|кефир|мацон|лабне|йогурт|сметан|сливк|ряженк", "🥛"], ["творог|сыр", "🧀"], ["сахар|конфет", "🍬"], ["шоколад", "🍫"],
  ["фрукт|яблок", "🍎"], ["банан", "🍌"], ["лимон", "🍋"], ["апельсин|мандарин", "🍊"], ["виноград", "🍇"], ["клубник|ягод", "🍓"],
  ["филе|куриц|курин|кура", "🍗"], ["мяс|фарш|говядин|свинин", "🥩"], ["колбас|сосиск|ветчин", "🌭"], ["рыб|лосос|сельд", "🐟"],
  ["хлеб|лаваш|булк|батон", "🍞"], ["рис|греч|круп|овсян", "🍚"], ["макарон|спагетт|паста(?! )", "🍝"], ["мук", "🌾"], ["соль", "🧂"],
  ["кофе", "☕"], ["чай", "🍵"], ["сок", "🧃"], ["вод|лимонад|кола", "🥤"], ["пив|вин", "🍷"],
  ["порош|мыл|шампун|гель|чистящ|средств|паст", "🧴"], ["бумаг|салфет", "🧻"], ["корм", "🐾"]]
  .map(([words, icon]) => [new RegExp("(^|[^а-яё])(" + words + ")", "i"), icon]);
const goodsIcon = name => (GOODS.find(([re]) => re.test(name)) || [null, "🛍️"])[1];
const AMOUNT = "\\d+(?:[.,]\\d+)?", UNITS = "(?:шт|кг|гр|г|л|мл|пачк[аи]|пачек|уп|бут)";
const QTY = new RegExp("^(.+?)\\s+(?:(" + AMOUNT + ")\\s*(" + UNITS + ")|(" + UNITS + ")\\s*(" + AMOUNT + "))\\.?$", "i");
function splitQty(name) {                 // «Картошка кг 5» -> name + «5 кг» as a badge
  const m = QTY.exec(name);
  return m ? [m[1], (m[2] || m[5]) + " " + (m[3] || m[4])] : [name, ""];
}

async function openShopping() {
  let data;
  try { data = await api("/api/shopping"); } catch (e) { return toast("Не получилось открыть список"); }
  openSheet(sh => {
    const count = el("span", "shopcount"), bar = el("div", "fill"), track = el("div", "track");
    const title = el("div", "shoptitle"); title.append(el("h3", "", "🛒 Список покупок"), count);
    const head = el("div", "shophead"); track.append(bar); head.append(title, track);
    const add = el("textarea");
    Object.assign(add, {rows: 1, maxLength: 2000, placeholder: "Что купить? Можно списком"});
    const grow = () => { add.style.height = "auto"; add.style.height = Math.min(add.scrollHeight + 2, 132) + "px"; };
    const plus = el("button", "shopplus", "+"); plus.type = "button"; plus.setAttribute("aria-label", "Добавить");
    const entry = el("div", "shopadd"); entry.append(add, plus);
    const body = el("div"), foot = el("div", "shopfoot");
    const sum = input("text", "", {inputMode: "decimal", placeholder: "Потратили, " + data.currency});
    sum.setAttribute("aria-label", "Сколько потратили");
    const reload = async () => { data = await api("/api/shopping"); draw(); refresh(true); };
    const act = async job => { try { await job(); await reload(); } catch (e) { toast("Не получилось, попробуйте ещё раз"); } };
    add.oninput = grow;
    plus.onclick = () => {
      const text = add.value.trim(); if (!text) return add.focus();
      add.value = ""; grow(); haptic("tap"); act(() => send("POST", "/api/shopping", {text}));
    };
    const line = i => {
      const [name, qty] = splitQty(i.name);
      const row = el("div", "shoprow" + (i.done ? " done" : ""));
      const tick = el("button", "shopname"); tick.type = "button"; tick.setAttribute("aria-pressed", String(i.done));
      const label = el("span", "name", name);
      tick.append(el("span", "pic", goodsIcon(i.name)), label);
      if (qty) tick.append(el("span", "qty", qty));
      tick.append(el("span", "box", i.done ? "✓" : ""));
      tick.onclick = () => { haptic("tap"); act(() => send("PATCH", "/api/shopping/" + i.id, {done: !i.done})); };
      const del = el("button", "shopdel", "✕"); del.type = "button"; del.setAttribute("aria-label", "Убрать");
      del.onclick = () => act(() => send("DELETE", "/api/shopping/" + i.id));
      row.append(tick, del); return row;
    };
    const group = items => { const card = el("div", "card flush"); items.forEach(i => card.append(line(i))); return card; };
    const draw = () => {
      const left = data.items.filter(i => !i.done), got = data.items.filter(i => i.done);
      body.replaceChildren(); foot.replaceChildren();
      count.textContent = data.items.length ? got.length + " из " + data.items.length : "";
      track.hidden = !data.items.length;
      bar.style.width = data.items.length ? Math.round(got.length / data.items.length * 100) + "%" : "0";
      if (left.length) body.append(el("div", "label", "Купить · " + left.length), group(left));
      else {
        const calm = el("div", "shopempty");
        calm.append(el("div", "big", got.length ? "🎉" : "🛍️"), el("div", "", got.length ? "Всё куплено!" : "Список пуст. Впишите, что нужно купить."));
        body.append(calm);
      }
      if (got.length) {
        body.append(el("div", "label", "В корзине · " + got.length), group(got));
        const done = el("button", "btn", "Убрать");
        done.onclick = () => {
          const raw = sum.value.trim(), amount = raw ? num(raw) : null;
          if (raw && !(amount > 0)) return toast("Сумма не похожа на число");
          done.disabled = true;
          act(async () => { const r = await send("POST", "/api/shopping/bought", {amount: amount == null ? amount : L(amount)}); sum.value = ""; haptic("success"); toast(r.recorded ? "Записал в расходы" : "Убрал купленное"); });
        };
        sum.oninput = () => { done.textContent = sum.value.trim() ? "Записать" : "Убрать"; };
        sum.oninput(); foot.append(sum, done);
      }
      foot.hidden = !got.length;
    };
    sh.append(head, entry, body, foot);
    draw();
  });
}
function renderOverview(s, recent) {
  const root = $("page-overview"); root.replaceChildren();
  const hero = el("div", "card hero");
  const vb = el("button", "viewcur", vsym() + (vsym() === S.view.code ? "" : " " + S.view.code) + " ▾"); vb.onclick = openViewPicker; hero.append(vb);
  const bal = s.balance;
  const sumrow = el("div", "sumrow");
  sumrow.append(el("div", "big" + (bal < 0 && !S.hide ? " neg" : ""), (bal < 0 && !S.hide ? "−" : "") + money(Math.abs(bal))), eyeButton());
  const cap = el("div", "muted", "Баланс");
  if (bal < 0 && !S.hide) cap.append(el("span", "minus-badge", "в минусе"));
  hero.append(cap, sumrow);
  const span = s.period === "all" ? "За всё время" : s.back === 0 ? {day: "За сегодня", week: "За эту неделю", month: "За этот месяц", year: "За этот год"}[s.period] : "За " + s.label;
  hero.append(el("div", "muted spancap", span));
  const sub = el("div", "sub");
  const ex = el("span", "", "Расходы "); ex.append(el("b", "", "−" + money(s.expense)));
  const inc = el("span", "", "Доходы "); inc.append(el("b", "pos", "+" + money(s.income)));
  sub.append(ex, inc); hero.append(sub);
  if (s.prev && s.prev.expense > 0 && s.expense > 0) {
    const pct = (s.expense - s.prev.expense) / s.prev.expense * 100;
    const was = s.period === "day" && s.back === 0 ? "вчера" : "в периоде «" + s.prev.label + "»";
    const d = Math.round(pct) === 0 ? el("div", "delta muted", "Расходы примерно как " + was) : el("div", "delta " + (pct > 0 ? "neg" : "pos"),
      (pct > 0 ? "▲ на " : "▼ на ") + Math.abs(Math.round(pct)) + "% " + (pct > 0 ? "больше" : "меньше") + ", чем " + was);
    hero.append(d);
  } else if (s.prev && s.prev.expense === 0 && s.expense > 0) {
    hero.append(el("div", "delta muted", "В прошлом периоде расходов не было"));
  }
  const chips = el("div", "chips");
  if (s.avg_per_day) chips.append(el("span", "chip", "≈ " + money(Math.round(s.avg_per_day)) + " в день"));
  if (s.forecast) chips.append(el("span", "chip", "Прогноз на месяц: " + money(Math.round(s.forecast))));
  if (S.view.code !== "GEL") chips.append(el("span", "chip", "1 " + S.view.symbol + " = " + plain(S.view.rate) + " " + S.cur + " · " + S.view.source));
  if (S.view.broken) chips.append(el("span", "chip", "Курс " + S.view.broken + " сейчас недоступен, суммы в " + S.cur));
  if (chips.children.length) hero.append(chips);
  if (!s.back) {
    const acts = el("div", "heroacts");
    const check = el("button", "reconcile", "⚖️ Сверить баланс"); check.onclick = () => openReconcile(s.balance);
    const shop = el("button", "reconcile", "🛒 Покупки" + (s.shop_left ? " · " + s.shop_left : "")); shop.onclick = openShopping;
    acts.append(check, shop); hero.append(acts);
  }
  root.append(hero);
  if (s.trip) {
    const bar = el("button", "card tripbar"); bar.type = "button"; bar.onclick = openTrip;
    bar.append(el("span", "", tripTitle(s.trip)), el("b", "", money(s.trip.spent)));
    root.append(bar);
  }

  if (s.bills_due && s.bills_due.length) {
    root.append(el("div", "label", "Пора оплатить"));
    const card = el("div", "card flush");
    s.bills_due.slice(0, 4).forEach(b => card.append(billRow({...b, symbol: b.symbol || b.currency}))); root.append(card);
  }
  if (recent && recent.length) {
    root.append(el("div", "label", "Последние записи"));
    const rc = el("div", "card flush"); recent.forEach(r => rc.append(recRow(r, true))); root.append(rc);
    const all = el("button", "more", "Вся история");
    all.onclick = () => { S.hist.q = ""; S.hist.kind = ""; S.hist.category = ""; setPage("history", {period: "all", back: 0}); };
    root.append(all);
  }

  root.append(el("div", "label", "По категориям"));
  const cc = el("div", "card");
  if (!s.categories.length) cc.append(el("div", "empty", "Расходов за этот период нет. Напишите или скажите боту."));
  else {
    const legend = el("div", "legend");
    for (const c of s.categories) {
      const l = el("button", "leg"), ico = el("span", "ico", ICONS[c.name] || "🧾"); ico.style.background = color(c.name) + "26";
      const body = el("span", "body"), line = el("span", "line"), track = el("span", "track"), fill = el("i");
      line.append(el("span", "n", c.name), el("span", "v", money(c.amount)));
      fill.style.width = Math.max(c.share * 100, 2) + "%"; fill.style.background = color(c.name); track.append(fill);
      body.append(line, track);
      l.append(ico, body, el("span", "p", Math.round(c.share * 100) + "%"));
      l.onclick = () => { S.hist.category = c.name; S.hist.kind = "expense"; setPage("history", {period: S.period, back: S.back}); };
      legend.append(l);
    }
    cc.append(legend);
  }
  root.append(cc);

  if (s.tags && s.tags.length) {
    root.append(el("div", "label", "По тегам"));
    const card = el("div", "card"), box = el("div", "tagchips");
    for (const t of s.tags) {
      const b = el("button", "chip", "#" + t.name + " · " + money(t.amount));
      b.onclick = () => { S.hist.q = "#" + t.name; $("q").value = S.hist.q; S.hist.kind = ""; S.hist.category = ""; setPage("history", {period: S.period, back: S.back}); };
      box.append(b);
    }
    card.append(box); root.append(card);
  }

  if (s.series.length && s.series.some(x => x.amount > 0)) {
    root.append(el("div", "label", s.period === "year" || s.period === "all" ? "По месяцам" : "По дням"));
    const card = el("div", "card"), cap = el("div", "barcap", "Нажмите на столбец");
    const bars = el("div", "bars"), labels = el("div", "barlabels");
    const max = Math.max(...s.series.map(x => x.amount));
    s.series.forEach((x, i) => {
      const b = el("button", "bar" + (x.amount > 0 ? " has" : "")), fill = el("i");
      fill.style.height = Math.max(Math.sqrt(x.amount / max) * 100, 2) + "%"; b.append(fill);
      b.onclick = () => { bars.querySelectorAll(".bar").forEach(z => z.classList.remove("sel")); b.classList.add("sel");
        cap.textContent = seriesCaption(s.period, x.key) + ": " + money(x.amount); haptic("tap"); };
      bars.append(b);
      const showLabel = s.period !== "month" || i % 5 === 0 || i === s.series.length - 1;
      labels.append(el("span", "", showLabel ? x.label : ""));
    });
    card.append(cap, bars, labels); root.append(card);
  }

  if (s.top.length) {
    root.append(el("div", "label", "Самые крупные расходы"));
    const card = el("div", "card flush"); s.top.forEach(r => card.append(recRow(r, true))); root.append(card);
  }
}

/* ---------- history ---------- */
function renderFilters() {
  const f = $("filters"); f.replaceChildren();
  const kinds = el("div", "seg");
  for (const [k, v] of [["", "Все"], ["expense", "Расходы"], ["income", "Доходы"]]) {
    const b = el("button", S.hist.kind === k ? "on" : "", v);
    b.onclick = () => { S.hist.kind = k; if (k !== "expense" && k !== "") S.hist.category = ""; renderFilters(); loadHistory(true); };
    kinds.append(b);
  }
  const sel = el("select"); sel.append(new Option("🗂 Все категории", ""));
  for (const c of [...S.cats, "Доход"]) sel.append(new Option((ICONS[c] || "") + " " + c, c));
  sel.value = S.hist.category; sel.onchange = () => { S.hist.category = sel.value; loadHistory(true); };
  const h = S.hist, active = [h.from, h.to, h.min, h.max].some(Boolean);
  const tb = el("button", "flt" + (active || h.adv ? " on" : ""), "📅 Период" + (active ? " •" : ""));
  tb.onclick = () => { h.adv = !h.adv; renderFilters(); };
  const line = el("div", "fline"); line.append(sel, tb);
  f.append(kinds, line);
  renderAdv();
}
const shiftDay = (iso, d) => { const x = new Date(iso + "T00:00:00Z"); x.setUTCDate(x.getUTCDate() + d); return x.toISOString().slice(0, 10); };
function renderAdv() {
  const box = $("adv"), h = S.hist; box.replaceChildren();
  if (!h.adv) return;
  const panel = el("div", "adv");
  const from = input("date", h.from), to = input("date", h.to);
  const min = input("text", h.min, {inputMode: "decimal", placeholder: "от"}), max = input("text", h.max, {inputMode: "decimal", placeholder: "до"});
  const apply = () => { h.from = from.value; h.to = to.value; h.min = min.value.trim(); h.max = max.value.trim(); renderFilters(); loadHistory(true); };
  const quick = el("div", "quick"), t = S.today || new Date().toISOString().slice(0, 10);
  for (const [label, a, b] of [["Сегодня", t, t], ["Вчера", shiftDay(t, -1), shiftDay(t, -1)], ["7 дней", shiftDay(t, -6), t],
      ["30 дней", shiftDay(t, -29), t], ["Этот месяц", t.slice(0, 8) + "01", t]]) {
    const b2 = el("button", "", label); b2.type = "button";
    b2.onclick = () => { from.value = a; to.value = b; apply(); }; quick.append(b2);
  }
  panel.append(quick);
  const row = el("div", "two"); row.append(field("С даты", from), field("По дату", to)); panel.append(row);
  const row2 = el("div", "two"); row2.append(field("Сумма от, " + vsym(), min), field("Сумма до", max)); panel.append(row2);
  const acts = el("div", "actions");
  const ok = el("button", "", "Применить"), reset = el("button", "", "Сбросить"), csv = el("button", "", "📤 CSV");
  ok.onclick = apply;
  reset.onclick = () => { h.from = h.to = h.min = h.max = ""; renderFilters(); loadHistory(true); };
  csv.onclick = async () => {
    try { await send("POST", "/api/export", {from: from.value, to: to.value}); toast("Файл за период отправлен в чат с ботом"); }
    catch (e) { toast("Не получилось отправить"); }
  };
  acts.append(ok, reset, csv); panel.append(acts); box.append(panel);
}

async function loadHistory(reset, keep) {
  const h = S.hist; if (h.loading) return; h.loading = true;
  const limit = reset && keep ? Math.min(100, Math.max(30, h.items.length)) : 30;
  const p = new URLSearchParams({period: S.period, back: S.back, limit, skip: reset ? 0 : h.items.length});
  if (h.q) p.set("q", h.q); if (h.kind) p.set("kind", h.kind); if (h.category) p.set("category", h.category);
  if (h.from) p.set("from", h.from); if (h.to) p.set("to", h.to);
  if (num(h.min) >= 0) p.set("min", L(num(h.min))); if (num(h.max) >= 0) p.set("max", L(num(h.max)));
  try {
    const r = await api("/api/records?" + p);
    S.today = r.today || S.today;
    const items = (reset ? [] : h.items).concat(r.records);
    const sig = JSON.stringify([items, r.has_more, r.totals]);
    h.items = items; h.more = r.has_more; h.totals = r.totals;
    if (keep && sig === h.sig) return;
    h.sig = sig; renderHistory();
  } catch (e) { if (e.status === 401) fatal(e); else if (!keep) toast(e.message === "bad_date" ? "Дата «с» позже даты «по»" : "Не удалось загрузить записи"); }
  finally { h.loading = false; }
}

function renderBar() {
  const bar = $("hbar"), t = S.hist.totals; bar.replaceChildren();
  if (!t || !t.count) return;
  for (const [title, value, cls] of [["Записей", String(t.count), ""], ["Расходы", money(t.expense || 0), "neg"], ["Доходы", money(t.income || 0), "pos"]]) {
    const tile = el("div", "stat"); tile.append(el("small", "", title), el("b", cls, value)); bar.append(tile);
  }
}

function renderHistory() {
  renderBar();
  const box = $("hist"); box.replaceChildren(); const h = S.hist;
  if (!h.items.length) { box.append(el("div", "empty", h.q || h.kind || h.category || h.from || h.to || h.min || h.max ? "Ничего не найдено" : "Записей за этот период нет")); return; }
  let day = null, card = null, spent = 0, got = 0, sums = null;
  for (const r of h.items) {
    if (r.date !== day) {
      day = r.date; spent = got = 0;
      const head = el("div", "day"); sums = el("span", "daysums"); head.append(el("b", "", dayTitle(day)), sums);
      card = el("div", "card flush"); box.append(head, card);
    }
    if (r.kind === "expense") spent += r.amount;
    if (r.kind === "income") got += r.amount;
    sums.replaceChildren(...[spent ? el("span", "pill neg", "−" + money(spent)) : null, got ? el("span", "pill pos", "+" + money(got)) : null].filter(Boolean));
    card.append(delRow(r, false));
  }
  if (h.more) { const m = el("button", "more", "Показать ещё"); m.onclick = () => loadHistory(false); box.append(m); }
}

let qTimer;
$("q").addEventListener("input", e => { clearTimeout(qTimer); qTimer = setTimeout(() => { S.hist.q = e.target.value.trim(); loadHistory(true); }, 300); });

/* ---------- rates ---------- */
const QUOTES = ["USD", "GEL", "EUR", "CNY", "UZS", "RUB", "TRY", "UAH", "KZT", "AMD", "AZN", "GBP"];
const price = n => Number(n).toLocaleString("ru-RU", Math.abs(n) < 1 ? {maximumSignificantDigits: 4} : {maximumFractionDigits: 2});
/* the chosen quote currency: how many lari one unit costs and how to print it */
function quote(board, code) {
  const q = board && board.rates.find(r => r.code === code) || {code: "GEL", symbol: S.cur, value: 1};
  return {...q, show: n => price(n) + " " + q.symbol};
}
function quoteChips(board, chosen, onPick) {
  const line = el("div", "chipsline"), box = el("div", "chips");
  for (const code of QUOTES) {
    const c = board.rates.find(r => r.code === code); if (!c) continue;
    const b = el("button", code === chosen ? "on" : "", c.symbol === code ? code : c.symbol + " " + code); b.type = "button";
    b.onclick = () => { haptic("tap"); onPick(code); };
    box.append(b);
  }
  line.append(el("span", "lead", "Цены в"), box); return line;
}
function pickQuote(kind, code) {
  S.rateIn[kind] = code; localStorage.setItem(kind === "fiat" ? "rateFiat" : "rateCrypto", code); refresh();
}
/* converts as you type, any currency or coin into any other */
function calcCard(board) {
  const card = el("div", "card calc"), c = S.calc, result = el("div", "calcres"), one = el("div", "m");
  const amount = input("text", c.amount, {inputMode: "decimal", placeholder: "0"});
  const unit = code => board.rates.find(r => r.code === code);
  if (!unit(c.from)) c.from = board.rates[0].code;
  if (!unit(c.to)) c.to = board.rates[0].code;
  const picker = code => curPicker(code, {list: () => Promise.resolve(board.rates)});
  const from = picker(c.from), to = picker(c.to);
  const count = () => {
    c.amount = amount.value; c.from = from.value; c.to = to.value;
    localStorage.setItem("calcFrom", c.from); localStorage.setItem("calcTo", c.to);
    const a = unit(c.from), b = unit(c.to), n = num(c.amount), k = a.value / b.value;
    result.textContent = n >= 0 ? price(n * k) + " " + b.symbol : "—";
    one.textContent = "1 " + a.code + " = " + price(k) + " " + b.code;
  };
  const swap = el("button", "swap", "⇄"); swap.type = "button"; swap.setAttribute("aria-label", "Поменять местами");
  swap.onclick = () => { haptic("tap"); [from.value, to.value] = [to.value, from.value]; count(); };
  amount.oninput = count; from.onchange = to.onchange = count;
  const pair = el("div", "calcpair"); pair.append(from, swap, to);
  const out = el("div", "calcout"); out.append(result, one);
  const head = el("div", "calchead"), ico = el("span", "ico", "🧮"); head.append(ico, el("b", "", "Калькулятор"));
  card.append(head, amount, pair, out);
  count(); return card;
}
async function loadRates(quiet) {
  try {
    const board = await api("/api/rates");
    // the background refresh must not rebuild the page under the user's fingers
    if (quiet && document.activeElement && document.activeElement.closest(".calc")) return;
    const tab = S.rateTab, chosen = S.rateIn[tab], q = quote(board, chosen);
    const key = "rates|" + tab + chosen + JSON.stringify(board);
    if (quiet && key === S.lastKey) return;
    S.lastKey = key;
    const root = $("page-rates"); root.replaceChildren();
    const seg = el("div", "seg billseg");
    for (const [k, v] of [["fiat", "Валюты"], ["crypto", "Крипта"]]) {
      const b = el("button", tab === k ? "on" : "", v);
      b.onclick = () => { S.rateTab = k; refresh(); };
      seg.append(b);
    }
    const bell = el("div", "card flush");
    bell.append(linkSet("🔔", "#f59e0b", "Сигналы по курсу", "Напишу, когда цена дойдёт", () => openAlerts(board)));
    root.append(calcCard(board), bell, el("div", "label", "Курсы"), seg, quoteChips(board, q.code, code => pickQuote(tab, code)));
    const card = el("div", "card flush");
    for (const r of board.rates.filter(r => r.crypto === (tab === "crypto") && r.code !== q.code)) {
      const row = el("div", "rec"), main = el("div", "main"), right = el("div", "a");
      const lot = r.value / q.value < 0.001 ? 1000 : 1;   // «1000 сумов», not «0,00021»
      main.append(el("div", "d", r.name), el("div", "m", "за " + lot + " " + r.code));
      right.style.textAlign = "right"; right.append(document.createTextNode(q.show(r.value * lot / q.value)));
      if (r.change != null) {
        const ch = el("div", "m " + (r.change >= 0 ? "pos" : "neg"), (r.change >= 0 ? "▲ " : "▼ ") + plain(Math.abs(r.change)) + "% за сутки");
        ch.style.fontSize = "12px"; right.append(ch);
      }
      const ico = el("div", "ico coin" + (r.symbol.length > 1 ? " long" : ""), r.symbol);
      const tint = PALETTE[board.rates.indexOf(r) % PALETTE.length];
      ico.style.background = tint + "2e"; ico.style.color = tint;
      row.append(ico, main, right); card.append(row);
      row.onclick = () => openAlerts(board, r.code);   // tap a currency to be told about its price
    }
    if (!card.children.length) card.append(el("div", "empty", "Курсы сейчас недоступны, попробуйте чуть позже."));
    root.append(card, el("div", "hint", "Нажмите на валюту, чтобы поставить сигнал. " + (tab === "crypto" ? "Курсы CoinGecko, обновляются раз в 10 минут." : "Официальный курс Нацбанка Грузии; в других валютах пересчитан через лари.")));
  } catch (e) { if (!quiet || e.status === 401) fatal(e); }
}

/* ---------- what the bot understands ---------- */
const HELP = [
  ["💸 Траты и доходы", ["кофе 8", "такси 12 и продукты 64", "вчера обед 35", "+500 зарплата", "куртка 50 usd по курсу 2.7"],
    "Можно писать или говорить голосом. Метка и заметка: «такси 12 #отпуск (из аэропорта)»."],
  ["❓ Спросить", ["сколько ушло на такси в этом месяце?", "когда я последний раз платил за интернет?", "на что ушли деньги на прошлой неделе?", "на чём можно сэкономить?"]],
  ["🛒 Покупки", ["купить молоко, хлеб", "в список порошок", "список"],
    "Список без цен, в столбик или через запятую, добавится сам."],
  ["⚖️ Сверить баланс", ["на руках 11", "наличные 40, карта 25"]],
  ["🐷 Копилка", ["в копилку 100", "в копилку 0.01 btc", "из копилки 50"]],
  ["✉️ Конверты", ["новый конверт отпуск 2000", "в конверт отпуск 100", "из конверта отпуск 50"]],
  ["💱 Основная валюта", ["основная валюта доллар", "основная валюта лари"], "В ней всё показывается, и в ней считаются числа без названия валюты."],
  ["✈️ Поездка", ["поездка Ташкент сум", "поездка", "конец поездки"], "В поездке суммы без валюты считаются в местных деньгах."],
  ["🎁 Даты", ["день рождения мамы 18 декабря 1970", "праздник Новый год 01.01", "годовщина свадьбы 12.05.2015"], "Напомню за неделю и в сам день."],
  ["🤝 Долги", ["дал в долг Гиоргию 100 до пятницы", "занял у Нино 200", "Гиоргий вернул 40"]],
  ["📅 Оплаты и повторы", ["оплатить интернет 50 до 15 числа", "каждый месяц 5 числа аренда 1200"]],
  ["🔔 Сигналы по курсу", ["напиши, когда доллар поднимется выше 2,70", "сообщи, когда SOL будет выше 70"]],
  ["⌨️ Команды", ["/last", "/undo", "/stats", "/list", "/signals", "/backup"],
    "Последние записи, отмена, статистика, покупки, сигналы, копия данных."],
];
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) {                                       // some phones do not give the page the clipboard
    const area = el("textarea"); area.value = text; area.style.position = "fixed"; area.style.opacity = "0";
    document.body.append(area); area.select();
    let ok = false; try { ok = document.execCommand("copy"); } catch (x) {}
    area.remove(); return ok;
  }
}
function openHelp() {
  openSheet(sh => {
    sh.append(el("h3", "", "❓ Что умеет бот"), el("div", "hint", "Нажмите на пример: он скопируется, останется вставить в чат с ботом и отправить."));
    for (const [title, examples, note] of HELP) {
      const box = el("div", "examples");
      for (const text of examples) {
        const b = el("button", "example", text); b.type = "button";
        b.onclick = async () => { haptic("tap"); toast(await copyText(text) ? "Скопировано: " + text : "Не получилось скопировать"); };
        box.append(b);
      }
      sh.append(el("div", "label", title), box);
      if (note) sh.append(el("div", "hint", note));
    }
  });
}

/* ---------- rate alerts ---------- */
function openAlerts(board, preset) {
  const value = code => code === "GEL" ? 1 : (board.rates.find(r => r.code === code) || {}).value;
  const sign = code => code === "GEL" ? S.cur : (board.rates.find(r => r.code === code) || {}).symbol || code;
  openSheet(sh => {
    const code = el("select"), quoteSel = el("select");
    for (const r of board.rates.filter(r => r.code !== "GEL")) code.append(new Option(r.name + " (" + r.code + ")", r.code));
    for (const [k, v] of [["GEL", S.cur + " лари"], ["USD", "$ доллар"], ["EUR", "€ евро"]]) quoteSel.append(new Option(v, k));
    code.value = preset || (S.rateTab === "crypto" ? "BTC" : "USD");
    const target = input("text", "", {inputMode: "decimal", placeholder: "0"});
    const nowLine = el("div", "hint"), list = el("div", "card flush"), save = el("button", "btn", "Сообщить мне");
    const sync = () => {
      quoteSel.querySelector('[value="USD"]').disabled = code.value === "USD";
      quoteSel.querySelector('[value="EUR"]').disabled = code.value === "EUR";
      if (quoteSel.selectedOptions[0].disabled) quoteSel.value = "GEL";
      const now = value(code.value) / value(quoteSel.value);
      nowLine.textContent = now ? "Сейчас 1 " + code.value + " = " + price(now) + " " + sign(quoteSel.value) : "Курс сейчас недоступен";
    };
    const setCode = () => { quoteSel.value = (board.rates.find(r => r.code === code.value) || {}).crypto ? "USD" : "GEL"; sync(); };
    code.onchange = setCode; quoteSel.onchange = sync; setCode();
    const load = async () => {
      let data; try { data = await api("/api/alerts"); } catch (e) { return toast("Не удалось загрузить"); }
      list.replaceChildren();
      if (!data.alerts.length) list.append(el("div", "empty", "Сигналов пока нет."));
      for (const a of data.alerts) {
        const row = el("div", "rec"), main = el("div", "main");
        main.append(el("div", "d", a.code + (a.direction === "above" ? " выше " : " ниже ") + price(a.price) + " " + sign(a.quote)),
          el("div", "m", a.now ? "сейчас " + price(a.now) + " " + sign(a.quote) : ""));
        const del = el("button", "viewdel", "✕"); del.setAttribute("aria-label", "Убрать");
        del.onclick = async () => { try { await send("DELETE", "/api/alerts/" + a.id); load(); } catch (e) { toast("Не получилось"); } };
        main.firstChild.style.textTransform = "none";
        row.append(el("div", "ico", "🔔"), main, del); list.append(row);
      }
    };
    save.onclick = async () => {
      if (!(num(target.value) > 0)) return toast("Введите цену");
      try {
        await send("POST", "/api/alerts", {code: code.value, quote: quoteSel.value, price: num(target.value)});
        target.value = ""; haptic("success"); toast("Напишу в чат, когда курс дойдёт"); load();
      } catch (e) {
        toast(e.message === "too_many" ? "Слишком много сигналов, уберите лишние" : e.message === "same_price" ? "Это и есть текущий курс" : e.message === "no_rate" ? "Курс сейчас недоступен" : "Не получилось");
      }
    };
    const row = el("div", "rate-row"); row.append(field("Цена", target), field("В чём", quoteSel));
    sh.append(el("h3", "", "🔔 Сигналы по курсу"), field("За чем следить", code), nowLine, row, save,
      el("div", "hint", "Бот проверяет курс раз в 10 минут и пишет в чат один раз, когда цена дойдёт до вашей."),
      el("div", "label", "Жду"), list);
    load();
  });
}

/* ---------- main currency ---------- */
function openViewPicker() {
  openSheet(async sh => {
    sh.append(el("h3", "", "Основная валюта"));
    sh.append(el("div", "hint", "В ней показываются все суммы, и числа без названия валюты считаются в ней — здесь и в чате. Прежние записи не меняются: они пересчитываются по сегодняшнему курсу."));
    const all = await ensureCurrencies();
    const list = ["GEL", "USD", "EUR", "CNY", "UZS", "RUB", "TRY", "UAH", "KZT", "AMD", "AZN", "GBP"].map(code => all.find(c => c.code === code)).filter(Boolean);
    const box = el("div", "curlist");
    for (const c of list) {
      const b = el("button", "curopt" + (c.code === S.view.code ? " on" : "")); b.type = "button";
      b.append(el("span", "sym", c.symbol), el("span", "nm", c.name), el("span", "tick", c.code === S.view.code ? "✓" : ""));
      b.onclick = async () => {
        try {
          const r = await send("POST", "/api/settings", {main: c.code});
          setMain(r.main); S.lastKey = null; closeSheet(); haptic("success"); toast("Основная валюта: " + c.name); refresh();
        } catch (e) { toast("Не получилось сохранить"); }
      };
      box.append(b);
    }
    sh.append(box);
  });
}

/* ---------- users (owner only) ---------- */
function openUsers() {
  openSheet(sh => {
    sh.append(el("h3", "", "Пользователи"));
    const box = el("div", "card flush"); sh.append(box);
    const link = el("div");
    const invite = (mode, label, hint) => {
      const b = el("button", "btn", label);
      b.onclick = async () => {
        try {
          const r = await send("POST", "/api/invite", {mode});
          const field_ = input("text", r.link, {readOnly: true});
          const share = el("button", "btn ghost", "📨 Отправить в Telegram");
          share.onclick = () => {
            const url = "https://t.me/share/url?url=" + encodeURIComponent(r.link);
            if (tg && tg.openTelegramLink) tg.openTelegramLink(url); else window.open(url);
          };
          const copy = el("button", "btn ghost", "Скопировать ссылку");
          copy.onclick = async () => { try { await navigator.clipboard.writeText(r.link); toast("Ссылка скопирована"); } catch (e) { field_.select(); } };
          link.replaceChildren(field("Приглашение: " + r.mode_name + " · один раз, " + r.days + " дней", field_), share, copy);
        } catch (e) { toast("Не получилось создать приглашение"); }
      };
      sh.append(b, el("div", "hint", hint));
    };
    invite("shared", "➕ Пригласить в мой счёт", "Видит и добавляет ваши записи. Очистить историю не может.");
    invite("own", "➕ Пригласить с отдельным счётом", "Пользуется приложением сам, с нуля. Ваших данных не видит, вы не видите его.");
    sh.append(link);
    const load = async () => {
      let list; try { list = (await api("/api/members")).members; } catch (e) { return toast("Не удалось загрузить"); }
      box.replaceChildren();
      if (!list.length) box.append(el("div", "empty", "Пока доступ есть только у вас."));
      for (const m of list) {
        const row = el("div", "rec"), main = el("div", "main");
        main.append(el("div", "d", m.name), el("div", "m", m.mode_name));
        const del = el("button", "viewdel", "✕"); del.setAttribute("aria-label", "Отключить"); let sure = false;
        del.onclick = async () => {
          if (!sure) { sure = true; del.textContent = "Отключить?"; return; }
          try { await send("DELETE", "/api/members/" + m.id); toast("Доступ отключён"); load(); } catch (e) { toast("Не получилось"); }
        };
        row.append(el("div", "ico", "👤"), main, del); box.append(row);
      }
    };
    load();
  });
}

/* ---------- bills to pay ---------- */
function billRow(b, after) {
  const wrap = el("div", "bill"), row = el("button", "rec");
  const ico = el("div", "ico", ICONS[b.category] || "📅"); ico.style.background = color(b.category) + "26";
  const main = el("div", "main");
  const meta = el("div", "m");
  meta.append(el("span", "when" + (b.days_left < 0 ? " late" : b.days_left <= 3 ? " soon" : ""), b.when),
    " " + niceDate(b.due_date) + (b.repeat && b.period ? " · " + b.repeat : ""));
  main.append(el("div", "d", b.name), meta);
  const sum = b.currency ? fmt(b.amount) + " " + (isOwn(b) ? vsym() : b.symbol || b.currency) : money(b.amount);
  row.append(ico, main); row.onclick = () => openBill(b, after);
  const side = el("div", "billside");
  const pay = el("button", "paybtn", "✓ Оплатил"); pay.onclick = () => payBill(b, null, after);
  side.append(el("div", "a", sum), pay);
  wrap.append(row, side); return wrap;
}
async function payBill(b, amount, after) {
  try {
    const r = await send("POST", "/api/bills/" + b.id + "/pay", {due: b.due_date, amount});
    haptic("success"); closeSheet();
    toast("Записано в расходы" + (r.next ? ". Следующий срок " + niceDate(r.next) : ""));
  } catch (e) { toast(e.status === 409 ? "Уже отмечено" : e.message === "no_rate" ? "Не узнал курс валюты" : "Не получилось"); }
  (after || (() => refresh(true)))();
}
function openBill(b, after) {
  const done = after || (() => refresh(true));
  openSheet(sh => {
    sh.append(el("h3", "", b ? "Оплата" : "Новая оплата"));
    const name = input("text", b ? b.name : "", {maxLength: 60, placeholder: "Например: интернет"});
    const amount = input("text", b ? b.amount : "", {inputMode: "decimal", placeholder: "0"});
    const cur = curPicker(b ? b.currency || "" : mainDefault(), {base: ""});
    const date = input("date", b ? b.due_date : (S.today || new Date().toISOString().slice(0, 10)));
    const rep = el("select");
    for (const [v, t] of [["", "Разово"], ["month", "Каждый месяц"], ["week", "Каждую неделю"], ["year", "Каждый год"]]) rep.append(new Option(t, v));
    rep.value = b ? b.period : "month";
    let cat = b ? b.category : "Прочее";
    const row = el("div", "rate-row"); row.append(field("Сумма", amount), field("Валюта", cur));
    sh.append(field("Что оплатить", name), row);
    const row2 = el("div", "rate-row"); row2.append(field("Когда", date), field("Повторять", rep)); sh.append(row2);
    sh.append(el("div", "hint", "Категория расхода"), catChips(cat, c => cat = c));
    const save = el("button", "btn", b ? "Сохранить" : "Добавить в список");
    save.onclick = async () => {
      if (!name.value.trim()) return toast("Напишите, что оплатить");
      if (!(num(amount.value) > 0)) return toast("Введите сумму больше нуля");
      if (!date.value) return toast("Выберите дату");
      const body = {name: name.value, amount: num(amount.value), currency: cur.value, due_date: date.value, period: rep.value, category: cat};
      try { await send(b ? "PATCH" : "POST", b ? "/api/bills/" + b.id : "/api/bills", body); haptic("success"); closeSheet(); toast("Сохранено"); done(); }
      catch (e) { toast("Не получилось сохранить"); }
    };
    if (b) {
      const pay = el("button", "btn", "✓ Оплатил эту сумму");
      pay.onclick = () => num(amount.value) > 0 ? payBill(b, num(amount.value), done) : toast("Введите сумму");
      const del = el("button", "btn danger", "Убрать из списка");
      del.onclick = async () => { try { await send("DELETE", "/api/bills/" + b.id); closeSheet(); toast("Убрано"); done(); } catch (e) { toast("Не получилось"); } };
      save.className = "btn ghost"; sh.append(pay, save, del);
    } else sh.append(save);
  });
}
/* a row of figures at the top of a page: [title, value, "pos" | "neg" | ""] */
function statRow(items) {
  const box = el("div", "hbar stats" + items.length);
  for (const [title, value, cls] of items) { const tile = el("div", "stat"); tile.append(el("small", "", title), el("b", cls || "", value)); box.append(tile); }
  return box;
}
function emptyCard(icon, text) {
  const box = el("div", "card blank"); box.append(el("div", "bigico", icon), el("div", "", text)); return box;
}
function tinted(icon, tint) { const i = el("div", "ico", icon); i.style.background = tint + "2e"; return i; }
function billsSwitch() {
  const seg = el("div", "seg billseg");
  for (const [k, v] of [["bills", "📅 Оплаты"], ["debts", "🤝 Долги"], ["events", "🎁 Даты"]]) {
    const b = el("button", (S.billsTab || "bills") === k ? "on" : "", v);
    b.onclick = () => { S.billsTab = k; S.lastKey = null; loadBills(); };
    seg.append(b);
  }
  return seg;
}
function debtRow(d) {
  const wrap = el("div", "bill"), row = el("button", "rec"), mine = d.direction === "me";
  const main = el("div", "main");
  const meta = el("div", "m");
  if (d.due_date) meta.append(el("span", "when" + (d.days_left < 0 ? " late" : d.days_left <= 3 ? " soon" : ""), d.when), " " + niceDate(d.due_date));
  else meta.textContent = "без срока";
  main.append(el("div", "d", d.person), meta);
  row.append(tinted(mine ? "📤" : "📥", mine ? "#ef4444" : "#22c55e"), main); row.onclick = () => openDebt(d);
  const side = el("div", "billside");
  side.append(el("div", "a", d.currency ? fmt(d.remaining) + " " + d.symbol : money(d.remaining)));
  const done = el("button", "paybtn", mine ? "✓ Отдал" : "✓ Вернули"); done.onclick = () => repayDebt(d, null);
  side.append(done); wrap.append(row, side); return wrap;
}
async function repayDebt(d, amount) {
  try { await send("POST", "/api/debts/" + d.id + "/repay", {remaining: d.remaining, amount}); haptic("success"); closeSheet(); toast("Отмечено, баланс обновлён"); }
  catch (e) { toast(e.status === 409 ? "Уже отмечено" : "Не получилось"); }
  refresh(true);
}
function openDebt(d) {
  openSheet(sh => {
    if (d) {
      // a debt kept in lari is read and typed in the main currency
      const left = d.currency ? d.remaining : shownNum(d.remaining), sign = d.currency ? (isOwn(d) ? vsym() : d.symbol) : vsym();
      sh.append(el("h3", "", d.person), el("div", "hint", (d.direction === "me" ? "Вы должны " : "Вам должны ") + fmt(left) + " " + sign));
      const part = input("text", left, {inputMode: "decimal"}); sh.append(field("Сколько вернули сейчас, " + sign, part, "big"));
      const ok = el("button", "btn", "✓ Отметить возврат");
      ok.onclick = () => num(part.value) > 0 ? repayDebt(d, d.currency ? num(part.value) : num(part.value) >= left ? d.remaining : L(num(part.value))) : toast("Введите сумму");
      const del = el("button", "btn danger", "Удалить долг (как будто его не было)");
      del.onclick = async () => { try { await send("DELETE", "/api/debts/" + d.id); closeSheet(); toast("Удалено, баланс пересчитан"); refresh(true); } catch (e) { toast("Не получилось"); } };
      sh.append(ok, del); return;
    }
    sh.append(el("h3", "", "Новый долг"));
    let dir = "them";
    const seg = el("div", "seg"); seg.style.marginBottom = "12px";
    for (const [k, v] of [["them", "Дал я (мне должны)"], ["me", "Взял я (я должен)"]]) {
      const b = el("button", k === dir ? "on" : "", v); b.type = "button";
      b.onclick = () => { dir = k; seg.querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b)); };
      seg.append(b);
    }
    const person = input("text", "", {maxLength: 40, placeholder: "Имя"});
    const amount = input("text", "", {inputMode: "decimal", placeholder: "0"});
    const cur = curPicker(mainDefault(), {base: ""});
    const due = input("date", "");
    const row = el("div", "rate-row"); row.append(field("Сумма", amount), field("Валюта", cur));
    const moved = el("input"); moved.type = "checkbox"; moved.checked = true;
    const check = el("label", "checkline"); check.append(moved, el("span", "", "Деньги прошли сейчас: изменить баланс"));
    sh.append(seg, field("Кто", person), row, field("Вернуть до (необязательно)", due), check);
    const save = el("button", "btn", "Записать");
    save.onclick = async () => {
      if (!person.value.trim()) return toast("Напишите имя");
      if (!(num(amount.value) > 0)) return toast("Введите сумму больше нуля");
      try {
        await send("POST", "/api/debts", {direction: dir, person: person.value, amount: num(amount.value), currency: cur.value, due_date: due.value || null, moved: moved.checked});
        haptic("success"); closeSheet(); toast("Долг записан"); refresh(true);
      } catch (e) { toast(e.message === "no_rate" ? "Не узнал курс валюты" : "Не получилось записать"); }
    };
    sh.append(save);
  });
}
async function loadDebts(quiet) {
  const r = await api("/api/debts");
  S.cur = r.currency;
  const key = "debts|" + JSON.stringify(r);
  if (quiet && key === S.lastKey) return;
  S.lastKey = key;
  const root = $("page-bills"); root.replaceChildren(billsSwitch());
  const add = el("button", "btn", "＋ Записать долг"); add.onclick = () => openDebt(null); root.append(add);
  if (r.debts.length) root.append(statRow([["Вам должны", money(r.owed_to_me), "pos"], ["Вы должны", money(r.i_owe), "neg"]]));
  for (const [title, dir] of [["Вам должны", "them"], ["Вы должны", "me"]]) {
    const items = r.debts.filter(d => d.direction === dir); if (!items.length) continue;
    root.append(el("div", "label", title));
    const card = el("div", "card flush"); items.forEach(d => card.append(debtRow(d))); root.append(card);
  }
  if (!r.debts.length) root.append(emptyCard("🤝", "Долгов нет. Можно написать в чат: «дал в долг Гиоргию 100 до пятницы» или «занял у Нино 200»."));
  root.append(el("div", "hint", "Долг меняет баланс, но не считается ни расходом, ни доходом."));
}
async function loadBills(quiet) {
  try {
    await ensureCategories();
    if (S.billsTab === "debts") return await loadDebts(quiet);
    if (S.billsTab === "events") return await loadEvents(quiet);
    const r = await api("/api/bills");
    S.cur = r.currency;
    const key = "bills|" + JSON.stringify(r);
    if (quiet && key === S.lastKey) return;
    S.lastKey = key;
    const root = $("page-bills"); root.replaceChildren(billsSwitch());
    const add = el("button", "btn", "＋ Добавить оплату"); add.onclick = () => openBill(null);
    root.append(add);
    if (r.bills.length) {
      const late = r.bills.filter(b => b.days_left < 0).length;
      root.append(statRow([["За 30 дней", money(r.month_total || 0)], ["В списке", String(r.bills.length)], ["Просрочено", String(late), late ? "neg" : ""]]));
    }
    const groups = [["Просрочено", b => b.days_left < 0], ["Ближайшие 7 дней", b => b.days_left >= 0 && b.days_left <= 7], ["Позже", b => b.days_left > 7]];
    for (const [title, test] of groups) {
      const items = r.bills.filter(test); if (!items.length) continue;
      root.append(el("div", "label", title));
      const card = el("div", "card flush"); items.forEach(b => card.append(billRow(b))); root.append(card);
    }
    if (!r.bills.length) root.append(emptyCard("🧾", "Список пуст. Добавьте аренду, интернет, коммуналку, кредит — бот напомнит о сроке."));
    root.append(el("div", "hint", "Бот напомнит в чате за день и в день оплаты. «✓ Оплатил» записывает расход и переносит срок на следующий раз."));
  } catch (e) { if (!quiet || e.status === 401) fatal(e); }
}
async function ensureCategories() {
  if (!S.cats.length) { const r = await api("/api/summary?period=day"); S.cats = r.all_categories; S.today = r.today; applyCustom(r.custom_categories); }
}

/* ---------- piggy bank ---------- */
async function loadPiggy(quiet) {
  try {
    const [sum, rec, board, env] = await Promise.all([api("/api/piggy"), api("/api/records?kind=saving&period=all&limit=100"),
      api("/api/rates").catch(() => null), api("/api/envelopes")]);
    S.cur = sum.currency; S.cats = sum.all_categories; S.today = sum.today; applyCustom(sum.custom_categories);
    const key = "piggy|" + S.rateIn.crypto + JSON.stringify([sum, rec, board, env]);
    if (quiet && key === S.lastKey) return;
    S.lastKey = key;
    const root = $("page-piggy"); root.replaceChildren();
    const hero = el("div", "card hero piggy-hero");
    hero.append(el("div", "pig", "🐷"), el("div", "big", money(sum.worth)), el("div", "muted", "сейчас в копилке"));
    const acts = el("div", "piggy-actions");
    const put = el("button", "btn", "＋ Пополнить"), take = el("button", "btn ghost", "− Снять");
    put.onclick = () => openAdd("saving"); take.onclick = () => openAdd("unsave");
    acts.append(put, take); hero.append(acts); root.append(hero);
    root.append(el("div", "label", "Цель"), goalCard(sum.goal));
    envelopeBlock(root, env.envelopes);
    const foreign = sum.holdings.filter(h => h.code !== "GEL");
    if (foreign.length) {
      root.append(el("div", "label", "Состав и курсы"));
      const chosen = quote(board, S.rateIn.crypto);
      if (board) root.append(quoteChips(board, chosen.code, code => pickQuote("crypto", code)));
      const hc = el("div", "card flush");
      for (const h of foreign) {
        // a holding is never priced in itself: dollars viewed «in dollars» are shown in lari
        const q = h.code === chosen.code ? quote(board, "GEL") : chosen;
        const inQ = lari => lari / q.value;
        // in dollars the purchase keeps the dollar rate of its own day
        const paid = q.code === "USD" && h.cost_usd != null ? h.cost_usd : inQ(h.cost);
        const gain = h.value != null ? inQ(h.value) - paid : 0;
        const row = el("div", "rec"), main = el("div", "main");
        main.append(el("div", "d", fmt(h.qty) + " " + curName(h)),
          el("div", "m", (h.rate ? "курс " + q.show(inQ(h.rate)) + " · " + h.source : "курс сейчас недоступен") + " · вложено " + q.show(paid)));
        const right = el("div", "a"); right.style.textAlign = "right";
        if (h.value != null) {
          right.append(document.createTextNode(q.show(inQ(h.value))));
          const p = el("div", "m " + (gain >= 0 ? "pos" : "neg"), (gain >= 0 ? "+" : "−") + q.show(Math.abs(gain)));
          p.style.fontSize = "12px"; right.append(p);
        } else right.textContent = "—";
        const ico = tinted(h.symbol, PALETTE[hc.children.length % PALETTE.length]);
        ico.classList.add("coin"); if (h.symbol.length > 1) ico.classList.add("long"); ico.style.color = PALETTE[hc.children.length % PALETTE.length];
        row.append(ico, main, right); hc.append(row);
      }
      root.append(hc);
    }
    root.append(el("div", "label", "История копилки"));
    const card = el("div", "card flush");
    if (!rec.records.length) card.append(el("div", "empty", "Пока пусто. В чате можно написать «в копилку 100» или «копилка 0.01 btc» (курс подставится сам) или «копилка 50 usd по курсу 2.7»."));
    rec.records.forEach(r => card.append(delRow(r, true)));
    root.append(card);
    if (rec.has_more) root.append(el("div", "hint", "Показаны последние 100 операций."));
  } catch (e) { if (!quiet || e.status === 401) fatal(e); }
}

/* envelopes: named parts of the piggy bank */
function envelopeBlock(root, list) {
  root.append(el("div", "label", "Конверты"));
  if (list.length) {
    const card = el("div", "card flush");
    for (const v of list) {
      const row = el("button", "envrow"); row.type = "button"; row.onclick = () => openEnvelope(v);
      const body = el("div", "body"), top = el("div", "line");
      top.append(el("span", "n", v.name), el("b", "", money(v.saved)));
      body.append(top); row.append(tinted("✉️", PALETTE[v.id % PALETTE.length]), body);
      if (v.target) {
        const tr = el("div", "track"), f = el("div", "fill"); f.style.width = Math.min(100, v.saved / v.target * 100) + "%";
        tr.append(f); body.append(tr, el("div", "note", v.saved >= v.target ? "Собрано 🎉" : "из " + money(v.target) + " · осталось " + money(v.target - v.saved)));
      }
      card.append(row);
    }
    root.append(card);
  }
  const add = el("button", "btn ghost", "＋ Новый конверт"); add.style.marginTop = "8px"; add.onclick = () => openEnvelope(null);
  root.append(add);
}
function openEnvelope(v) {
  openSheet(sh => {
    if (!v) {
      sh.append(el("h3", "", "Новый конверт"));
      const name = input("text", "", {maxLength: 30, placeholder: "Отпуск, телефон, подарок"});
      const target = input("text", "", {inputMode: "decimal", placeholder: "можно пропустить"});
      const save = el("button", "btn", "Создать");
      save.onclick = async () => {
        const t = target.value.trim() ? num(target.value) : 0;
        if (!name.value.trim()) return toast("Напишите название");
        if (!(t >= 0)) return toast("Цель не похожа на число");
        try { await send("POST", "/api/envelopes", {name: name.value, target: L(t)}); haptic("success"); closeSheet(); refresh(true); }
        catch (e) { toast(e.message === "exists" ? "Такой конверт уже есть" : "Не получилось"); }
      };
      sh.append(field("Название", name), field("Сколько нужно, " + vsym(), target), save); return;
    }
    sh.append(el("h3", "", "✉️ " + v.name), el("div", "hint", "Сейчас в конверте: " + money(v.saved) + (v.target ? " из " + money(v.target) : "")));
    const amount = input("text", "", {inputMode: "decimal", placeholder: "0"});
    const move = async put => {
      if (!(num(amount.value) > 0)) return toast("Введите сумму больше нуля");
      try { await send("POST", "/api/envelopes/" + v.id + "/move", {amount: !put && num(amount.value) >= round2(shownNum(v.saved)) && v.saved > 0 ? v.saved : L(num(amount.value)), put}); haptic("success"); closeSheet(); refresh(true); }
      catch (e) { toast(e.message === "not_enough" ? "В конверте столько нет" : "Не получилось"); }
    };
    const put = el("button", "btn", "＋ Положить"), take = el("button", "btn ghost", "− Достать");
    put.onclick = () => move(true); take.onclick = () => move(false);
    const del = el("button", "btn danger", "Убрать конверт (деньги останутся в копилке)");
    del.onclick = async () => { try { await send("DELETE", "/api/envelopes/" + v.id); closeSheet(); refresh(true); } catch (e) { toast("Не получилось"); } };
    sh.append(field("Сумма, " + vsym(), amount, "big"), put, take, del);
  });
}

/* ---------- trip mode ---------- */
const tripTitle = t => "✈️ " + t.name + " · " + t.symbol;
function openTrip() {
  openSheet(sh => {
    const t = S.trip;
    if (t) {
      sh.append(el("h3", "", tripTitle(t)),
        el("div", "hint", "Дней: " + t.days + " · трат: " + t.count + " · всего " + money(t.spent) + (t.local ? " (" + fmt(t.local) + " " + t.symbol + ")" : "")));
      if (t.categories.length) {
        const card = el("div", "card flush");
        for (const [name, v] of t.categories) { const row = el("div", "row"); row.append(el("span", "", (ICONS[name] || "") + " " + name), el("span", "", money(v))); card.append(row); }
        sh.append(card);
      }
      const stop = el("button", "btn", "Закончить поездку"); stop.style.marginTop = "12px";
      stop.onclick = async () => { try { await send("DELETE", "/api/trip"); S.trip = null; closeSheet(); toast("Поездка закончена"); refresh(); } catch (e) { toast("Не получилось"); } };
      sh.append(stop, el("div", "hint", "Пока идёт поездка, траты без указанной валюты считаются в " + t.symbol + ". Траты поездки помечаются меткой."));
      return;
    }
    sh.append(el("h3", "", "✈️ Режим поездки"), el("div", "hint", "Выберите страну или город и местные деньги. Дальше пишите «обед 50000», и бот сам пересчитает в " + vsym() + "."));
    const name = input("text", "", {maxLength: 30, placeholder: "Например: Ташкент"});
    const cur = curPicker("UZS");
    const go = el("button", "btn", "Поехали");
    go.onclick = async () => {
      if (!name.value.trim()) return toast("Напишите, куда едете");
      if (cur.value === "GEL") return toast("Выберите местную валюту");
      try { await send("POST", "/api/trip", {name: name.value, code: cur.value}); haptic("success"); closeSheet(); toast("Хорошей поездки!"); setPage("overview"); }
      catch (e) { toast("Не получилось"); }
    };
    sh.append(field("Куда", name), field("Местная валюта", cur), go);
  });
}

/* ---------- dates to remember ---------- */
const EVENT_KINDS = {
  birthday: {icon: "🎂", tab: "Рождения", add: "＋ Добавить день рождения", title: "День рождения", example: "День рождения мамы",
    when: "Дата рождения: день.месяц.год", note: "С годом покажу, сколько исполнится и сколько уже прожито. Год можно не писать.",
    empty: "Добавьте дни рождения близких.", age: "Прожито: "},
  holiday: {icon: "🎉", tab: "Праздники", add: "＋ Добавить праздник", title: "Праздник", example: "Новый год",
    when: "Дата: день.месяц", note: "Повторяется каждый год.", empty: "Добавьте важные праздники или выберите из готовых ниже.", age: "Прошло: "},
  date: {icon: "⭐", tab: "Важные", add: "＋ Добавить важную дату", title: "Важная дата", example: "Годовщина свадьбы",
    when: "Дата: день.месяц.год", note: "С годом покажу, сколько лет прошло. Год можно не писать.",
    empty: "Свадьба, переезд, первая работа: всё, что хочется помнить.", age: "Прошло: "},
};
const HOLIDAYS = [["Новый год", 1, 1], ["Рождество", 7, 1], ["День влюблённых", 14, 2], ["23 февраля", 23, 2], ["8 марта", 8, 3],
  ["День независимости Грузии", 26, 5]];
async function loadEvents(quiet) {
  const r = await api("/api/events");
  const section = S.eventKind || "birthday", info = EVENT_KINDS[section];
  const key = "events|" + section + JSON.stringify(r);
  if (quiet && key === S.lastKey) return;
  S.lastKey = key;
  const root = $("page-bills"); root.replaceChildren(billsSwitch());
  const tabs = el("div", "evtabs");
  for (const [k, v] of Object.entries(EVENT_KINDS)) {
    const b = el("button", k === section ? "on" : ""); b.type = "button";
    b.append(el("span", "i", v.icon), el("span", "", v.tab), el("b", "", String(r.events.filter(e => e.kind === k).length)));
    b.onclick = () => { S.eventKind = k; loadEvents(); };
    tabs.append(b);
  }
  const add = el("button", "btn", info.add); add.onclick = () => openEvent(null, section);
  root.append(tabs, add);
  const list = r.events.filter(e => e.kind === section);
  const card = el("div", "card flush"); card.style.marginTop = "12px";
  for (const e of list) {
    const row = el("div", "rec"), main = el("div", "main");
    const meta = el("div", "m");
    meta.append(el("span", "when" + (e.days_left <= 7 ? " soon" : ""), e.days_left === 0 ? "сегодня" : e.days_left === 1 ? "завтра" : "через " + e.days_left + " дн."),
      " " + niceDate(e.date));
    main.append(el("div", "d", e.name), meta);
    if (e.turns && section === "birthday") main.append(el("div", "m", (e.days_left === 0 ? "Исполняется " : "Исполнится ") + e.turns));
    if (e.turns && section !== "birthday") main.append(el("div", "m", (e.days_left === 0 ? "Сегодня " : "Будет ") + e.turns));
    if (e.age) main.append(el("div", "m", info.age + e.age));
    main.firstChild.style.textTransform = "none";
    main.onclick = () => openEvent(e, section); main.style.cursor = "pointer";
    const del = el("button", "viewdel", "✕"); del.setAttribute("aria-label", "Убрать");
    del.onclick = async () => { try { await send("DELETE", "/api/events/" + e.id); refresh(true); } catch (x) { toast("Не получилось"); } };
    row.append(tinted(info.icon, {birthday: "#ec4899", holiday: "#f59e0b", date: "#6366f1"}[section]), main, del); card.append(row);
  }
  if (!list.length) card.append(el("div", "empty", info.empty));
  root.append(card);
  if (section === "holiday") {
    const have = new Set(list.map(e => e.day + "." + e.month));
    const left = HOLIDAYS.filter(([, day, month]) => !have.has(day + "." + month));
    if (left.length) {
      const box = el("div", "tagchips");
      for (const [name, day, month] of left) {
        const b = el("button", "chip", "＋ " + name);
        b.onclick = async () => {
          b.disabled = true;
          try { await send("POST", "/api/events", {name, day, month, kind: "holiday"}); haptic("success"); refresh(true); }
          catch (x) { b.disabled = false; toast("Не получилось"); }
        };
        box.append(b);
      }
      root.append(el("div", "label", "Добавить в одно касание"), box);
    }
  }
  root.append(el("div", "hint", "Нажмите на запись, чтобы изменить. Бот напомнит за неделю и в сам день."));
}
function openEvent(e, section) {
  openSheet(sh => {
    let kind = e ? e.kind : section;
    const two = n => String(n).padStart(2, "0");
    const title = el("h3");
    const seg = el("div", "seg"); seg.style.marginBottom = "12px";
    const name = input("text", e ? e.name : "", {maxLength: 60});
    const when = input("text", e ? two(e.day) + "." + two(e.month) + (e.year ? "." + e.year : "") : "",
      {inputMode: "decimal", maxLength: 10});
    const whenField = field("", when), note = el("div", "hint");
    const buttons = Object.entries(EVENT_KINDS).map(([k, v]) => {
      const b = el("button", "", v.title); b.type = "button"; b.onclick = () => { kind = k; paint(); };
      seg.append(b); return [k, b];
    });
    const paint = () => {
      const info = EVENT_KINDS[kind];
      title.textContent = info.icon + " " + (e ? "Изменить" : "Новая запись");
      buttons.forEach(([k, b]) => b.classList.toggle("on", k === kind));
      name.placeholder = info.example; when.placeholder = kind === "holiday" ? "01.01" : "06.03.1990";
      whenField.firstChild.textContent = info.when; note.textContent = info.note;
    };
    paint();
    const save = el("button", "btn", e ? "Сохранить" : "Запомнить");
    save.onclick = async () => {
      if (!name.value.trim()) return toast("Напишите, что за дата");
      const m = when.value.trim().match(/^(\d{1,2})[.,\/ ](\d{1,2})(?:[.,\/ ](\d{4}))?$/);
      if (!m) return toast("Дата в виде 06.03.1990 или 06.03");
      const body = {name: name.value, day: +m[1], month: +m[2], year: m[3] ? +m[3] : null, kind};
      try {
        await send(e ? "PUT" : "POST", e ? "/api/events/" + e.id : "/api/events", body);
        S.eventKind = kind; haptic("success"); closeSheet(); refresh(true);
      } catch (x) { toast("Проверьте дату"); }
    };
    sh.append(title, seg, field("Что отмечаем", name), whenField, note, save);
  });
}

function goalCard(g) {
  const card = el("button", "card goal"); card.type = "button"; card.onclick = () => openGoal(g);
  const head = (title, hint, tail) => {
    const line = el("div", "goalhead"), text = el("span", "txt");
    text.append(el("b", "", title)); if (hint) text.append(el("small", "", hint));
    line.append(tinted("🎯", "#ef4444"), text, el("span", "pct", tail)); return line;
  };
  if (!g) { card.append(head("Поставить цель", "Например: накопить 2000 $ к лету", "›")); return card; }
  const sym = c => g.currency ? fmt(c) + " " + g.currency : money(c);
  card.append(head("Цель: " + sym(g.amount), g.due_date ? "до " + niceDate(g.due_date) + " " + g.due_date.slice(0, 4) : "без срока", g.saved == null ? "" : Math.round(g.share * 100) + "%"));
  if (g.saved == null) { card.append(el("div", "m", "Курс сейчас недоступен")); return card; }
  const tr = el("div", "track"), f = el("div", "fill"); f.style.width = g.share * 100 + "%"; tr.append(f);
  let text = "Накоплено " + sym(g.saved);
  text += g.left ? " · осталось " + sym(g.left) + (g.per_month ? " · по " + sym(g.per_month) + " в месяц" : "") : " · цель достигнута 🎉";
  card.append(tr, el("div", "m", text));
  return card;
}
function openGoal(g) {
  openSheet(sh => {
    sh.append(el("h3", "", "Цель копилки"));
    const amount = input("text", g ? g.amount : "", {inputMode: "decimal", placeholder: "Например: 2000"});
    const cur = curPicker(g ? g.currency || "" : mainDefault(), {base: ""});
    const due = input("date", g && g.due_date || "");
    const row = el("div", "rate-row"); row.append(field("Накопить", amount), field("Валюта", cur));
    sh.append(row, field("К какой дате (необязательно)", due));
    const save = el("button", "btn", "Сохранить");
    save.onclick = async () => {
      if (!(num(amount.value) > 0)) return toast("Введите сумму больше нуля");
      try { await send("PUT", "/api/goal", {amount: num(amount.value), currency: cur.value, due_date: due.value || null}); haptic("success"); closeSheet(); toast("Цель сохранена"); refresh(true); }
      catch (e) { toast("Не получилось сохранить"); }
    };
    sh.append(save);
    if (g) { const del = el("button", "btn danger", "Убрать цель"); del.onclick = async () => { try { await send("DELETE", "/api/goal"); closeSheet(); toast("Цель убрана"); refresh(true); } catch (e) { toast("Не получилось"); } }; sh.append(del); }
  });
}

/* ---------- limits ---------- */
function renderLimits(s) {
  const root = $("page-limits"); root.replaceChildren();
  root.append(el("div", "label", "Лимиты на месяц"));
  const card = el("div", "card flush");
  if (!s.budgets.length) card.append(el("div", "empty", "Лимитов пока нет. Задайте лимит на категорию, и я предупрежу, когда он будет близко."));
  for (const b of s.budgets) {
    const ratio = b.spent / b.limit, row = el("button", "lim"), top = el("div", "top2");
    top.append(el("span", "", (ICONS[b.category] || "") + " " + b.category), el("span", "", fmt(V(b.spent)) + " из " + money(b.limit)));
    const tr = el("div", "track"), f = el("div", "fill" + (ratio >= 1 ? " over" : ratio >= .8 ? " warn" : ""));
    f.style.width = Math.min(100, ratio * 100) + "%"; tr.append(f);
    const left = b.limit - b.spent;
    row.append(top, tr, el("div", "note", left >= 0 ? "Осталось " + money(left) : "Превышено на " + money(-left)));
    row.onclick = () => openLimit(b.category, b.limit); card.append(row);
  }
  root.append(card);
  const free = s.all_categories.filter(c => !s.budgets.some(b => b.category === c));
  if (free.length) {
    const add = el("button", "btn ghost", "+ Добавить лимит"); add.style.marginTop = "12px";
    add.onclick = () => openLimit(null, "", free); root.append(add);
  }
  root.append(el("div", "hint", "Лимиты считаются за календарный месяц. Бот предупредит в чате на 80% и при превышении."));
}
function openLimit(category, current, freeCats) {
  openSheet(sh => {
    sh.append(el("h3", "", category ? "Лимит: " + category : "Новый лимит"));
    let cat = category || freeCats[0];
    if (!category) sh.append(el("div", "hint", "Категория"), catChips(cat, c => cat = c, freeCats));
    const amount = input("text", current && shownNum(current), {inputMode: "decimal", placeholder: "Например: 500"});
    sh.append(field("Лимит на месяц, " + vsym(), amount, "big"));
    const save = el("button", "btn", "Сохранить");
    save.onclick = async () => {
      const a = num(amount.value); if (!(a > 0)) return toast("Введите сумму больше нуля");
      try { await send("PUT", "/api/budgets", {category: cat, limit: L(a)}); haptic("success"); closeSheet(); toast("Лимит сохранён"); refresh(true); }
      catch (e) { toast("Не получилось сохранить"); }
    };
    sh.append(save);
    if (category) {
      const del = el("button", "btn danger", "Убрать лимит");
      del.onclick = async () => { await send("PUT", "/api/budgets", {category, limit: 0}).catch(() => {}); closeSheet(); toast("Лимит убран"); refresh(true); };
      sh.append(del);
    }
  });
}

/* ---------- clear history ---------- */
function addHomeIcon() {
  haptic("tap");
  const add = () => { try { tg.addToHomeScreen(); } catch (e) { toast("Telegram на этом телефоне не умеет добавлять значок"); } };
  if (!tg.checkHomeScreenStatus) return add();
  tg.checkHomeScreenStatus(status => {
    if (status === "unsupported") return toast("Telegram на этом телефоне не умеет добавлять значок");
    if (status === "added") return toast("Значок уже на рабочем столе");
    add();
  });
}
if (tg && tg.onEvent) tg.onEvent("homeScreenAdded", () => toast("Значок добавлен на рабочий стол"));

function openChatClear() {
  openSheet(sh => {
    sh.append(el("h3", "", "Очистить чат за сегодня"));
    sh.append(el("div", "hint", "Из чата с ботом пропадут ваши сегодняшние сообщения и ответы на них. Отчёты и напоминания останутся. Записи о деньгах не удаляются. Вернуть сообщения будет нельзя."));
    const go = el("button", "btn danger", "Очистить чат");
    go.onclick = async () => {
      go.disabled = true;
      try {
        const r = await send("POST", "/api/chat/clear");
        closeSheet(); haptic("success"); toast(r.deleted ? "Удалено сообщений: " + r.deleted : "Удалять нечего");
      } catch (e) { toast("Не получилось очистить"); go.disabled = false; }
    };
    sh.append(go);
  });
}

function openClear() {
  openSheet(sh => {
    sh.append(el("h3", "", "Очистить историю"));
    sh.append(el("div", "hint", "Выберите период. Пустые даты — без ограничения. Если оставить обе пустыми, удалится вся история."));
    const t = S.today || new Date().toISOString().slice(0, 10);
    const from = input("date", ""), to = input("date", "");
    const quick = el("div", "adv"), q = el("div", "quick");
    for (const [label, a, b] of [["Всё время", "", ""], ["Сегодня", t, t], ["7 дней", shiftDay(t, -6), t], ["Этот месяц", t.slice(0, 8) + "01", t],
        ["Старше 30 дней", "", shiftDay(t, -30)], ["Старше года", "", shiftDay(t, -365)]]) {
      const b2 = el("button", "", label); b2.type = "button"; b2.onclick = () => { from.value = a; to.value = b; check(); }; q.append(b2);
    }
    quick.append(q); sh.append(quick);
    const row = el("div", "rate-row"); row.append(field("С даты", from), field("По дату", to)); sh.append(row);
    const info = el("div", "danger-note"); info.textContent = "Нажмите «Проверить», чтобы увидеть, что будет удалено.";
    const go = el("button", "btn danger", "Проверить"); let counted = false;
    async function check() {
      counted = false; go.textContent = "Проверить"; info.textContent = "…";
      try {
        const r = await send("POST", "/api/clear", {from: from.value, to: to.value, dry_run: true});
        if (!r.count) { info.textContent = "За этот период записей нет."; return; }
        info.textContent = "Будет удалено записей: " + r.count + " (расходы " + money(r.expense) + ", доходы " + money(r.income) + "). Копилка не удаляется.";
        counted = r.count; go.textContent = "Удалить " + r.count + " зап.";
      } catch (e) { info.textContent = e.message === "bad_date" ? "Дата «с» позже даты «по»." : "Не получилось проверить."; }
    }
    from.onchange = to.onchange = check;
    go.onclick = async () => {
      if (!counted) return check();
      go.disabled = true;
      try {
        const r = await send("POST", "/api/clear", {from: from.value, to: to.value});
        closeSheet(); haptic("success"); S.hist.items = []; refresh(true);
        toast("Удалено записей: " + r.count, "Отменить", async () => {
          try { await send("POST", "/api/restore", {batch: r.batch}); toast("Записи возвращены"); refresh(true); }
          catch (e) { toast("Не удалось вернуть"); }
        });
      } catch (e) { toast("Не получилось удалить"); } finally { go.disabled = false; }
    };
    sh.append(info, go);
    sh.append(el("div", "hint", "Удалённое можно вернуть кнопкой «Отменить» сразу после очистки."));
  });
}

/* ---------- more ---------- */
/* one line of the «Ещё» page: a coloured icon, what it is, what it does, its current value */
function setRow(icon, tint, title, hint, tail, tag = "button") {
  const row = el(tag, "set"), ico = el("span", "ico", icon), text = el("span", "txt");
  if (tag === "button") row.type = "button";
  ico.style.background = tint + "2e";
  text.append(el("b", "", title)); if (hint) text.append(el("small", "", hint));
  row.append(ico, text); if (tail) row.append(tail);
  return row;
}
function linkSet(icon, tint, title, hint, onclick, value) {
  const tail = el("span", "tail");
  if (value) tail.append(el("span", "val", value));
  tail.append(el("span", "go", "›"));
  const row = setRow(icon, tint, title, hint, tail); row.onclick = onclick;
  return row;
}
function switchSet(icon, tint, title, hint, key, on, said) {
  const box = input("checkbox", ""); box.className = "switch"; box.checked = on;
  box.onchange = async () => {
    try { await send("POST", "/api/settings", {[key]: box.checked}); haptic("success"); toast(said + (box.checked ? ": включено" : ": выключено")); }
    catch (e) { box.checked = !box.checked; toast("Не получилось сохранить"); }
  };
  return setRow(icon, tint, title, hint, box, "label");
}
async function renderMore() {
  const root = $("page-more"); root.replaceChildren(el("div", "skeleton"));
  let st; try { st = await api("/api/settings"); } catch (e) { return fatal(e); }
  root.replaceChildren();
  const section = (title, ...rows) => {
    const card = el("div", "card flush"); card.append(...rows.filter(Boolean));
    root.append(el("div", "label", title), card);
  };
  const manual = el("button", "btn", "✍️ Добавить запись вручную"); manual.onclick = () => openAdd();
  root.append(manual);

  const money = S.view.code === "GEL" ? S.cur + " GEL" : vsym() + (vsym() === S.view.code ? "" : " " + S.view.code);
  section("Деньги",
    linkSet("💱", "#22c55e", "Основная валюта", "В ней суммы и ввод", openViewPicker, money),
    linkSet("🎯", "#ef4444", "Лимиты", "Сколько тратить в месяц", () => setPage("limits")),
    linkSet("🔁", "#f59e0b", "Повторяющиеся платежи", "Записываются сами", openRecurring),
    linkSet("🗂", "#eab308", "Категории", "Свои названия и значки", openCategories),
    linkSet("✈️", "#3b82f6", "Режим поездки", "Траты в местной валюте", openTrip, S.trip ? S.trip.name : ""));

  section("Напоминания",
    switchSet("🌙", "#8b5cf6", "Вечером", "В 21:00, если за день пусто", "evening", st.evening, "Напоминание"),
    switchSet("🗓", "#06b6d4", "Итог недели", "По воскресеньям в 20:00", "digest", st.digest, "Итог недели"));

  const tz = el("select"); st.timezones.forEach(z => tz.append(new Option(z.replace("_", " "), z))); tz.value = st.timezone;
  tz.onchange = async () => { try { await send("POST", "/api/settings", {timezone: tz.value}); toast("Часовой пояс сохранён"); refresh(true); } catch (e) { toast("Не получилось сохранить"); } };
  // a shortcut on the phone's desktop: Telegram offers it from Bot API 8.0 on phones
  const home = tg && tg.addToHomeScreen && tg.isVersionAtLeast("8.0")
    ? linkSet("📲", "#0ea5e9", "Значок на рабочий стол", "Открывать приложение одним нажатием", addHomeIcon) : null;
  section("Приложение",
    home,
    linkSet("🎨", "#ec4899", "Оформление", "Тема и цвета", openLook),
    setRow("🕒", "#64748b", "Часовой пояс", "", tz, "div"),
    st.role === "owner" ? linkSet("👥", "#6366f1", "Пользователи", "Кому открыт бот", openUsers) : null,
    linkSet("❓", "#f43f5e", "Что умеет бот", "Примеры фраз", openHelp));

  const exp = linkSet("📤", "#14b8a6", "Выгрузить в Excel", "Файл придёт в чат с ботом", async () => {
    exp.disabled = true;
    try { await send("POST", "/api/export"); toast("Файл отправлен в чат с ботом"); }
    catch (e) { toast("Не получилось отправить"); } finally { exp.disabled = false; }
  });
  let clr = null;
  if (st.role !== "shared") { clr = linkSet("🗑", "#ef4444", "Очистить историю", "30 дней можно вернуть", openClear); clr.classList.add("warn"); }
  const chat = linkSet("🧹", "#0ea5e9", "Очистить чат за сегодня", "Отчёты и напоминания останутся", openChatClear);
  section("Данные", exp, chat, clr);

  root.append(el("div", "hint", "Domkapital · записи хранятся на вашем сервере."));
}

/* ---------- navigation & loading ---------- */
function renderHeader() {
  const seg = $("periods"); seg.replaceChildren();
  for (const [k, v] of Object.entries(PERIODS)) {
    const b = el("button", k === S.period ? "on" : "", v);
    b.onclick = () => { if (S.period === k) return; S.period = k; S.back = 0; S.hist.from = S.hist.to = ""; haptic("tap"); refresh(); };
    seg.append(b);
  }
  $("pnav").hidden = S.period === "all";
  $("next").disabled = S.back === 0;
  if (S.sum) $("pname").textContent = S.sum.label;
}
$("prev").onclick = () => { S.back += 1; haptic("tap"); refresh(); };
$("next").onclick = () => { if (S.back > 0) { S.back -= 1; haptic("tap"); refresh(); } };

function setPage(p, target) {
  if (S.saved[S.page]) S.saved[S.page] = {period: S.period, back: S.back};
  if (S.saved[p]) { const t = target || S.saved[p]; S.period = t.period; S.back = t.back; S.sum = null; }
  S.page = p;
  for (const id of ["overview", "history", "bills", "piggy", "rates", "limits", "more"]) $("page-" + id).hidden = id !== p;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("on", t.dataset.page === p));
  $("top").hidden = !(p === "overview" || p === "history");
  window.scrollTo(0, 0); refresh();
}
applyLook();
if (tg && tg.onEvent) tg.onEvent("themeChanged", applyLook);
document.querySelectorAll(".tab").forEach(t => t.onclick = () => { haptic("tap"); setPage(t.dataset.page); });
$("quit").onclick = () => { haptic("tap"); if (tg) tg.close(); };

async function loadSummary(quiet) {
  try {
    const wantRecent = S.page === "overview";
    const [sum, rec] = await Promise.all([
      api("/api/summary?period=" + S.period + "&back=" + S.back),
      wantRecent ? api("/api/records?period=all&limit=5") : Promise.resolve(null),
    ]);
    S.sum = sum; S.trip = sum.trip; setMain(sum.main); S.cur = sum.currency; S.cats = sum.all_categories; S.today = sum.today; applyCustom(sum.custom_categories);
    const key = S.page + "|" + JSON.stringify([sum, rec]);
    if (quiet && key === S.lastKey) return;
    S.lastKey = key;
    renderHeader();
    if (S.page === "overview") renderOverview(sum, rec ? rec.records : []);
    if (S.page === "limits") renderLimits(sum);
  } catch (e) { if (!quiet || e.status === 401) fatal(e); }
}

function refresh(quiet) {
  if (quiet !== true) S.lastKey = null;
  renderHeader();
  if (S.page === "more") return quiet === true ? Promise.resolve() : renderMore();
  if (S.page === "piggy") return loadPiggy(quiet === true);
  if (S.page === "rates") return loadRates(quiet === true);
  if (S.page === "bills") return loadBills(quiet === true);
  const jobs = [loadSummary(quiet === true)];
  if (S.page === "history") { if (quiet !== true) renderFilters(); jobs.push(loadHistory(true, quiet === true)); }
  return Promise.all(jobs);
}

/* the app stays open while records are added in the chat: refresh when it comes back and every 15 s */
let autoBusy = false;
async function autoRefresh() {
  if (document.hidden || autoBusy || S.page === "more" || $("sheetBg").classList.contains("on") || document.querySelector(".pick-bg")) return;
  autoBusy = true;
  try { await refresh(true); } finally { autoBusy = false; }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) autoRefresh(); });
window.addEventListener("focus", autoRefresh);
if (tg && tg.onEvent) tg.onEvent("activated", autoRefresh);
setInterval(autoRefresh, 15000);

renderHeader();
refresh();
