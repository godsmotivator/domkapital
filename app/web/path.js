"use strict";
/* «Мой путь»: a second space inside the app. It runs after app.js and only borrows its helpers
   (el, api, send, openSheet, closeSheet, toast, haptic, input, field); the money screens are not touched. */
(() => {
  const wrap = document.querySelector(".wrap"), nav = document.querySelector(".nav");
  if (!wrap || !nav) return;

  const switcher = el("div", "seg p-switch"), root = el("div", "p-root");
  root.hidden = true;
  document.body.prepend(switcher);
  wrap.after(root);
  let mode = "money", data = null, loading = false;

  function drawSwitch() {
    switcher.replaceChildren();
    for (const [key, title] of [["money", "💰 Деньги"], ["path", "🧭 Мой путь"]]) {
      const b = el("button", mode === key ? "on" : "", title); b.type = "button";
      b.onclick = () => { if (mode !== key) { haptic("tap"); show(key); } };
      switcher.append(b);
    }
  }
  function show(next) {
    mode = next;
    try { localStorage.setItem("space", next); } catch (e) {}
    wrap.hidden = nav.hidden = next === "path";
    root.hidden = next !== "path";
    document.body.classList.toggle("p-on", next === "path");   // green buttons in its sheets too
    drawSwitch(); window.scrollTo(0, 0);
    if (next === "path") load();
  }

  async function load(quiet) {
    if (loading) return;
    loading = true;
    try { data = await api("/api/path"); render(); }
    catch (e) { if (!quiet) root.replaceChildren(el("div", "empty", "Не удалось загрузить. Переключитесь ещё раз.")); }
    finally { loading = false; }
  }
  /* every change goes to the server first, then the screen is drawn from what it answers */
  async function change(method, path, body) {
    try { await send(method, path, body); haptic("success"); await load(); return true; }
    catch (e) { haptic("error"); toast("Не получилось, попробуйте ещё раз"); return false; }
  }

  const shiftIso = (iso, d) => { const x = new Date(iso + "T00:00:00Z"); x.setUTCDate(x.getUTCDate() + d); return x.toISOString().slice(0, 10); };
  const word = (n, one, few, many) => n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many;
  const streakText = h => h.streak ? "🔥 " + h.streak + " " + (h.kind === "week" ? word(h.streak, "неделя", "недели", "недель") : word(h.streak, "день", "дня", "дней")) : "";
  const need = h => h.kind === "count" ? h.target : 1;

  function tapValue(h) {
    if (h.value >= need(h)) return 0;
    return h.slug === "water" ? h.value + 1 : need(h);
  }
  function sub(h) {
    const parts = [];
    if (h.kind === "count") parts.push(plain(h.value) + " из " + plain(h.target) + " " + h.unit);
    if (h.kind === "week") parts.push(h.week + " из " + plain(h.target) + " на этой неделе");
    if (h.streak) parts.push(streakText(h));
    if (h.saved) parts.push("сбережено " + money(h.saved));
    if (h.auto && h.done) parts.push("отмечено по записям");
    return parts.join(" · ");
  }
  const money = n => S.hide ? "•••" : plain(n) + " " + data.symbol;

  function habitRow(h) {
    const row = el("div", "p-row" + (h.done ? " done" : ""));
    const check = el("button", "p-check", h.done ? "✓" : h.slug === "water" ? "+" : ""); check.type = "button";
    check.setAttribute("aria-label", "отметить: " + h.name);
    check.onclick = () => change("POST", "/api/path/mark", {id: h.id, value: tapValue(h)});
    const main = el("button", "p-main"); main.type = "button";
    main.append(el("div", "p-name", h.icon + " " + h.name));
    if (sub(h)) main.append(el("div", "p-sub", sub(h)));
    if (h.kind === "count") {
      const track = el("div", "track"), fill = el("div", "fill");
      fill.style.width = Math.min(100, h.value / h.target * 100) + "%";
      track.append(fill); main.append(track);
    }
    main.onclick = () => openHabit(h.id);
    row.append(main, check);
    return row;
  }

  function goalRow(g) {
    const row = el("button", "p-goal"); row.type = "button";
    const top = el("div", "p-goaltop");
    top.append(el("span", "", g.name), el("span", "muted", plain(g.current) + " из " + plain(g.target) + (g.unit ? " " + g.unit : "")));
    const track = el("div", "track"), fill = el("div", "fill");
    fill.style.width = Math.min(100, g.current / g.target * 100) + "%";
    track.append(fill); row.append(top, track);
    row.onclick = () => openGoal(g);
    return row;
  }

  function button(cls, text, onclick) {
    const b = el("button", cls, text); b.type = "button"; b.onclick = onclick; return b;
  }

  function render() {
    root.replaceChildren();
    const hs = data.habits, done = hs.filter(h => h.done).length, saved = hs.reduce((a, h) => a + h.saved, 0);
    if (!hs.length) {
      const hero = el("div", "p-hero");
      hero.append(el("div", "p-big", "Ваш путь начинается здесь"),
        el("div", "p-herosub", "Выберите 3–5 привычек для здоровья, энергии и денег. Остальные можно добавить позже."));
      root.append(hero, button("btn p-add", "➕ Выбрать привычки", openCatalog));
    } else {
      const hero = el("div", "p-hero");
      hero.append(el("div", "p-herosub", "Сегодня"), el("div", "p-big", done + " из " + hs.length));
      const track = el("div", "p-herotrack"), fill = el("i");
      fill.style.width = done / hs.length * 100 + "%"; track.append(fill); hero.append(track);
      const best = hs.reduce((a, h) => h.streak > a.streak ? h : a, hs[0]);
      const notes = [];
      if (best.streak > 1) notes.push("Лучшая цепочка: " + best.icon + " " + streakText(best));
      if (saved) notes.push("Сбережено: " + money(Math.round(saved * 100) / 100));
      if (done === hs.length) notes.push("Всё на сегодня сделано 🎉");
      for (const n of notes) hero.append(el("div", "p-herosub", n));
      root.append(hero);
      const list = el("div", "p-list");
      for (const h of hs) list.append(habitRow(h));
      root.append(list, button("more", "➕ Добавить привычку", openCatalog));
    }
    root.append(el("div", "label", "Цели"));
    for (const g of data.goals) root.append(goalRow(g));
    root.append(button("more", "🏁 Новая цель", openNewGoal));
    if (hs.length) {
      const remind = button("more", data.remind ? "🔔 Вечернее напоминание включено" : "🔕 Вечернее напоминание выключено",
        () => change("POST", "/api/path/remind", {on: !data.remind}));
      root.append(remind, el("div", "hint", "Придёт в чат после 21:00, только если что-то не отмечено. "
        + "Отмечать можно и голосом: «сделал зарядку», «прошёл 8000 шагов», «не курил»."));
    }
  }

  function openCatalog() {
    openSheet(sh => {
      const draw = () => {
        sh.replaceChildren(el("div", "grab"), el("h3", "", "Привычки"));
        for (const group of data.groups) {
          const chips = el("div", "p-chips");
          for (const c of data.catalog.filter(x => x.group === group)) {
            chips.append(button("p-chip" + (c.chosen ? " on" : ""), c.icon + " " + c.name, async () => {
              const mine = data.habits.find(h => h.slug === c.slug);
              const ok = mine ? await change("DELETE", "/api/path/habit?id=" + mine.id)
                : await change("POST", "/api/path/habit", {slug: c.slug});
              if (ok) draw();
            }));
          }
          sh.append(el("div", "label", group), chips);
        }
        const own = data.habits.filter(h => !h.slug);
        if (own.length) {
          const chips = el("div", "p-chips");
          for (const h of own) chips.append(button("p-chip on", h.icon + " " + h.name, () => openHabit(h.id)));
          sh.append(el("div", "label", "Свои"), chips);
        }
        const name = input("text", "", {maxlength: 40, placeholder: "например: растяжка"});
        sh.append(field("Своя привычка", name),
          button("btn", "Добавить свою", async () => {
            if (!name.value.trim()) return name.focus();
            if (await change("POST", "/api/path/habit", {name: name.value.trim()})) draw();
          }),
          button("btn ghost", "Готово", closeSheet));
      };
      draw();
    });
  }

  function openHabit(id) {
    openSheet(sh => {
      const draw = () => {
        const h = data.habits.find(x => x.id === id);
        if (!h) return closeSheet();
        sh.replaceChildren(el("div", "grab"), el("h3", "", h.icon + " " + h.name));
        const info = [streakText(h), h.total ? "отмечено " + h.total + " " + word(h.total, "раз", "раза", "раз") : ""].filter(Boolean);
        if (info.length) sh.append(el("div", "p-sub", info.join(" · ")));
        /* five weeks, Monday first; a tap corrects a past day */
        const done = new Set(h.days), cal = el("div", "p-cal");
        for (const d of ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]) cal.append(el("span", "p-wd", d));
        const weekday = (new Date(data.today + "T00:00:00Z").getUTCDay() + 6) % 7;
        for (let i = -weekday - 28; i <= 6 - weekday; i++) {
          const iso = shiftIso(data.today, i);
          const b = button("p-day" + (done.has(iso) ? " done" : "") + (i === 0 ? " today" : ""), String(Number(iso.slice(8))), async () => {
            if (await change("POST", "/api/path/mark", {id: h.id, day: iso, value: done.has(iso) ? 0 : need(h)})) draw();
          });
          b.disabled = i > 0 || i < -34;
          cal.append(b);
        }
        sh.append(cal);
        if (h.kind === "count") {
          const value = input("number", h.value || "", {min: 0, step: "any", inputmode: "decimal"});
          const target = input("number", h.target, {min: 1, step: "any", inputmode: "decimal"});
          sh.append(field("Сегодня, " + h.unit, value), field("Цель на день, " + h.unit, target),
            button("btn", "Сохранить", async () => {
              if (!await change("PATCH", "/api/path/habit", {id: h.id, target: Number(target.value)})) return;
              if (await change("POST", "/api/path/mark", {id: h.id, value: Number(value.value || 0)})) closeSheet();
            }));
        }
        if (h.kind === "week") {
          const target = input("number", h.target, {min: 1, max: 7, inputmode: "numeric"});
          sh.append(field("Сколько раз в неделю", target), button("btn", "Сохранить", async () => {
            if (await change("PATCH", "/api/path/habit", {id: h.id, target: Number(target.value)})) closeSheet();
          }));
        }
        if (h.money) {
          const price = input("number", h.price || "", {min: 0, step: "any", inputmode: "decimal", placeholder: "0"});
          sh.append(field("Сколько бережёт один такой день, " + data.symbol, price),
            button("btn", "Считать экономию", async () => {
              if (await change("PATCH", "/api/path/habit", {id: h.id, price: Number(price.value || 0)})) closeSheet();
            }));
        }
        sh.append(button("btn ghost", "Убрать привычку", async () => {
          if (await change("DELETE", "/api/path/habit?id=" + h.id)) { closeSheet(); toast("Убрана. Если вернёте, отметки сохранятся"); }
        }));
      };
      draw();
    });
  }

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
  const again = () => { if (mode === "path" && !document.hidden && !$("sheetBg").classList.contains("on")) load(true); };
  document.addEventListener("visibilitychange", again);
  window.addEventListener("focus", again);
  setInterval(again, 15000);

  let saved = "";
  try { saved = localStorage.getItem("space"); } catch (e) {}
  drawSwitch();
  if (saved === "path") show("path");
})();
