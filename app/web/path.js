"use strict";
/* «Мой путь»: a second space inside the app. It runs after app.js and only borrows its helpers
   (el, api, send, openSheet, closeSheet, toast, haptic, input, field, plain); the money screens are not touched. */
(() => {
  const wrap = document.querySelector(".wrap"), nav = document.querySelector(".nav");
  if (!wrap || !nav) return;

  const TABS = [["today", "✅", "Сегодня"], ["med", "🧘", "Медитация"], ["diary", "📔", "Дневник"], ["tasks", "⏰", "Дела"], ["stats", "📊", "Прогресс"], ["prefs", "⚙️", "Настройки"]];
  const WEEK = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"];
  const MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"];
  const ICONS = ["⭐", "🧘", "🏃", "🚴", "🏊", "🥗", "🍎", "☕", "💊", "🦷", "🧴", "🛏️", "📚", "✍️", "🎸", "🎨", "🌍", "💼", "🧹", "🌱", "🙏", "❤️", "👨‍👩‍👧", "📞"];
  const EVERY = [[0, "Не повторять"], [30, "Каждые 30 минут"], [60, "Каждый час"], [90, "Каждые 1,5 часа"], [120, "Каждые 2 часа"], [180, "Каждые 3 часа"], [240, "Каждые 4 часа"]];

  const switcher = el("div", "seg p-switch"), root = el("div", "p-root"), bar = el("nav", "p-nav");
  root.hidden = bar.hidden = true;
  document.body.prepend(switcher);
  wrap.after(root);
  root.after(bar);
  let mode = "money", tab = "today", picked = "", data = null, loading = false;

  /* ---------- frame ---------- */
  function drawSwitch() {
    switcher.replaceChildren();
    for (const [key, title] of [["money", "💰 Деньги"], ["path", "🧭 Мой путь"]]) {
      const b = button(mode === key ? "on" : "", title, () => { if (mode !== key) { haptic("tap"); show(key); } });
      switcher.append(b);
    }
  }
  function show(next) {
    mode = next;
    try { localStorage.setItem("space", next); } catch (e) {}
    wrap.hidden = nav.hidden = next === "path";
    root.hidden = bar.hidden = next !== "path";
    document.body.classList.toggle("p-on", next === "path");   // green buttons in its sheets too
    drawSwitch(); window.scrollTo(0, 0);
    if (next === "path") load();
  }
  function drawBar() {
    const box = el("div", "in");
    for (const [key, icon, title] of TABS) {
      if (key === "tasks") box.append(quitButton());   // the middle, like on the money side
      const b = button(tab === key ? "on" : "", "", () => { if (tab !== key) { tab = key; haptic("tap"); window.scrollTo(0, 0); render(); } });
      b.append(el("span", "p-navicon", icon), el("span", "", title));
      box.append(b);
    }
    bar.replaceChildren(box);
  }

  function quitButton() {
    const b = button("fab", "", () => { haptic("tap"); if (tg) tg.close(); });
    b.setAttribute("aria-label", "Закрыть приложение");
    b.innerHTML = '<span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9.5 6 6 6-6"/></svg></span>';
    return b;
  }

  async function load(quiet) {
    if (loading) return;
    loading = true;
    try {
      const fresh = await api("/api/path");
      const same = quiet && data && JSON.stringify({...fresh, now: ""}) === JSON.stringify({...data, now: ""});
      data = fresh;
      if (!same) render();
    }
    catch (e) { if (!quiet) root.replaceChildren(el("div", "empty", "Не удалось загрузить. Переключитесь ещё раз.")); }
    finally { loading = false; }
  }
  /* every change goes to the server first, then the screen is drawn from what it answers */
  async function change(method, path, body) {
    try { await send(method, path, body); haptic("success"); while (loading) await new Promise(r => setTimeout(r, 80)); await load(); return true; }
    catch (e) { haptic("error"); toast("Не получилось, попробуйте ещё раз"); return false; }
  }

  /* ---------- small things ---------- */
  function button(cls, text, onclick) {
    const b = el("button", cls, text); b.type = "button"; b.onclick = onclick; return b;
  }
  const shiftIso = (iso, d) => { const x = new Date(iso + "T00:00:00Z"); x.setUTCDate(x.getUTCDate() + d); return x.toISOString().slice(0, 10); };
  const weekday = iso => (new Date(iso + "T00:00:00Z").getUTCDay() + 6) % 7;
  const nice = iso => Number(iso.slice(8)) + " " + MONTHS[Number(iso.slice(5, 7)) - 1];
  const word = (n, one, few, many) => n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many;
  const streakText = h => h.streak ? "🔥 " + h.streak + " " + (h.kind === "week" ? word(h.streak, "неделя", "недели", "недель") : word(h.streak, "день", "дня", "дней")) : "";
  const need = h => h.kind === "count" ? h.target : 1;
  const money = n => S.hide ? "•••" : plain(Math.round(n * 100) / 100) + " " + data.symbol;
  const planned = (h, day) => h.days[weekday(day)] === "1";
  const valueOn = (h, day) => h.log[day] || 0;
  const doneOn = (h, day) => h.days_done.includes(day);
  const offOn = (h, day) => h.days_off.includes(day);
  const dayList = day => data.habits.filter(h => planned(h, day) || doneOn(h, day) || valueOn(h, day));

  function ring(share, label, size, light) {
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 36 36"); svg.setAttribute("class", "p-ring" + (light ? " light" : ""));
    svg.style.width = svg.style.height = size + "px";
    for (const [cls, part] of [["back", 1], ["fill", Math.max(0, Math.min(1, share))]]) {
      const c = document.createElementNS(NS, "circle");
      c.setAttribute("class", cls); c.setAttribute("cx", 18); c.setAttribute("cy", 18); c.setAttribute("r", 15.9);
      c.setAttribute("stroke-dasharray", part * 100 + " 100"); c.setAttribute("transform", "rotate(-90 18 18)");
      if (part > 0) svg.append(c);
    }
    if (label) {
      const t = document.createElementNS(NS, "text");
      t.setAttribute("x", 18); t.setAttribute("y", 21.5); t.textContent = label; svg.append(t);
    }
    return svg;
  }
  function track(share, color) {
    const t = el("div", "track"), f = el("div", "fill");
    f.style.width = Math.min(100, share * 100) + "%"; if (color) f.style.background = color;
    t.append(f); return t;
  }
  function tiles(list) {
    const box = el("div", "p-tiles");
    for (const [value, title] of list) {
      const t = el("div", "p-tile"); t.append(el("b", "", value), el("span", "", title)); box.append(t);
    }
    return box;
  }

  /* ---------- today ---------- */
  function nextReminder(h) {
    const mins = t => Number(t.slice(0, 2)) * 60 + Number(t.slice(3));
    const all = h.times.map(mins);
    if (h.every) for (let m = mins(h.start); m <= mins(h.finish); m += h.every) all.push(m);
    if (!all.length) return "";
    all.sort((a, b) => a - b);
    const next = all.find(m => m > mins(data.now));
    const at = next === undefined ? all[0] : next;
    return "⏰ " + String(Math.floor(at / 60)).padStart(2, "0") + ":" + String(at % 60).padStart(2, "0");
  }

  function habitRow(h, day) {
    const today = day === data.today, value = valueOn(h, day), done = doneOn(h, day), off = offOn(h, day);
    const row = el("div", "p-row" + (done ? " done" : "") + (off ? " off" : ""));
    row.style.setProperty("--c", h.color);
    const main = button("p-main", "", () => openHabit(h.id));
    const text = el("div", "p-text");
    text.append(el("div", "p-name", h.name));
    const parts = [];
    if (off) parts.push("выходной");
    else if (h.kind === "count") parts.push(plain(value) + " из " + plain(h.target) + " " + h.unit);
    if (h.kind === "week") parts.push(h.week + " из " + plain(h.target) + " на неделе");
    if (today && h.streak) parts.push(streakText(h));
    if (today && !done && !off && nextReminder(h)) parts.push(nextReminder(h));
    if (today && h.auto && done) parts.push("по записям");
    if (parts.length) text.append(el("div", "p-sub", parts.join(" · ")));
    if (h.kind === "count" && !off) text.append(track(value / h.target, h.color));
    main.append(el("span", "p-icon", h.icon), text);
    const check = button("p-check", done ? "✓" : off ? "–" : h.slug === "water" ? "+" : "", () => {
      const next = value >= need(h) ? 0 : h.slug === "water" ? value + 1 : need(h);
      change("POST", "/api/path/mark", {id: h.id, day, value: next});
    });
    check.setAttribute("aria-label", "отметить: " + h.name);
    const q = quickOf(h)[0];
    if (h.kind === "count" && h.slug !== "water" && !done && !off && !h.auto) {   // a part of the day's amount, without opening the panel
      const more = button("p-plus", "+" + short(q), () => change("POST", "/api/path/mark", {id: h.id, day, value: Math.round((value + q) * 100) / 100}));
      more.setAttribute("aria-label", "добавить " + q + " " + h.unit + ": " + h.name);
      row.append(main, more, check);
    } else row.append(main, check);
    return row;
  }

  function weekStrip() {
    const box = el("div", "p-week"), monday = shiftIso(data.today, -weekday(data.today));
    for (let i = 0; i < 7; i++) {
      const day = shiftIso(monday, i), list = data.habits.filter(h => h.kind !== "week" && planned(h, day) && !offOn(h, day));
      const share = list.length ? list.filter(h => doneOn(h, day)).length / list.length : 0;
      const b = button("p-wday" + (day === picked ? " on" : ""), "", () => { picked = day; haptic("tap"); render(); });
      b.disabled = day > data.today;
      b.append(el("span", "", WEEK[i]), ring(share, String(Number(day.slice(8))), 36));
      box.append(b);
    }
    return box;
  }

  function goalRow(g) {
    const row = button("p-goal", "", () => openGoal(g));
    const top = el("div", "p-goaltop");
    top.append(el("span", "", (g.current >= g.target ? "🏁 " : "🎯 ") + g.name),
      el("span", "muted", plain(g.current) + " из " + plain(g.target) + (g.unit ? " " + g.unit : "")));
    row.append(top, track(g.current / g.target));
    return row;
  }

  function renderToday() {
    const hs = data.habits;
    if (!hs.length) {
      const hero = el("div", "p-hero");
      hero.append(el("div", "p-big", "Ваш путь начинается здесь"),
        el("div", "p-herosub", "Выберите 3–5 привычек для здоровья, энергии и денег. Остальные можно добавить позже."));
      root.append(hero, button("btn p-add", "➕ Выбрать привычки", openCatalog));
    } else {
      if (!picked || picked > data.today || picked < shiftIso(data.today, -6)) picked = data.today;
      const list = dayList(picked), counted = list.filter(h => !offOn(h, picked));
      const done = counted.filter(h => doneOn(h, picked)).length, share = counted.length ? done / counted.length : 0;
      const hero = el("div", "p-hero row"), text = el("div", "p-herotext");
      text.append(el("div", "p-herosub", picked === data.today ? "Сегодня, " + nice(picked) : nice(picked)),
        el("div", "p-big", done + " из " + counted.length),
        el("div", "p-herosub", !counted.length ? "День отдыха 🌿" : share === 1 ? "Идеальный день! 🎉" : share >= .5 ? "Больше половины, отлично 💪" : done ? "Начало положено 🌱" : "Маленький шаг уже считается"),
        el("div", "p-badge", "Уровень " + data.summary.level + " · " + data.summary.points + " " + word(data.summary.points, "очко", "очка", "очков")));
      hero.append(text, ring(share, Math.round(share * 100) + "%", 92, true));
      root.append(weekStrip(), hero);
      for (const [part, title] of Object.entries(data.parts)) {
        const group = list.filter(h => h.part === part);
        if (!group.length) continue;
        const box = el("div", "p-list");
        for (const h of group) box.append(habitRow(h, picked));
        root.append(el("div", "label", title), box);
      }
      root.append(button("more", "➕ Добавить привычку", openCatalog));
    }
    root.append(el("div", "label", "Мои цели"));
    for (const g of data.goals) root.append(goalRow(g));
    root.append(button("more", "🏁 Новая цель", openNewGoal));
  }

  /* ---------- progress ---------- */
  /* a column per week, Monday on top; drawn as one picture so it scales to any screen */
  function heatMap(history) {
    const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
    const first = weekday(history[0].day);
    svg.setAttribute("viewBox", "0 0 " + (Math.ceil((first + history.length) / 7) * 12 - 2) + " 82");
    svg.setAttribute("class", "p-heat");
    history.forEach((d, i) => {
      const share = d.planned ? d.kept / d.planned : 0, cell = document.createElementNS(NS, "rect");
      cell.setAttribute("x", Math.floor((first + i) / 7) * 12); cell.setAttribute("y", (first + i) % 7 * 12);
      cell.setAttribute("width", 10); cell.setAttribute("height", 10); cell.setAttribute("rx", 2.5);
      if (share) cell.setAttribute("class", "l" + Math.ceil(share * 4));
      svg.append(cell);
    });
    return svg;
  }

  function renderStats() {
    const s = data.summary;
    if (!data.habits.length) return root.append(el("div", "empty", "Выберите привычки, и здесь появится ваш прогресс."));
    const week = s.history.slice(-7), kept = week.reduce((a, d) => a + d.kept, 0), all = week.reduce((a, d) => a + d.planned, 0);
    root.append(tiles([[all ? Math.round(kept / all * 100) + "%" : "—", "за 7 дней"], [s.best, "лучшая цепочка, дней"],
      [s.total, word(s.total, "отметка", "отметки", "отметок")], [s.perfect, word(s.perfect, "идеальный день", "идеальных дня", "идеальных дней")]]));
    if (s.saved) {
      const c = el("div", "p-card p-saved"); c.append(el("span", "", "💰 Сбережено привычками"), el("b", "", money(s.saved))); root.append(c);
    }
    const chart = el("div", "p-card"), bars = el("div", "p-bars");
    for (const d of s.history.slice(-14)) {
      const col = el("div", "p-bar"), i = el("i");
      i.style.height = (d.planned ? d.kept / d.planned * 100 : 0) + "%";
      const stem = el("div", "p-stem"); stem.append(i);
      col.append(stem, el("span", "", String(Number(d.day.slice(8))))); bars.append(col);
    }
    chart.append(bars); root.append(el("div", "label", "Две недели"), chart);

    const map = el("div", "p-card");
    map.append(heatMap(s.history), el("div", "hint", "Каждый квадрат — день за последние 17 недель. Чем ярче, тем больше сделано."));
    root.append(el("div", "label", "Карта пути"), map);

    const each = el("div", "p-card");
    for (const h of data.habits) {
      const line = button("p-stat", "", () => openHabit(h.id));
      const top = el("div", "p-goaltop");
      top.append(el("span", "", h.icon + " " + h.name), el("span", "muted", (h.rate === null ? "—" : h.rate + "%") + (h.streak ? " · " + streakText(h) : "")));
      line.append(top, track((h.rate || 0) / 100, h.color)); each.append(line);
    }
    root.append(el("div", "label", "По привычкам, за 30 дней"), each);
  }

  /* ---------- awards ---------- */
  function renderAwards() {
    const s = data.summary, hero = el("div", "p-hero");
    hero.append(el("div", "p-herosub", "Ваш уровень"), el("div", "p-big", "Уровень " + s.level));
    const t = el("div", "p-herotrack"), f = el("i"); f.style.width = s.into / s.step * 100 + "%"; t.append(f);
    hero.append(t, el("div", "p-herosub", "До следующего: " + (s.step - s.into) + ". Отметка даёт 10 очков, идеальный день ещё 20."));
    const grid = el("div", "p-awards");
    for (const a of s.awards) {
      const c = el("div", "p-award" + (a.got ? " got" : ""));
      c.append(el("div", "p-medal", a.icon), el("b", "", a.name), el("span", "", a.got ? "Получено" : a.hint));
      if (!a.got) c.append(track(a.have / a.need), el("small", "", a.have + " из " + a.need));
      grid.append(c);
    }
    const got = s.awards.filter(a => a.got).length;
    root.append(hero, el("div", "label", "Награды: " + got + " из " + s.awards.length), grid);
  }

  /* ---------- diary ---------- */
  const FACES = ["😣", "😕", "😐", "🙂", "😌"];
  let diary = null, draft = "", draftMood = 0, query = "", onDay = "", diaryBox = null, pastBox = null;
  const SUBS = [["diary", "📔 Дневник"], ["ideas", "💡 Идеи"]];
  const REPEAT = [["", "Один раз"], ["day", "Каждый день"], ["week", "Каждую неделю"], ["month", "Каждый месяц"], ["year", "Каждый год"]];
  let sub = "diary", memos = null, memoDraft = "", memoKind = "idea", tasks = null, subBox = null;

  async function loadDiary() {
    try {
      const fresh = await api("/api/path/journal");
      const same = JSON.stringify(fresh) === JSON.stringify(diary);
      diary = fresh;
      if (!same) drawEntries();
    } catch (e) { if (!diary && diaryBox) diaryBox.replaceChildren(el("div", "empty", "Не удалось загрузить дневник.")); }
  }
  async function diaryChange(method, path, body) {
    try { await send(method, path, body); haptic("success"); await loadDiary(); return true; }
    catch (e) { haptic("error"); toast("Не получилось, попробуйте ещё раз"); return false; }
  }
  function moodRow(current, pickMood) {
    const row = el("div", "d-moods");
    FACES.forEach((face, i) => row.append(button(current() === i + 1 ? "on" : "", face, () => {
      pickMood(current() === i + 1 ? 0 : i + 1);
      row.querySelectorAll("button").forEach((b, n) => b.classList.toggle("on", current() === n + 1));
    })));
    return row;
  }
  function area(value, placeholder) {
    const t = el("textarea", "d-text"); t.value = value; t.placeholder = placeholder; t.maxLength = 4000; t.rows = 4;
    return t;
  }
  function openEntry(e) {
    openSheet(sh => {
      let mood = e.mood;
      const text = area(e.text, "Запись"); text.rows = 9;
      sh.append(el("h3", "", nice(e.day) + ", " + e.time), text, moodRow(() => mood, m => mood = m),
        button("btn", "Сохранить", async () => {
          if (!text.value.trim()) return text.focus();
          if (await diaryChange("PATCH", "/api/path/journal", {id: e.id, text: text.value, mood})) closeSheet();
        }),
        button("btn ghost", "Удалить запись", function () {
          if (this.dataset.sure !== "1") { this.dataset.sure = "1"; this.textContent = "Точно удалить? Нажмите ещё раз"; return; }
          diaryChange("DELETE", "/api/path/journal?id=" + e.id).then(ok => ok && closeSheet());
        }),
        button("btn ghost", "Закрыть", closeSheet));
    });
  }
  const MONTH_NAMES = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];
  const fullDay = iso => nice(iso) + (iso.slice(0, 4) === diary.today.slice(0, 4) ? "" : " " + iso.slice(0, 4));
  /* a month at a time; only days that have entries can be pressed */
  function openCalendar() {
    if (!diary) return;
    let month = (onDay || diary.today).slice(0, 7);
    const count = {};
    for (const e of diary.entries) count[e.day] = (count[e.day] || 0) + 1;
    const first = Object.keys(count).sort()[0] || diary.today;
    openSheet(sh => {
      const draw = () => {
        const start = month + "-01", turn = by => {
          const d = new Date(start + "T00:00:00Z"); d.setUTCMonth(d.getUTCMonth() + by);
          month = d.toISOString().slice(0, 7); haptic("tap"); draw();
        };
        const head = el("div", "d-month"), back = button("d-arrow", "‹", () => turn(-1)), on = button("d-arrow", "›", () => turn(1));
        back.disabled = month <= first.slice(0, 7); on.disabled = month >= diary.today.slice(0, 7);
        back.setAttribute("aria-label", "предыдущий месяц"); on.setAttribute("aria-label", "следующий месяц");
        head.append(back, el("b", "", MONTH_NAMES[Number(month.slice(5)) - 1] + " " + month.slice(0, 4)), on);
        const cal = el("div", "p-cal d-cal");
        for (const d of WEEK) cal.append(el("span", "p-wd", d));
        for (let i = 0; i < weekday(start); i++) cal.append(el("span"));
        for (let day = start; day.slice(0, 7) === month; day = shiftIso(day, 1)) {
          const b = button("p-day" + (count[day] ? " done" : "") + (day === diary.today ? " today" : ""), String(Number(day.slice(8))),
            () => { onDay = day; closeSheet(); drawEntries(); });
          b.disabled = !count[day];
          cal.append(b);
        }
        sh.replaceChildren(el("div", "grab"), head, cal, el("div", "hint", "Цветом отмечены дни, в которые есть записи."),
          button("btn ghost", "Все записи", () => { onDay = ""; closeSheet(); drawEntries(); }));
      };
      draw();
    });
  }
  const MOOD_COLORS = ["#e5484d", "#f59e0b", "#94a3b8", "#30a46c", "#0ea5e9"];
  const PROMPTS = ["Что сегодня порадовало?", "За что вы благодарны?", "Что получилось лучше, чем ждали?", "Что отняло силы, а что дало?",
    "Какой момент дня хочется запомнить?", "Чему вы сегодня научились?", "Что вы сделали для себя?", "Кто сегодня был рядом?",
    "Что беспокоит и какой первый шаг?", "Чем вы сегодня гордитесь?", "Что сделаете завтра по-другому?", "О чём давно хотелось сказать?"];
  let turned = 0, onMood = 0, statBox = null;
  function streakOf(days) {
    let day = days.has(diary.today) ? diary.today : shiftIso(diary.today, -1), n = 0;
    while (days.has(day)) { n++; day = shiftIso(day, -1); }
    return n;
  }
  /* the streak and two weeks of moods above the field */
  function drawStats() {
    statBox.replaceChildren();
    if (!diary.entries.length) return;
    const byDay = new Map();   // entries come newest first, so the first one seen is the day's last
    for (const e of diary.entries) { const d = byDay.get(e.day) || {mood: 0}; d.mood = d.mood || e.mood; byDay.set(e.day, d); }
    const card = el("div", "p-card d-stats"), head = el("div", "d-counts");
    const streak = streakOf(byDay), month = diary.entries.filter(e => e.day.slice(0, 7) === diary.today.slice(0, 7)).length;
    for (const [value, title] of [["🔥 " + streak, word(streak, "день подряд", "дня подряд", "дней подряд")], [String(month), "за этот месяц"], [String(diary.entries.length), "всего"]]) {
      const c = el("div"); c.append(el("b", "", value), el("span", "", title)); head.append(c);
    }
    const strip = el("div", "d-strip");
    for (let i = 13; i >= 0; i--) {
      const day = shiftIso(diary.today, -i), found = byDay.get(day);
      const b = button("d-dot" + (found ? " has" : "") + (day === onDay ? " on" : ""), "", () => { onDay = onDay === day ? "" : day; haptic("tap"); drawEntries(); });
      b.disabled = !found; b.setAttribute("aria-label", nice(day));
      const face = el("i", "", found && found.mood ? FACES[found.mood - 1] : "");
      if (found) face.style.background = found.mood ? "color-mix(in srgb, " + MOOD_COLORS[found.mood - 1] + " 28%, transparent)" : "var(--accent)";
      b.append(face, el("span", "", String(Number(day.slice(8)))));
      strip.append(b);
    }
    card.append(head, strip);
    statBox.append(card);
  }
  function entryCard(e, first) {
    const row = el("div", "d-line"), date = el("div", "d-date");
    if (first) date.append(el("b", "", String(Number(e.day.slice(8)))), el("span", "", WEEK[weekday(e.day)]));
    const card = button("d-entry", "", () => openEntry(e));
    const head = el("div", "d-head"); head.append(el("span", "", (e.day === diary.today ? "Сегодня, " : "") + e.time), el("span", "d-face", e.mood ? FACES[e.mood - 1] : ""));
    card.append(head, el("div", "d-body", e.text));
    if (e.mood) card.style.boxShadow = "inset 4px 0 0 " + MOOD_COLORS[e.mood - 1];
    row.append(date, card);
    return row;
  }
  function drawEntries() {
    if (!diaryBox || !diaryBox.isConnected || !diary) return;
    drawStats();
    pastBox.replaceChildren(); drawMemory(pastBox);
    const q = query.trim().toLowerCase();
    const dates = e => nice(e.day) + " " + e.day.slice(8) + "." + e.day.slice(5, 7) + "." + e.day.slice(0, 4);   // «14 декабря», «14.12»
    const list = diary.entries.filter(e => (!onDay || e.day === onDay) && (!onMood || e.mood === onMood) && (!q || e.text.toLowerCase().includes(q) || dates(e).includes(q)));
    diaryBox.replaceChildren();
    if (onDay) diaryBox.append(button("p-chip on d-chosen", "📅 " + fullDay(onDay) + "  ✕", () => { onDay = ""; drawEntries(); }));
    let day = "", month = "";
    for (const e of list) {
      if (e.day.slice(0, 7) !== month) {
        month = e.day.slice(0, 7);
        diaryBox.append(el("div", "label", MONTH_NAMES[Number(month.slice(5)) - 1] + (month.slice(0, 4) === diary.today.slice(0, 4) ? "" : " " + month.slice(0, 4))));
      }
      diaryBox.append(entryCard(e, e.day !== day));
      day = e.day;
    }
    if (!list.length) diaryBox.append(el("div", "empty", q || onDay || onMood ? "Ничего не нашлось." : "Записей пока нет. Начните с одной строчки."));
    else if (!q && !onDay && !onMood && diary.entries.length >= 5) diaryBox.append(button("more", "🎲 Открыть случайную запись", () => {
      haptic("tap"); openEntry(diary.entries[Math.floor(Math.random() * diary.entries.length)]);
    }));
  }
  /* «в этот день»: old entries of these dates, above today's field */
  function drawMemory(box) {
    const found = (diary && diary.memory || []).map(m => [m.label, diary.entries.find(e => e.id === m.id)]).filter(x => x[1]);
    if (!found.length) return;
    box.append(el("div", "label", "🕰 В этот день"));
    for (const [label, e] of found) {
      const card = button("d-entry d-past", "", () => openEntry(e)), head = el("div", "d-head");
      head.append(el("span", "", label[0].toUpperCase() + label.slice(1) + " · " + fullDay(e.day)), el("span", "", e.mood ? FACES[e.mood - 1] : ""));
      card.append(head, el("div", "d-body", e.text));
      box.append(card);
    }
  }

  /* ---------- ideas and notes ---------- */
  async function loadSub(url, keep, draw) {
    try {
      const fresh = await api(url), same = JSON.stringify(fresh) === JSON.stringify(keep());
      if (!same) draw(fresh); else draw(null);
    } catch (e) { if (!keep() && subBox) subBox.replaceChildren(el("div", "empty", "Не удалось загрузить.")); }
  }
  const loadMemos = () => loadSub("/api/path/memos", () => memos, fresh => { if (fresh) { memos = fresh; drawMemos(); } });
  const loadTasks = () => loadSub("/api/path/tasks", () => tasks, fresh => { if (fresh) { tasks = fresh; drawTasks(); } });
  async function subChange(method, path, body, again) {
    try { await send(method, path, body); haptic("success"); await again(); return true; }
    catch (e) { haptic("error"); toast("Не получилось, попробуйте ещё раз"); return false; }
  }
  function chips(list, current, pickOne) {
    const box = el("div", "p-chips");
    for (const [key, title] of list) box.append(button("p-chip" + (current === key ? " on" : ""), title, () => { haptic("tap"); pickOne(key); }));
    return box;
  }
  function openMemo(m) {
    openSheet(s => {
      s.append(el("h3", "", m.kind === "idea" ? "💡 Идея" : "📝 Заметка"));
      const text = area(m.text, ""); text.rows = 6;
      let kind = m.kind;
      const kinds = el("div");
      const drawKinds = () => kinds.replaceChildren(chips([["idea", "💡 Идея"], ["note", "📝 Заметка"]], kind, k => { kind = k; drawKinds(); }));
      drawKinds();
      s.append(text, kinds, el("div", "hint", nice(m.day) + ", " + m.time),
        button("btn", "Сохранить", async () => {
          if (!text.value.trim()) return text.focus();
          if (await subChange("PATCH", "/api/path/memos", {id: m.id, text: text.value, kind}, loadMemos)) closeSheet();
        }),
        button("btn ghost", "Удалить", function () {
          if (this.dataset.sure !== "1") { this.dataset.sure = "1"; this.textContent = "Точно удалить? Нажмите ещё раз"; return; }
          subChange("DELETE", "/api/path/memos?id=" + m.id, undefined, loadMemos).then(ok => ok && closeSheet());
        }),
        button("btn ghost", "Закрыть", closeSheet));
    });
  }
  function drawMemos() {
    if (!subBox || !subBox.isConnected || !memos || sub !== "ideas") return;
    subBox.replaceChildren();
    const list = memos.memos.filter(m => m.kind === memoKind);
    for (const m of list) {
      const row = el("div", "d-memo" + (m.done ? " done" : ""));
      const tick = button("d-tick", m.done ? "✓" : "", () => subChange("PATCH", "/api/path/memos", {id: m.id, done: !m.done}, loadMemos));
      tick.setAttribute("aria-label", "Готово");
      const main = button("d-main", "", () => openMemo(m));
      main.append(el("div", "d-body", m.text), el("div", "d-head", nice(m.day)));
      row.append(tick, main); subBox.append(row);
    }
    if (!list.length) subBox.append(el("div", "empty", memoKind === "idea" ? "Идей пока нет. Запишите первую." : "Заметок пока нет."));
  }
  function renderMemos() {
    const write = el("div", "d-new"), text = area(memoDraft, memoKind === "idea" ? "Какая идея?" : "Что записать?");
    text.rows = 2; text.oninput = () => { memoDraft = text.value; };
    write.append(text, button("btn", "Сохранить", async () => {
      if (!text.value.trim()) return toast("Напишите хоть пару слов");
      if (await subChange("POST", "/api/path/memos", {text: text.value, kind: memoKind}, loadMemos)) { memoDraft = ""; render(); }
    }));
    subBox = el("div");
    root.append(chips([["idea", "💡 Идеи"], ["note", "📝 Заметки"]], memoKind, k => { memoKind = k; render(); }), write,
      el("div", "hint d-say", "🎙 Голосом: «идея: …» или «заметка: …»."), subBox);
    drawMemos(); loadMemos();
  }

  /* ---------- things to do and reminders ---------- */
  let taskDraft = "", taskHero = null, showOlder = false;
  const dayName = day => day === tasks.today ? "Сегодня" : day === shiftIso(tasks.today, 1) ? "Завтра"
    : day === shiftIso(tasks.today, -1) ? "Вчера" : nice(day);
  function openTask(t) {
    openSheet(s => {
      s.append(el("h3", "", t ? "Дело" : "Новое дело"));
      const text = area(t ? t.text : taskDraft, "Что нужно сделать?"); text.rows = 2;
      const day = el("input", "d-find"), at = el("input", "d-find");
      day.type = "date"; day.value = t && t.day && !t.past ? t.day : shiftIso(tasks.today, 1);
      at.type = "time"; at.value = t && t.time ? t.time : "10:00";
      let period = t ? t.period : "", timed = !t || !!t.day;
      const kinds = el("div"), repeat = el("div"), when = el("div", "d-finder"); when.append(day, at);
      const draw = () => {
        kinds.replaceChildren(chips([["time", "⏰ Напомнить"], ["none", "📌 Без напоминания"]], timed ? "time" : "none", k => { timed = k === "time"; draw(); }));
        repeat.replaceChildren(chips(REPEAT, period, k => { period = k; draw(); }));
        when.hidden = repeat.hidden = !timed;
      };
      draw();
      s.append(text, kinds, when, repeat, button("btn", "Сохранить", async () => {
        if (!text.value.trim()) return toast("Напишите, что сделать");
        if (timed && (!day.value || !at.value)) return toast("Выберите день и время");
        const body = timed ? {text: text.value, day: day.value, time: at.value, period} : {text: text.value, day: "", time: "", period: ""};
        if (t) body.id = t.id;
        if (await subChange(t ? "PATCH" : "POST", "/api/path/tasks", body, loadTasks)) { if (!t) taskDraft = ""; closeSheet(); render(); }
      }));
      if (t) s.append(button("btn ghost", "Удалить", function () {
        if (this.dataset.sure !== "1") { this.dataset.sure = "1"; this.textContent = "Точно удалить? Нажмите ещё раз"; return; }
        subChange("DELETE", "/api/path/tasks?id=" + t.id, undefined, loadTasks).then(ok => ok && closeSheet());
      }));
      s.append(button("btn ghost", "Закрыть", closeSheet));
    });
  }
  function taskRow(t) {
    const canTick = !t.period || t.day === tasks.today;
    const row = el("div", "t-row" + (t.past ? " late" : ""));
    const tick = button("t-tick" + (canTick ? "" : " later"), canTick ? "" : "🔁", async () => {
      if (!canTick) return toast("Отметить можно в тот день, когда придёт напоминание");
      tick.classList.add("on"); tick.textContent = "✓";
      if (await subChange("POST", "/api/path/tasks/done", {id: t.id}, loadTasks)) toast("Сделано 🎉");
    });
    tick.setAttribute("aria-label", "Сделано");
    const main = button("d-main", "", () => openTask(t)), meta = el("div", "t-meta");
    if (t.day) meta.append(el("span", "t-time", (t.day === tasks.today ? "" : dayName(t.day) + ", ") + t.time));
    else meta.append(el("span", "", "без напоминания"));
    if (t.period) meta.append(el("span", "", "🔁 " + everyName(t.period)));
    main.append(el("div", "d-body", t.text), meta);
    row.append(tick, main);
    return row;
  }
  function doneRow(d) {
    const row = el("div", "t-row done");
    const tick = button("t-tick on", "✓", () => subChange("POST", "/api/path/tasks/undo", {id: d.id}, loadTasks));
    tick.setAttribute("aria-label", "Вернуть");
    const main = el("div", "d-main"), meta = el("div", "t-meta");
    meta.append(el("span", "", dayName(d.day) + (d.day === tasks.today ? " в " + d.time : "")));
    main.append(el("div", "d-body", d.text), meta);
    row.append(tick, main);
    return row;
  }
  function drawTasks() {
    if (!subBox || !subBox.isConnected || !tasks || tab !== "tasks") return;
    const waiting = tasks.tasks.filter(t => !t.past), late = tasks.tasks.filter(t => t.past);
    const doneNow = tasks.done.filter(d => d.day === tasks.today), older = tasks.done.filter(d => d.day !== tasks.today);
    const today = waiting.filter(t => t.day === tasks.today), left = today.length + late.length, all = left + doneNow.length;
    const text = el("div", "p-herotext"), next = today[0];
    text.append(el("div", "p-herosub", "Сегодня, " + nice(tasks.today)),
      el("div", "p-big", left ? left + " " + word(left, "дело", "дела", "дел") : doneNow.length ? "Всё сделано 🎉" : "Свободный день 🌿"),
      el("div", "p-herosub", next ? "Дальше в " + next.time + ": " + (next.text.length > 40 ? next.text.slice(0, 40) + "…" : next.text)
        : late.length ? "Напомнил, но ещё не отмечено" : "Запишите, что не забыть"));
    taskHero.replaceChildren(text);
    if (all) taskHero.append(ring(doneNow.length / all, doneNow.length + "/" + all, 80, true));

    subBox.replaceChildren();
    const group = (title, rows, make) => {
      if (!rows.length) return;
      subBox.append(el("div", "label", title));
      for (const x of rows) subBox.append(make(x));
    };
    const tomorrow = shiftIso(tasks.today, 1);
    group("🔔 Ждут вас", late, taskRow);
    group("Сегодня", today, taskRow);
    group("Завтра", waiting.filter(t => t.day === tomorrow), taskRow);
    group("Позже", waiting.filter(t => t.day > tomorrow), taskRow);
    group("📌 Когда-нибудь", waiting.filter(t => !t.day), taskRow);
    if (!waiting.length && !late.length) subBox.append(el("div", "empty", "Впереди пусто. Добавьте дело сверху или скажите боту «напомни…»."));
    group("✅ Сделано сегодня · " + doneNow.length, doneNow, doneRow);
    if (older.length) {
      subBox.append(button("more", showOlder ? "Скрыть сделанное раньше" : "Сделано раньше · " + older.length, () => { showOlder = !showOlder; drawTasks(); }));
      if (showOlder) for (const d of older) subBox.append(doneRow(d));
    }
  }
  function renderTasks() {
    taskHero = el("div", "p-hero row");
    const add = el("div", "d-new"), text = el("input", "d-text"), quick = el("div", "p-chips t-quick");
    text.value = taskDraft; text.placeholder = "Что не забыть?"; text.maxLength = 500; text.oninput = () => { taskDraft = text.value; };
    let busy = false;
    const save = async when => {
      if (!text.value.trim()) { toast("Сначала напишите, что сделать"); return text.focus(); }
      if (busy) return;
      busy = true;
      if (await subChange("POST", "/api/path/tasks", {text: text.value, when}, loadTasks)) {
        text.value = taskDraft = "";
        toast(when === "none" ? "Записано 📌" : "Напомню ⏰");
      }
      busy = false;
    };
    const evening = tasks && tasks.now >= "19:00" ? "Завтра вечером" : "Вечером в 19";
    for (const [key, title] of [["hour", "Через час"], ["evening", evening], ["morning", "Завтра в 9"], ["none", "📌 Без времени"]])
      quick.append(button("p-chip", title, () => { haptic("tap"); save(key); }));
    quick.append(button("p-chip", "📅 Выбрать", () => { haptic("tap"); if (tasks) openTask(null); }));
    add.append(text, quick);
    subBox = el("div");
    root.append(taskHero, add, el("div", "hint d-say", "🎙 Голосом: «напомни завтра в 10 позвонить маме», «напоминай каждый день в 9 пить таблетки»."), subBox);
    drawTasks(); loadTasks();
  }

  function renderNotes() {
    const tabs = el("div", "seg m-tabs");
    for (const [key, title] of SUBS) tabs.append(button(sub === key ? "on" : "", title, () => { if (sub !== key) { sub = key; haptic("tap"); window.scrollTo(0, 0); render(); } }));
    root.append(tabs);
    ({diary: renderDiary, ideas: renderMemos})[sub]();
  }
  function renderDiary() {
    const today = data.today, start = Math.floor(Date.parse(today) / 86400000);
    const write = el("div", "d-new"), ask = el("div", "d-ask"), question = el("b");
    const showQuestion = () => { question.textContent = PROMPTS[(start + turned) % PROMPTS.length]; };
    showQuestion();
    const other = button("d-turn", "↻", () => { turned++; haptic("tap"); showQuestion(); });
    other.setAttribute("aria-label", "Другой вопрос");
    ask.append(question, other);
    const text = area(draft, "Пишите свободно, хоть одну строчку…");
    const grow = () => { text.style.height = "auto"; text.style.height = Math.min(320, Math.max(96, text.scrollHeight + 2)) + "px"; };
    text.oninput = () => { draft = text.value; grow(); };
    write.append(ask, text, el("div", "d-how", "Как вы сегодня?"), moodRow(() => draftMood, m => draftMood = m), button("btn", "Сохранить запись", async () => {
      if (!text.value.trim()) return text.focus();
      if (await diaryChange("POST", "/api/path/journal", {text: text.value, mood: draftMood})) { draft = ""; draftMood = 0; turned++; render(); toast("Записано 📔"); }
    }));
    const find = input("search", query, {placeholder: "🔎 Слово или дата"});
    find.className = "d-find"; find.oninput = () => { query = find.value; drawEntries(); };
    const pickDate = button("d-datebtn", "📅", openCalendar), finder = el("div", "d-finder");
    pickDate.setAttribute("aria-label", "выбрать дату");
    finder.append(find, pickDate);
    const moods = el("div", "d-filter");
    FACES.forEach((face, i) => {
      const b = button(onMood === i + 1 ? "on" : "", face, () => {
        onMood = onMood === i + 1 ? 0 : i + 1; haptic("tap");
        moods.querySelectorAll("button").forEach((x, n) => x.classList.toggle("on", onMood === n + 1));
        drawEntries();
      });
      b.setAttribute("aria-label", "Показать записи с этим настроением");
      moods.append(b);
    });
    statBox = el("div");
    diaryBox = el("div");
    pastBox = el("div");
    root.append(statBox, write, el("div", "hint d-say", "🎙 Голосом: скажите боту «дневник» и говорите, или начните со слов «запиши в дневник…»."), pastBox, finder, moods, diaryBox);
    if (draft) requestAnimationFrame(grow);
    drawEntries();
    loadDiary();
  }

  /* ---------- settings: the same rows as the «Ещё» page of the money side ---------- */
  let general = null;   // time zone and role come with the common settings
  const PATH_HELP = [
    ["📔 Дневник", ["дневник", "запиши в дневник сегодня был хороший день"], "Можно голосом: скажите «дневник» и говорите следующим сообщением."],
    ["💡 Идеи и заметки", ["идея: открыть кофейню", "заметка: код от ворот 4512", "мои идеи", "мои заметки"]],
    ["⏰ Напоминания", ["напомни завтра в 10 позвонить маме", "напомни через 20 минут выключить духовку", "напоминай каждый день в 9 пить витамины", "мои напоминания"],
      "Оплата с суммой («напомни оплатить интернет 50 15 числа») попадает в список оплат."],
    ["✅ Привычки", ["мой путь", "сделал зарядку", "прошёл 8000 шагов", "выпил стакан воды"], "Отмечаются только привычки, которые вы выбрали."]];

  function section(title, rows, note) {
    const card = el("div", "card flush"); card.append(...rows.filter(Boolean));
    root.append(el("div", "label", title));
    if (card.childElementCount) root.append(card);
    if (note) root.append(el("div", "hint", note));
  }
  function toggleSet(icon, tint, title, hint, on, save, at, saveTime) {
    const box = input("checkbox", ""); box.className = "switch"; box.checked = on; box.setAttribute("aria-label", title);
    box.onchange = () => save(box.checked);
    const tail = el("span", "tail");
    if (on && at) {
      const time = input("time", at); time.setAttribute("aria-label", title + ": во сколько");
      time.onchange = () => time.value && saveTime(time.value);
      tail.append(time);
    }
    tail.append(box);
    return setRow(icon, tint, title, hint, tail, "div");
  }
  const prefsChange = body => change("PATCH", "/api/path/settings", body);
  function openPathHelp() {
    openSheet(sh => {
      sh.append(el("h3", "", "❓ Что умеет «Мой путь»"), el("div", "hint", "Нажмите на пример: он скопируется, останется вставить в чат с ботом и отправить."));
      for (const [title, examples, note] of PATH_HELP) {
        const box = el("div", "examples");
        for (const text of examples) box.append(button("example", text, async () => {
          haptic("tap"); toast(await copyText(text) ? "Скопировано: " + text : "Не получилось скопировать");
        }));
        sh.append(el("div", "label", title), box);
        if (note) sh.append(el("div", "hint", note));
      }
      sh.append(button("btn ghost", "Закрыть", closeSheet));
    });
  }
  function appRows() {
    const home = tg && tg.addToHomeScreen && tg.isVersionAtLeast("8.0")
      ? linkSet("📲", "#0ea5e9", "Значок на рабочий стол", "Открывать приложение одним нажатием", addHomeIcon) : null;
    let zone = null;
    if (general) {
      const tz = el("select"); general.timezones.forEach(z => tz.append(new Option(z.replace("_", " "), z))); tz.value = general.timezone;
      tz.onchange = async () => {
        try {
          await send("POST", "/api/settings", {timezone: tz.value}); general.timezone = tz.value;
          toast("Часовой пояс сохранён"); refresh(true); load();
        } catch (e) { toast("Не получилось сохранить"); }
      };
      zone = setRow("🕒", "#64748b", "Часовой пояс", "", tz, "div");
    }
    return [home,
      linkSet("🎨", "#ec4899", "Оформление", "Тема и цвета", openLook),
      zone,
      general && general.role === "owner" ? linkSet("👥", "#6366f1", "Пользователи", "Кому открыт бот", openUsers) : null,
      linkSet("❓", "#f43f5e", "Что умеет «Мой путь»", "Примеры фраз", openPathHelp)];
  }
  function renderPrefs() {
    section("Сообщения в чат", [
      toggleSet("☀️", "#f59e0b", "План на утро", "Что запланировано на сегодня", !!data.morning,
        on => prefsChange({morning: on ? data.morning || "08:00" : ""}), data.morning, at => prefsChange({morning: at})),
      toggleSet("🌙", "#8b5cf6", "Вечерняя проверка", "Если что-то не отмечено", data.remind,
        on => prefsChange({remind: on, evening: data.evening}), data.evening, at => prefsChange({remind: true, evening: at})),
      toggleSet("🕰", "#06b6d4", "В этот день", "Старые записи дневника", data.onthisday, on => prefsChange({onthisday: on}))]);
    section("Напоминания по привычкам", data.habits.map(h => {
      const what = [h.times.join(", "), h.every ? EVERY.find(x => x[0] === h.every)?.[1].toLowerCase() + " с " + h.start + " до " + h.finish : ""].filter(Boolean).join(" · ");
      return linkSet(h.icon, h.color, h.name, what ? "⏰ " + what : "без напоминаний", () => openHabit(h.id));
    }), data.habits.length ? "" : "Сначала добавьте привычки.");
    const app = el("div");
    const drawApp = () => {
      const card = el("div", "card flush"); card.append(...appRows().filter(Boolean));
      app.replaceChildren(el("div", "label", "Приложение"), card);
    };
    drawApp(); root.append(app);
    if (!general) api("/api/settings").then(st => { general = st; if (app.isConnected) drawApp(); }).catch(() => {});
    const exp = linkSet("📤", "#14b8a6", "Выгрузить в Excel", "Дневник, идеи и привычки", async () => {
      exp.disabled = true;
      try { await send("POST", "/api/path/export"); toast("Файл отправлен в чат с ботом"); }
      catch (e) { toast("Не получилось отправить"); } finally { exp.disabled = false; }
    });
    section("Данные", [exp, linkSet("🧹", "#0ea5e9", "Очистить чат за сегодня", "Записи в приложении останутся", openChatClear)]);
    root.append(el("div", "hint", "Время — " + data.tz + ". Записи личные и хранятся на сервере бота."));
  }

  function render() {
    const y = window.scrollY;
    root.replaceChildren();
    ({today: renderToday, med: () => window.PathMeditation.render(root), diary: renderNotes, tasks: renderTasks, stats: () => { renderStats(); renderAwards(); }, prefs: renderPrefs})[tab]();
    drawBar();
    window.scrollTo(0, y);
  }

  /* ---------- choosing and creating ---------- */
  function openCatalog() {
    let icon = ICONS[0], kind = "check";
    openSheet(sh => {
      const name = input("text", "", {maxlength: 40, placeholder: "например: растяжка"});
      const target = input("number", "10", {min: 1, step: "any", inputmode: "decimal"});
      const unit = input("text", "мин", {maxlength: 12});
      const draw = () => {
        const top = sh.scrollTop;
        sh.replaceChildren(el("div", "grab"), el("h3", "", "Привычки"));
        for (const group of data.groups) {
          const chips = el("div", "p-chips");
          for (const c of data.catalog.filter(x => x.group === group)) {
            const chip = button("p-chip" + (c.chosen ? " on" : ""), c.icon + " " + c.name, async () => {
              const mine = data.habits.find(h => h.slug === c.slug);
              const ok = mine ? await change("DELETE", "/api/path/habit?id=" + mine.id) : await change("POST", "/api/path/habit", {slug: c.slug});
              if (ok) draw();
            });
            chip.style.setProperty("--c", c.color);
            chips.append(chip);
          }
          sh.append(el("div", "label", group), chips);
        }
        const icons = el("div", "p-icons");
        for (const i of ICONS) icons.append(button(i === icon ? "on" : "", i, () => { icon = i; draw(); }));
        const kinds = el("div", "seg");
        for (const [k, t] of [["check", "Сделал / нет"], ["count", "Считать количество"]])
          kinds.append(button(kind === k ? "on" : "", t, () => { kind = k; draw(); }));
        sh.append(el("div", "label", "Своя привычка"), field("Название", name), icons, kinds);
        if (kind === "count") sh.append(field("Сколько в день", target), field("В чём считать", unit));
        sh.append(button("btn", "Добавить свою", async () => {
          if (!name.value.trim()) return name.focus();
          const body = {name: name.value.trim(), icon, kind, target: Number(target.value) || 1, unit: unit.value.trim()};
          if (await change("POST", "/api/path/habit", body)) { name.value = ""; closeSheet(); toast("Привычка добавлена"); }
        }), button("btn ghost", "Готово", closeSheet));
        sh.scrollTop = top;
      };
      draw();
    });
  }

  /* ---------- one habit ---------- */
  /* what one press of «+» adds, by what the habit counts in */
  const QUICK = {"шагов": [1000, 2000, 5000], "стак.": [1], "мин": [5, 10, 15], "стр.": [5, 10, 20], "ч": [0.5, 1]};
  const quickOf = h => QUICK[h.unit] || [...new Set([Math.max(1, Math.round(h.target / 4)), Math.max(1, Math.round(h.target / 2))])];
  const short = n => n >= 10000 ? Math.round(n / 1000) + "к" : n >= 1000 ? String(Math.round(n / 100) / 10).replace(".", ",") + "к" : plain(Math.round(n * 10) / 10);
  const kindText = h => h.kind === "count" ? "Цель: " + plain(h.target) + " " + h.unit + " в день"
    : h.kind === "week" ? "Цель: " + plain(h.target) + " " + word(h.target, "раз", "раза", "раз") + " в неделю" : "Один раз в день";
  const AUTO_TEXT = {expenses: "Отмечается само, когда вы записываете траты.", save: "Отмечается само, когда вы откладываете в копилку."};
  const daysText = d => d === "1111111" ? "каждый день" : WEEK.filter((_, i) => d[i] === "1").join(", ");

  function openHabit(id) {
    openSheet(sh => {
      let day = data.today;
      const open = new Set(), box = el("div", "p-habit");
      const patch = async (h, body) => { if (await change("PATCH", "/api/path/habit", {id: h.id, ...body})) draw(); };
      const put = async (h, value) => { if (await change("POST", "/api/path/mark", {id: h.id, day, value})) draw(); };
      /* a closed section shows one line; pressing it opens the settings */
      const fold = (key, title, summary, body) => {
        const wrap = el("div", "p-fold" + (open.has(key) ? " on" : ""));
        const head = button("p-foldhead", "", () => { open.has(key) ? open.delete(key) : open.add(key); draw(); });
        head.append(el("span", "", title), el("span", "muted", summary + (open.has(key) ? "  ▴" : "  ▾")));
        wrap.append(head);
        if (open.has(key)) { const inner = el("div", "p-foldbody"); inner.append(...body()); wrap.append(inner); }
        return wrap;
      };
      /* the part you use every day: today's amount, right at the top */
      const today = h => {
        const card = el("div", "p-today"), value = valueOn(h, day), off = offOn(h, day), done = doneOn(h, day);
        const when = el("div", "p-todayhead");
        when.append(el("b", "", day === data.today ? "Сегодня" : nice(day)));
        if (day !== data.today) when.append(button("p-chip", "К сегодня", () => { day = data.today; draw(); }));
        card.append(when);
        if (h.auto) {
          card.append(el("div", "p-autoinfo", (done ? "✅ " : "⏳ ") + (AUTO_TEXT[h.slug] || "Отмечается само по вашим записям.")));
        } else if (h.kind === "count") {
          const top = el("div", "p-todaytop"), text = el("div", "p-todaytext");
          text.append(el("div", "p-big2", plain(value)), el("div", "p-sub", "из " + plain(h.target) + " " + h.unit +
            (value > h.target ? " · перевыполнили 🎉" : done ? " · цель выполнена 🎉" : " · осталось " + plain(Math.round((h.target - value) * 10) / 10))));
          top.append(ring(value / h.target, Math.round(value / h.target * 100) + "%", 84), text);
          card.append(top);
          const quick = el("div", "p-chips p-quick");
          for (const q of quickOf(h)) quick.append(button("p-chip on", "+" + plain(q), () => put(h, Math.round((value + q) * 100) / 100)));
          if (value > 0) quick.append(button("p-chip", "↩︎ Сбросить", () => put(h, 0)));
          card.append(quick);
          const exact = input("number", "", {min: 0, step: "any", inputmode: "decimal", placeholder: "Или точно, " + h.unit});
          const row = el("div", "p-addtime");
          row.append(exact, button("p-chip", "Записать", () => {
            if (exact.value === "" || !(Number(exact.value) >= 0)) return exact.focus();
            put(h, Number(exact.value));
          }));
          card.append(row);
          if (h.unit === "мин" && day === data.today) card.append(button("btn", h.slug === "calm" ? "🧘 Начать дыхание" : "⏱ Запустить таймер", () => openTimer(h.id)));
        } else if (h.kind === "week") {
          const monday = shiftIso(data.today, -weekday(data.today)), dots = el("div", "p-days p-wk");
          for (let i = 0; i < 7; i++) {
            const iso = shiftIso(monday, i), on = doneOn(h, iso);
            const b = button(on ? "on" : "", "", async () => {
              if (await change("POST", "/api/path/mark", {id: h.id, day: iso, value: on ? 0 : 1})) draw();
            });
            b.append(el("span", "", WEEK[i]), el("b", "", String(Number(iso.slice(8)))));
            b.disabled = iso > data.today; dots.append(b);
          }
          card.append(el("div", "p-sub", "На этой неделе: " + h.week + " из " + plain(h.target) + (h.week >= h.target ? " 🎉" : "")), dots,
            el("div", "hint", "Нажмите на день, в который была тренировка."));
        } else {
          card.append(button("btn p-bigbtn" + (done ? " is-done" : ""), done ? "✓ Сделано · отменить" : "Отметить сделанным", () => put(h, done ? 0 : 1)));
        }
        if (day === data.today || off) card.append(button("btn ghost", off ? "↩️ Вернуть в план" : "🌿 Выходной (цепочка сохранится)", async () => {
          if (await change("POST", "/api/path/skip", {id: h.id, day, on: !off})) draw();
        }));
        return card;
      };
      const draw = () => {
        const h = data.habits.find(x => x.id === id);
        if (!h) return closeSheet();
        const top = sh.scrollTop;
        box.style.setProperty("--c", h.color);
        const head = el("div", "p-habithead"), title = el("div");
        title.append(el("h3", "", h.name), el("div", "p-sub", kindText(h) + (h.every || h.times.length ? " · " + (nextReminder(h) || "⏰") : "")));
        head.append(el("span", "p-icon big", h.icon), title);
        box.replaceChildren(head, today(h), tiles([[h.streak, "подряд"], [h.best, "рекорд"], [h.rate === null ? "—" : h.rate + "%", "за 30 дней"], [h.total, "всего"]]));

        if (h.kind === "count") {   // seven days with the amounts: easy to see what a normal day looks like
          const bars = el("div", "p-b7");
          for (let i = -6; i <= 0; i++) {
            const iso = shiftIso(data.today, i), v = valueOn(h, iso);
            const col = button("p-b7col" + (iso === day ? " pick" : "") + (doneOn(h, iso) ? " done" : ""), "", () => { day = iso; haptic("tap"); draw(); });
            const stem = el("div", "p-b7stem"), fill = el("i");
            fill.style.height = Math.min(100, v / h.target * 100) + "%"; stem.append(fill);
            col.append(el("small", "", v ? short(v) : "·"), stem, el("span", "", WEEK[weekday(iso)]));
            bars.append(col);
          }
          box.append(el("div", "label", "Последние 7 дней"), bars);
        }

        const cal = el("div", "p-cal");
        for (const d of WEEK) cal.append(el("span", "p-wd", d));
        const wd = weekday(data.today);
        for (let i = -wd - 28; i <= 6 - wd; i++) {
          const iso = shiftIso(data.today, i), part = h.kind === "count" && valueOn(h, iso) && !doneOn(h, iso);
          const b = button("p-day" + (doneOn(h, iso) ? " done" : "") + (part ? " part" : "") + (offOn(h, iso) ? " off" : "") + (i === 0 ? " today" : "") +
            (iso === day ? " pick" : "") + (planned(h, iso) ? "" : " rest"), String(Number(iso.slice(8))), () => { day = iso; haptic("tap"); draw(); });
          b.disabled = i > 0 || i < -34;
          cal.append(b);
        }
        box.append(el("div", "label", "Пять недель"), cal, el("div", "hint", "Нажмите на день, чтобы посмотреть или исправить его вверху."));

        if (h.kind !== "check") box.append(fold("goal", "🎯 Цель", h.kind === "week" ? plain(h.target) + " в неделю" : plain(h.target) + " " + h.unit, () => {
          const target = input("number", h.target, h.kind === "week" ? {min: 1, max: 7, inputmode: "numeric"} : {min: 1, step: "any", inputmode: "decimal"});
          return [field(h.kind === "week" ? "Сколько раз в неделю" : "Цель на день, " + h.unit, target),
            button("btn", "Сохранить цель", () => Number(target.value) > 0 ? patch(h, {target: Number(target.value)}) : target.focus()),
            el("div", "hint", "Новая цель считается и для прошлых дней: дни, где не дотянули до неё, перестанут быть «сделано».")];
        }));

        box.append(fold("remind", "⏰ Напоминания", h.every ? "каждые " + h.every + " мин" : h.times.length ? h.times.join(", ") : "нет", () => {
          const times = el("div", "p-chips");
          for (const t of h.times) times.append(button("p-chip on", t + "  ✕", () => patch(h, {times: h.times.filter(x => x !== t)})));
          if (!h.times.length && !h.every) times.append(el("span", "muted", "Времени пока нет"));
          const at = input("time", "09:00"), add = el("div", "p-addtime");
          add.append(at, button("p-chip", "➕ Добавить время", () => {
            if (!at.value) return at.focus();
            if (h.times.length >= 6) return toast("Не больше шести");
            patch(h, {times: [...h.times, at.value]});
          }));
          const every = el("select");
          for (const [v, t] of EVERY) { const o = el("option", "", t); o.value = v; o.selected = v === h.every; every.append(o); }
          every.onchange = () => patch(h, {every: Number(every.value)});
          const out = [times, add, field("Повторять в течение дня", every)];
          if (h.every) {
            const from = input("time", h.start), to = input("time", h.finish), pair = el("div", "p-pair");
            from.onchange = () => from.value && patch(h, {start: from.value});
            to.onchange = () => to.value && patch(h, {finish: to.value});
            pair.append(field("С", from), field("До", to)); out.push(pair);
          }
          out.push(el("div", "hint", "Напоминание приходит, только пока привычка на сегодня не выполнена."));
          return out;
        }));

        box.append(fold("plan", "📅 Расписание", daysText(h.days) + " · " + (data.parts[h.part] || "").replace(/^\S+\s/, "").toLowerCase(), () => {
          const days = el("div", "p-days");
          WEEK.forEach((d, i) => days.append(button(h.days[i] === "1" ? "on" : "", d, () => {
            const next = h.days.slice(0, i) + (h.days[i] === "1" ? "0" : "1") + h.days.slice(i + 1);
            if (next.includes("1")) patch(h, {days: next});
          })));
          const parts = el("div", "p-chips");
          for (const [k, t] of Object.entries(data.parts)) parts.append(button("p-chip" + (h.part === k ? " on" : ""), t, () => patch(h, {part: k})));
          return [el("div", "label", "Дни недели"), days, el("div", "label", "Где показывать"), parts];
        }));

        box.append(fold("look", "🎨 Вид", h.slug ? "цвет" : "название и цвет", () => {
          const colors = el("div", "p-colors"), out = [];
          if (!h.slug) {
            const name = input("text", h.name, {maxlength: 40});
            name.onchange = () => name.value.trim() && patch(h, {name: name.value.trim()});
            out.push(field("Название", name));
          }
          for (const c of data.colors) {
            const b = button(h.color === c ? "on" : "", "", () => patch(h, {color: c}));
            b.style.background = c; b.setAttribute("aria-label", "цвет " + c); colors.append(b);
          }
          return [...out, colors];
        }));

        if (h.money) box.append(fold("money", "💰 Деньги", h.price ? money(h.price) + " за день" : "не задано", () => {
          const price = input("number", h.price || "", {min: 0, step: "any", inputmode: "decimal", placeholder: "0"});
          price.onchange = () => patch(h, {price: Number(price.value || 0)});
          const out = [field("Сколько бережёт один такой день, " + data.symbol, price)];
          if (h.saved) out.push(el("div", "hint", "Уже сбережено: " + money(h.saved)));
          return out;
        }));

        box.append(button("btn ghost", "Убрать привычку", async function () {
          if (this.dataset.sure !== "1") { this.dataset.sure = "1"; this.textContent = "Точно убрать? Нажмите ещё раз"; return; }
          if (await change("DELETE", "/api/path/habit?id=" + h.id)) { closeSheet(); toast("Убрана. Если вернёте, отметки сохранятся"); }
        }), button("btn ghost", "Закрыть", closeSheet));
        sh.scrollTop = top;
      };
      sh.replaceChildren(el("div", "grab"), box);
      draw();
    });
  }

  /* ---------- timer and breathing ---------- */
  function openTimer(id) {
    const h = data.habits.find(x => x.id === id);
    if (!h) return;
    const left = Math.max(1, Math.round(h.target - valueOn(h, data.today)) || h.target);
    openSheet(sh => {
      const breathing = h.slug === "calm";
      const stage = el("div", "p-timer"), circle = el("div", "p-breath" + (breathing ? " live" : "")), clock = el("div", "p-clock"), hint = el("div", "p-sub");
      stage.style.setProperty("--c", h.color);
      stage.append(circle, clock);
      let minutes = left, started = 0, tick = 0;
      const draw = seconds => { clock.textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0"); };
      const chips = el("div", "p-chips p-center");
      const choose = () => {
        chips.replaceChildren(...[...new Set([1, 5, 10, 20, left])].sort((a, b) => a - b).map(m =>
          button("p-chip" + (m === minutes ? " on" : ""), m + " мин", () => { if (!started) { minutes = m; choose(); draw(m * 60); } })));
      };
      const finish = async spent => {
        clearInterval(tick); started = 0;
        if (spent >= 1 && await change("POST", "/api/path/mark", {id: h.id, value: valueOn(h, data.today) + spent})) toast("Записано: " + spent + " мин ✨");
        closeSheet();
      };
      const go = button("btn", "▶️ Старт", () => {
        if (started) return finish(Math.round((Date.now() - started) / 60000));
        started = Date.now(); go.textContent = "Закончить и записать"; circle.classList.add("run"); haptic("tap");
        tick = setInterval(() => {
          if (!stage.isConnected || !$("sheetBg").classList.contains("on")) return clearInterval(tick);   // closed: nothing is written
          const passed = Math.floor((Date.now() - started) / 1000), rest = minutes * 60 - passed;
          if (breathing) hint.textContent = ["Вдох…", "Задержите дыхание", "Выдох…"][Math.floor(passed / 4) % 3];
          if (rest <= 0) { haptic("success"); return finish(minutes); }
          draw(rest);
        }, 250);
      });
      choose(); draw(minutes * 60);
      hint.textContent = breathing ? "Вдох 4 секунды, задержка 4, выдох 4" : "Не закрывайте это окно, пока идёт время";
      sh.append(el("h3", "", h.icon + " " + h.name), stage, hint, chips, go, button("btn ghost", "Отмена", closeSheet));
    });
  }

  /* ---------- goals ---------- */
  function openNewGoal() {
    openSheet(sh => {
      const name = input("text", "", {maxlength: 40, placeholder: "например: пробежать 100 км"});
      const target = input("number", "", {min: 0, step: "any", inputmode: "decimal", placeholder: "100"});
      const unit = input("text", "", {maxlength: 12, placeholder: "км, книг, раз"});
      sh.append(el("h3", "", "Новая цель"), field("Цель", name), field("Сколько нужно", target), field("В чём считать", unit),
        button("btn", "Создать", async () => {
          if (!name.value.trim()) return name.focus();
          if (!(Number(target.value) > 0)) return target.focus();
          if (await change("POST", "/api/path/goal", {name: name.value.trim(), target: Number(target.value), unit: unit.value.trim()})) closeSheet();
        }));
    });
  }

  function openGoal(g) {
    openSheet(sh => {
      const add = input("number", "", {step: "any", inputmode: "decimal", placeholder: "5"});
      sh.append(el("h3", "", g.name), el("div", "p-sub", plain(g.current) + " из " + plain(g.target) + " " + g.unit),
        field("Сколько добавить (с минусом — убавить)", add),
        button("btn", "Добавить", async () => {
          if (!Number(add.value)) return add.focus();
          if (await change("PATCH", "/api/path/goal", {id: g.id, add: Number(add.value)})) closeSheet();
        }),
        button("btn ghost", "Удалить цель", async () => {
          if (await change("DELETE", "/api/path/goal?id=" + g.id)) closeSheet();
        }));
    });
  }

  /* marks made in the chat show up here without reopening the app */
  const again = () => {
    if (mode !== "path" || document.hidden || $("sheetBg").classList.contains("on")) return;
    load(true);
    if (tab === "diary") ({diary: loadDiary, ideas: loadMemos})[sub]();
    if (tab === "tasks") loadTasks();
  };
  document.addEventListener("visibilitychange", again);
  window.addEventListener("focus", again);
  setInterval(again, 15000);

  let saved = "";
  try { saved = localStorage.getItem("space"); } catch (e) {}
  drawSwitch();
  if (location.search.includes("go=meditate")) {   // «Минута тишины» under a bell
    tab = "med"; window.PathMeditation.quick(); show("path");
  } else if (location.search.includes("go=remind")) {
    tab = "tasks"; show("path");
  } else if (location.search.includes("go=ideas")) {
    tab = "diary"; sub = "ideas"; show("path");
  } else if (location.search.includes("go=diary")) {
    tab = "diary"; show("path");
  } else if (saved === "path") show("path");
})();
