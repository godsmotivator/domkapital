"use strict";
/* The meditation screen of «Мой путь»: a timer with bells and background sound, the mindfulness bell
   for the rest of the day, and one bowl that both of them fill. All sounds are made here, on the device.
   Borrows el, api, send, input, field, toast, haptic from app.js. */
window.PathMeditation = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const WEEK = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"];
  const CHOICES = {
    minutes: [1, 3, 5, 10, 15, 20, 30, 45, 60].map(m => [m, m + " мин"]),
    bell: [["bowl", "🥣 Поющая чаша"], ["gong", "🪘 Гонг"], ["chime", "🎐 Колокольчик"]],
    prepare: [[0, "Сразу"], [10, "10 секунд"], [30, "30 секунд"]],
    interval: [["0", "Нет"], ["1", "Каждую минуту"], ["2", "Каждые 2 мин"], ["5", "Каждые 5 мин"], ["random", "🎲 Неожиданные"]],
    ending: [[1, "Один удар"], [3, "Три удара"]],
    sound: [["none", "🤫 Тишина"], ["rain", "🌧 Дождь"], ["sea", "🌊 Море"], ["wind", "🍃 Ветер"]],
    breath: [["none", "Свободное"], ["box", "Квадрат 4-4-4-4"], ["calm", "Успокоение 4-6"], ["sleep", "Перед сном 4-7-8"]],
  };
  const TITLES = {minutes: "Сколько сидим", bell: "Голос колокола", prepare: "Подготовка", interval: "Колокольчики во время практики",
    ending: "В конце", sound: "Фон", breath: "Дыхание"};
  const BREATH = {box: [["Вдох", 4], ["Держим", 4], ["Выдох", 4], ["Держим", 4]], calm: [["Вдох", 4], ["Выдох", 6]],
    sleep: [["Вдох", 4], ["Держим", 7], ["Выдох", 8]]};
  const MOODS = [["1", "😣"], ["2", "😕"], ["3", "😐"], ["4", "🙂"], ["5", "😌"]];
  const PRESETS = [
    ["☀️", "Утро", "10 мин · квадрат", {minutes: 10, bell: "bowl", interval: "0", sound: "none", breath: "box", ending: 3, prepare: 10}],
    ["⚡", "Пауза", "3 мин · 4-6", {minutes: 3, bell: "chime", interval: "0", sound: "none", breath: "calm", ending: 1, prepare: 0}],
    ["🌙", "Ко сну", "15 мин · дождь", {minutes: 15, bell: "bowl", interval: "0", sound: "rain", breath: "sleep", ending: 1, prepare: 30}]];
  const MINUTES = CHOICES.minutes.map(c => c[0]);

  const pick = {minutes: 10, bell: "bowl", prepare: 10, interval: "0", ending: 3, sound: "none", breath: "none"};
  try {
    const kept = JSON.parse(localStorage.getItem("meditation")) || {};
    for (const k of Object.keys(pick)) if (CHOICES[k].some(c => c[0] === kept[k])) pick[k] = kept[k];
  } catch (e) {}
  const keep = () => { try { localStorage.setItem("meditation", JSON.stringify(pick)); } catch (e) {} };

  let data = null, box = null, page = "sit";

  function button(cls, text, onclick) { const b = el("button", cls, text); b.type = "button"; b.onclick = onclick; return b; }
  const shape = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n; };
  const word = (n, one, few, many) => n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many;

  /* ---------- sound ---------- */
  let audio = null;
  function sound() {
    try {
      if (!audio) audio = new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === "suspended") audio.resume();
    } catch (e) { audio = null; }
    return audio;
  }
  const VOICES = {   // base pitch, then [ratio, loudness, seconds of ringing] for each overtone
    bowl: [216, [[1, .5, 9], [1.004, .3, 9], [2.76, .22, 6], [5.18, .08, 3.5], [8.16, .03, 2]]],
    gong: [98, [[1, .55, 10], [1.48, .3, 8], [2.13, .2, 6], [2.9, .12, 4], [4.1, .07, 2.5]]],
    chime: [660, [[1, .3, 3.5], [2, .14, 2.5], [3.01, .08, 1.5]]],
  };
  function strike(kind, delay = 0, loud = 1) {
    const ctx = sound();
    if (!ctx) return;
    const at = ctx.currentTime + delay, [base, parts] = VOICES[kind] || VOICES.bowl;
    for (const [ratio, gain, ring] of parts) {
      const osc = ctx.createOscillator(), amp = ctx.createGain();
      osc.frequency.value = base * ratio;
      amp.gain.setValueAtTime(0.0001, at);
      amp.gain.exponentialRampToValueAtTime(gain * .6 * loud, at + .015);
      amp.gain.exponentialRampToValueAtTime(0.0001, at + ring);
      osc.connect(amp).connect(ctx.destination);
      osc.start(at); osc.stop(at + ring + .1);
    }
  }
  /* rain, sea and wind are filtered noise, swelling slowly for the last two */
  function background(kind) {
    const ctx = kind !== "none" && sound();
    if (!ctx) return () => {};
    const buffer = ctx.createBuffer(1, ctx.sampleRate * 4, ctx.sampleRate), samples = buffer.getChannelData(0);
    let last = 0;
    for (let i = 0; i < samples.length; i++) {
      const white = Math.random() * 2 - 1;
      last = (last + .02 * white) / 1.02;
      samples[i] = kind === "rain" ? white * .5 : last * 3;
    }
    const source = ctx.createBufferSource(), filter = ctx.createBiquadFilter(), amp = ctx.createGain();
    source.buffer = buffer; source.loop = true;
    filter.type = kind === "wind" ? "bandpass" : "lowpass";
    filter.frequency.value = {rain: 3500, sea: 600, wind: 450}[kind];
    const level = {rain: .09, sea: .22, wind: .3}[kind];
    amp.gain.value = level;
    source.connect(filter).connect(amp).connect(ctx.destination);
    let wave = null;
    if (kind !== "rain") {
      wave = ctx.createOscillator(); const depth = ctx.createGain();
      wave.frequency.value = kind === "sea" ? .11 : .07;
      depth.gain.value = kind === "sea" ? level * .8 : 220;
      wave.connect(depth).connect(kind === "sea" ? amp.gain : filter.frequency);
      wave.start();
    }
    source.start();
    return () => { try { source.stop(); if (wave) wave.stop(); } catch (e) {} };
  }

  /* ---------- the bowl ---------- */
  function bowl(fill, onclick) {
    const b = button("m-bowl", "", onclick);
    b.setAttribute("aria-label", "ударить в чашу");
    const svg = shape("svg", {viewBox: "0 0 200 140"}), clip = "m-clip" + Math.floor(Math.random() * 1e6);
    for (let i = 0; i < 3; i++) svg.append(shape("ellipse", {class: "m-ripple", cx: 100, cy: 52, rx: 78, ry: 20}));
    const body = "M22 52 C22 108 58 128 100 128 C142 128 178 108 178 52 Z";
    const defs = shape("defs", {}), cut = shape("clipPath", {id: clip});
    cut.append(shape("path", {d: body})); defs.append(cut); svg.append(defs);
    svg.append(shape("path", {d: body, fill: "#8a5a2b"}));
    svg.append(shape("rect", {class: "m-water", x: 20, y: 128 - 70 * Math.max(.06, Math.min(1, fill)), width: 160, height: 90, fill: "#f4c56a", opacity: ".55", "clip-path": "url(#" + clip + ")"}));
    svg.append(shape("ellipse", {cx: 100, cy: 52, rx: 78, ry: 20, fill: "#3b2614", stroke: "#f4c56a", "stroke-width": 5}));
    svg.append(shape("path", {d: "M40 88 C70 100 130 100 160 88", fill: "none", stroke: "#f4c56a", "stroke-width": 2, opacity: ".7"}));
    b.append(svg);
    return b;
  }
  function ripple(node) { node.classList.remove("m-ring"); void node.getBoundingClientRect(); node.classList.add("m-ring"); }

  /* ---------- the sitting ---------- */
  function start() {
    const total = pick.minutes * 60, prepare = pick.prepare, plan = {...pick};
    const full = el("div", "m-full"), halo = el("div", "m-halo");
    const b = bowl(0, () => { strike(plan.bell); ripple(b); });
    halo.append(b);
    const clock = el("div", "m-time"), phase = el("div", "m-phase"), row = el("div", "m-buttons");
    full.append(halo, clock, phase, row);
    document.body.append(full);
    sound();
    let passed = -prepare, before = Date.now(), paused = false, stopNoise = () => {}, began = false, lock = null, tick = 0, over = false;
    const marks = [];   // seconds after the start at which the small bells ring
    if (plan.interval === "random") {
      for (let t = 40 + Math.random() * 80; t < total - 30; t += 60 + Math.random() * 150) marks.push(Math.round(t));
    } else if (Number(plan.interval)) {
      for (let t = plan.interval * 60; t < total - 10; t += plan.interval * 60) marks.push(t);
    }
    const awake = async () => { try { lock = await navigator.wakeLock.request("screen"); } catch (e) {} };
    const release = () => { try { if (lock) lock.release(); } catch (e) {} lock = null; };
    const end = () => { if (over) return; over = true; clearInterval(tick); stopNoise(); release(); };
    awake();

    function frame() {
      const now = Date.now();
      if (!paused) passed += (now - before) / 1000;
      before = now;
      if (passed < 0) { clock.textContent = String(Math.ceil(-passed)); phase.textContent = "Устройтесь удобно"; return; }
      if (!began) { began = true; strike(plan.bell); ripple(b); stopNoise = background(plan.sound); haptic("success"); }
      while (marks.length && passed >= marks[0]) { marks.shift(); strike(plan.interval === "random" ? "chime" : plan.bell, 0, .7); ripple(b); }
      const left = Math.max(0, Math.ceil(total - passed));
      clock.textContent = Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0");
      const steps = BREATH[plan.breath];
      if (steps) {
        let t = passed % steps.reduce((a, s) => a + s[1], 0), i = 0;
        while (t >= steps[i][1]) t -= steps[i++][1];
        phase.textContent = steps[i][0] + " · " + Math.ceil(steps[i][1] - t);
        const grow = steps[i][0] === "Вдох" ? t / steps[i][1] : steps[i][0] === "Выдох" ? 1 - t / steps[i][1] : i === 1 ? 1 : 0;
        halo.style.transform = "scale(" + (.82 + .28 * grow) + ")";
      } else phase.textContent = "Просто дышите";
      fillWater(passed / total);
      if (passed >= total) {
        end();
        for (let i = 0; i < plan.ending; i++) strike(plan.bell, i * 2.2);
        ripple(b); haptic("success");
        finish(total);
      }
    }
    function fillWater(share) { b.querySelector(".m-water").setAttribute("y", 128 - 70 * Math.max(.06, Math.min(1, share))); }

    async function finish(seconds) {
      let id = 0;
      try { id = (await send("POST", "/api/path/session", {seconds: Math.round(seconds)})).id; }
      catch (e) { toast("Не удалось записать практику"); }
      let mood = 0;
      const moods = el("div", "m-moods"), note = el("input", "m-note");
      note.maxLength = 200; note.placeholder = "Пара слов для дневника (по желанию)";
      for (const [v, face] of MOODS) {
        const m = button("", face, () => { mood = Number(v); moods.querySelectorAll("button").forEach(x => x.classList.toggle("on", x === m)); });
        moods.append(m);
      }
      const done = button("m-done", "Сохранить", async () => {
        if (id && (mood || note.value.trim())) { try { await send("PATCH", "/api/path/session", {id, mood, note: note.value}); } catch (e) {} }
        full.remove(); await refresh();
      });
      full.replaceChildren(el("div", "m-level", "Спасибо за тишину 🙏"),
        el("div", "m-phase", "+" + Math.max(1, Math.round(seconds / 60)) + " " + word(Math.max(1, Math.round(seconds / 60)), "капля", "капли", "капель") + " в чашу"),
        moods, el("div", "m-small", "Как вы сейчас?"), note, done);
    }

    const pause = button("", "⏸ Пауза", () => {
      paused = !paused; before = Date.now();
      pause.textContent = paused ? "▶️ Дальше" : "⏸ Пауза";
      if (paused) { stopNoise(); release(); } else { if (began) stopNoise = background(plan.sound); awake(); }
    });
    const stop = button("", "⏹ Закончить", () => {
      const seconds = Math.max(0, Math.min(total, passed));
      end();
      if (seconds >= 30) finish(seconds); else full.remove();
    });
    row.append(pause, stop);
    frame();
    tick = setInterval(frame, 250);
  }

  /* ---------- the screen ---------- */
  async function change(method, path, body) {
    try { await send(method, path, body); haptic("success"); await refresh(); return true; }
    catch (e) { haptic("error"); toast("Не получилось, попробуйте ещё раз"); return false; }
  }
  async function refresh() {
    try { data = await api("/api/path/meditation"); } catch (e) { if (!data) box.replaceChildren(el("div", "empty", "Не удалось загрузить.")); return; }
    draw();
  }

  function bellCard() {
    const bell = data.bell, card = el("div", "p-card p-set m-soft"), head = el("div", "p-sethead");
    const toggle = button("p-toggle" + (bell.on ? " on" : ""), "", () => change("PATCH", "/api/path/bell", {on: !bell.on}));
    toggle.setAttribute("aria-label", "колокол осознанности");
    toggle.append(el("i"));
    head.append(el("b", "", "🔔 Колокол осознанности"), toggle);
    card.append(head, el("div", "p-sub", "Напомнит вернуться в настоящий момент: сообщением от бота с одной короткой подсказкой."));
    if (!bell.on) return card;
    const modes = el("div", "seg");
    for (const [k, t] of [["random", "Неожиданно"], ["every", "Через равное время"]])
      modes.append(button(bell.mode === k ? "on" : "", t, () => change("PATCH", "/api/path/bell", {mode: k})));
    const many = el("select");
    const options = bell.mode === "random" ? [1, 2, 3, 4, 6, 8, 10, 12].map(n => [n, n + " " + word(n, "раз", "раза", "раз") + " в день"])
      : [[30, "каждые 30 минут"], [60, "каждый час"], [90, "каждые 1,5 часа"], [120, "каждые 2 часа"], [180, "каждые 3 часа"]];
    for (const [v, t] of options) { const o = el("option", "", t); o.value = v; o.selected = v === (bell.mode === "random" ? bell.count : bell.every); many.append(o); }
    many.onchange = () => change("PATCH", "/api/path/bell", {[bell.mode === "random" ? "count" : "every"]: Number(many.value)});
    const from = input("time", bell.start), to = input("time", bell.finish), pair = el("div", "p-pair");
    from.onchange = () => from.value && change("PATCH", "/api/path/bell", {start: from.value});
    to.onchange = () => to.value && change("PATCH", "/api/path/bell", {finish: to.value});
    pair.append(field("С", from), field("До", to));
    const days = el("div", "p-days");
    WEEK.forEach((d, i) => days.append(button(bell.days[i] === "1" ? "on" : "", d, () => {
      const next = bell.days.slice(0, i) + (bell.days[i] === "1" ? "0" : "1") + bell.days.slice(i + 1);
      if (next.includes("1")) change("PATCH", "/api/path/bell", {days: next});
    })));
    card.append(modes, field("Как часто", many), pair, days,
      el("div", "p-sub", "Сегодня впереди колоколов: " + data.left + ". Отвечено «я здесь»: " + data.moments_today + "."));
    return card;
  }

  const matches = set => Object.keys(set).every(k => pick[k] === set[k]);
  const dayText = d => Number(d.slice(8)) + "." + d.slice(5, 7);
  const spent = s => Math.max(1, Math.round(s / 60)) + " мин";

  function choose(key) {
    openSheet(sh => {
      sh.append(el("h3", "", TITLES[key]));
      for (const [value, title] of CHOICES[key]) {
        const on = pick[key] === value, row = button("m-opt" + (on ? " on" : ""), "", () => {
          pick[key] = value; keep(); haptic("tap");
          if (key === "bell") strike(value);
          if (key === "sound" && value !== "none") setTimeout(background(value), 2500);   // a short taste of it
          closeSheet(); draw();
        });
        row.append(el("span", "", title), el("b", "", on ? "✓" : ""));
        sh.append(row);
      }
    });
  }

  function levelLine() {
    const wrap = el("div", "m-levelline"), track = el("div", "m-track"), fill = el("i");
    fill.style.width = (data.level_to ? (data.drops - data.level_from) / (data.level_to - data.level_from) * 100 : 100) + "%";
    track.append(fill);
    wrap.append(el("div", "", data.level + " · " + data.drops + " " + word(data.drops, "капля", "капли", "капель")
      + (data.level_to ? " · до «" + data.next_level + "» " + (data.level_to - data.drops) : "")), track);
    return wrap;
  }

  /* everything needed to begin fits on one screen; the details hide behind rows */
  function drawSit() {
    const card = el("div", "m-hero");
    const b = bowl(data.level_to ? (data.drops - data.level_from) / (data.level_to - data.level_from) : 1,
      () => { strike(pick.bell); ripple(b); haptic("tap"); });
    const at = MINUTES.indexOf(pick.minutes);
    const step = by => {
      const next = MINUTES[at + by];
      if (next === undefined) return;
      pick.minutes = next; keep(); haptic("tap"); draw();
    };
    const less = button("m-step", "−", () => step(-1)), more = button("m-step", "+", () => step(1)), time = el("div", "m-dial");
    less.setAttribute("aria-label", "меньше"); more.setAttribute("aria-label", "больше");
    less.disabled = at === 0; more.disabled = at === MINUTES.length - 1;
    time.append(el("b", "", String(pick.minutes)), el("span", "", word(pick.minutes, "минута", "минуты", "минут")));
    const dial = el("div", "m-dialrow");
    dial.append(less, time, more);
    card.append(b, dial, button("m-go", "Начать", start), levelLine());
    box.append(card);

    const presets = el("div", "m-presets");
    for (const [icon, name, hint, set] of PRESETS) {
      const tile = button("m-preset" + (matches(set) ? " on" : ""), "", () => { Object.assign(pick, set); keep(); haptic("tap"); draw(); });
      tile.append(el("i", "", icon), el("b", "", name), el("span", "", hint));
      presets.append(tile);
    }
    box.append(presets);

    const list = el("div", "m-list");
    for (const key of ["bell", "sound", "breath", "interval", "prepare", "ending"]) {
      const row = button("m-item", "", () => choose(key));
      const value = CHOICES[key].find(c => c[0] === pick[key])[1];
      row.append(el("span", "", key === "interval" ? "Сигналы по ходу" : TITLES[key]), el("b", "", value + "  ›"));
      list.append(row);
    }
    box.append(list, el("div", "hint m-foot", "Не блокируйте телефон во время практики, иначе звук остановится."
      + (data.calm_habit ? " Она засчитается в привычку «Тишина или дыхание»." : "")));
  }

  function drawDiary() {
    const top = el("div", "m-hero m-slim");
    top.append(levelLine());
    box.append(top);
    const tiles = el("div", "p-tiles");
    for (const [v, t] of [[data.minutes, "минут всего"], [data.sessions, word(data.sessions, "практика", "практики", "практик")], [data.streak, "дней подряд"], [data.best, "рекорд, дней"]]) {
      const tile = el("div", "p-tile m-soft"); tile.append(el("b", "", String(v)), el("span", "", t)); tiles.append(tile);
    }
    box.append(tiles);
    const chart = el("div", "p-card m-soft"), bars = el("div", "p-bars"), most = Math.max(1, ...data.week.map(d => d.minutes));
    for (const d of data.week) {
      const col = el("div", "p-bar"), i = el("i"), stem = el("div", "p-stem");
      i.style.height = d.minutes / most * 100 + "%"; stem.append(i);
      col.append(el("span", "", d.minutes ? String(d.minutes) : " "), stem,
        el("span", "", WEEK[(new Date(d.day + "T00:00:00Z").getUTCDay() + 6) % 7]));
      bars.append(col);
    }
    chart.append(el("div", "p-sub", "Минуты за неделю"), bars); box.append(chart);
    if (!data.recent.length) return box.append(el("div", "empty", "Здесь появятся ваши практики."));
    const log = el("div", "m-list");
    for (const s of data.recent) {
      const line = button("m-log", "", () => openSheet(sh => {
        sh.append(el("h3", "", "Практика " + dayText(s.day) + " в " + s.time), el("div", "p-sub", s.note || "Без заметки"),
          button("btn ghost", "Удалить запись", async () => { if (await change("DELETE", "/api/path/session?id=" + s.id)) closeSheet(); }),
          button("btn ghost", "Закрыть", closeSheet));
      }));
      const left = el("div");
      left.append(el("div", "", dayText(s.day) + " · " + s.time + " · " + spent(s.seconds)));
      if (s.note) left.append(el("div", "p-sub", s.note));
      line.append(left, el("span", "", s.mood ? MOODS[s.mood - 1][1] : ""));
      log.append(line);
    }
    box.append(log);
  }

  function draw() {
    if (!box || !box.isConnected || !data) return;
    const y = window.scrollY;
    box.replaceChildren();
    const tabs = el("div", "seg m-tabs");
    for (const [k, t] of [["sit", "Практика"], ["bell", data.bell.on ? "Колокол •" : "Колокол"], ["diary", "Дневник"]])
      tabs.append(button(page === k ? "on" : "", t, () => { page = k; haptic("tap"); draw(); window.scrollTo(0, 0); }));
    box.append(tabs);
    if (page === "sit") drawSit();
    else if (page === "bell") box.append(bellCard());
    else drawDiary();
    window.scrollTo(0, y);
  }

  return {
    render(root) {
      box = el("div");
      root.append(box);
      if (data) draw(); else box.append(el("div", "skeleton"));
      refresh();
    },
    quick() { Object.assign(pick, {minutes: 1, prepare: 0, ending: 1, interval: "0"}); },
  };
})();
