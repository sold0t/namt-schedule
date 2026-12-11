/* Telegram Mini App «Расписание НАМТ» — чистый JS, без сборки и сервера. */
(function () {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const tg = window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData !== undefined ? window.Telegram.WebApp : null;

  const S = {
    tab: "schedule", sched: null, repl: { days: [] }, cfg: null, anchor: null,
    group: null,            // {course:"1", name:"26-2 ОРП"}
    sel: null,              // выбранная дата YYYY-MM-DD
    repScope: "mine", repDate: null, loading: true, error: null,
  };

  /* ---------- Telegram ---------- */
  if (tg) {
    document.documentElement.classList.add("tg");
    try { tg.ready(); tg.expand(); } catch (e) {}
    try { tg.setHeaderColor && tg.setHeaderColor("secondary_bg_color"); tg.setBackgroundColor && tg.setBackgroundColor("secondary_bg_color"); } catch (e) {}
  }
  const haptic = () => { try { tg && tg.HapticFeedback && tg.HapticFeedback.selectionChanged(); } catch (e) {} };

  /* ---------- хранилище: Telegram CloudStorage → localStorage ---------- */
  const store = {
    get(key) {
      return new Promise((res) => {
        const local = () => { try { return localStorage.getItem(key); } catch (e) { return null; } };
        if (tg && tg.CloudStorage && tg.isVersionAtLeast && tg.isVersionAtLeast("6.9")) {
          let done = false;
          const t = setTimeout(() => { if (!done) { done = true; res(local()); } }, 1500);
          tg.CloudStorage.getItem(key, (err, v) => { if (done) return; done = true; clearTimeout(t); res(!err && v ? v : local()); });
        } else res(local());
      });
    },
    set(key, val) {
      try { localStorage.setItem(key, val); } catch (e) {}
      try { if (tg && tg.CloudStorage && tg.isVersionAtLeast("6.9")) tg.CloudStorage.setItem(key, val); } catch (e) {}
    },
  };

  /* ---------- загрузка данных ---------- */
  async function getJSON(name, fallback) {
    const lsKey = "cache:" + name;
    try {
      const r = await fetch(`data/${name}?t=${Math.floor(Date.now() / 60000)}`, { cache: "no-cache" });
      if (!r.ok) throw new Error(r.status);
      const j = await r.json();
      try { localStorage.setItem(lsKey, JSON.stringify(j)); } catch (e) {}
      return j;
    } catch (e) {
      try { const c = localStorage.getItem(lsKey); if (c) return JSON.parse(c); } catch (e2) {}
      if (fallback !== undefined) return fallback;
      throw e;
    }
  }

  async function init() {
    render();
    try {
      const [sched, cfg, repl, saved] = await Promise.all([
        getJSON("schedule.json"), getJSON("config.json"), getJSON("replacements.json", { days: [] }), store.get("group"),
      ]);
      S.sched = sched; S.cfg = cfg; S.repl = repl;
      if (saved) { try { const g = JSON.parse(saved); if (S.sched[g.course] && S.sched[g.course][g.name]) S.group = g; } catch (e) {} }
    } catch (e) {
      S.error = "Не удалось загрузить данные. Проверь интернет и открой приложение заново.";
    }
    S.loading = false;
    if (!S.error) {
      const now = L.nowMsk();
      S.anchor = L.pickAnchor(S.repl, S.cfg, now.date);
      S.sel = defaultDay(now.date);
    }
    render();
    if (!S.error && !S.group) openPicker();
    setInterval(() => { if (!document.hidden && S.tab !== "changes" && $("#sheet").hidden) render(true); }, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshRepl(); });
  }

  async function refreshRepl() {
    try { S.repl = await getJSON("replacements.json", S.repl); S.anchor = L.pickAnchor(S.repl, S.cfg, L.nowMsk().date); render(true); } catch (e) {}
  }

  const defaultDay = (today) => (L.weekday(today) === 6 ? L.addDays(today, 1) : today);

  /* ---------- помощники отображения ---------- */
  const fmtDay = (s) => { const [, m, d] = s.split("-").map(Number); return `${d} ${L.MONTHS[m - 1]}`; };
  const weekPill = (label) => label ? `<span class="pill ${label === "над" ? "over" : "under"}">${label} чертой</span>` : "";
  const dayRepl = (date) => S.repl.days.find((d) => d.date === date);
  const myReps = (date) => S.group ? L.repsForGroup(dayRepl(date), S.group.name) : [];

  function extLinks(root) {
    root.querySelectorAll("a[data-ext]").forEach((a) => a.addEventListener("click", (ev) => {
      if (tg && tg.openLink) { ev.preventDefault(); tg.openLink(a.href); }
    }));
  }

  /* ---------- экран: расписание ---------- */
  function viewSchedule() {
    if (!S.group) return `<div class="empty"><big>🎓</big>Выбери свою группу, чтобы увидеть расписание</div><div class="btnrow"><button class="btn primary" data-act="picker">Выбрать группу</button></div>`;
    const now = L.nowMsk();
    const mon = L.mondayOf(S.sel);
    const label = L.weekLabel(S.sel, S.anchor);
    const wd = L.weekday(S.sel);

    let h = `<div class="top"><button class="grp" data-act="picker">${esc(S.group.name)} <small>сменить</small></button>${weekPill(label)}</div>`;
    h += `<div class="weeknav"><button data-act="week" data-d="-7" aria-label="Предыдущая неделя">‹</button>
      <div class="mid">${fmtDay(mon)} – ${fmtDay(L.addDays(mon, 5))}${mon <= now.date && now.date <= L.addDays(mon, 6) ? "" : `<button class="today-btn" data-act="today">Сегодня</button>`}</div>
      <button data-act="week" data-d="7" aria-label="Следующая неделя">›</button></div>`;
    h += `<div class="days">` + L.DAY_SHORT.map((n, i) => {
      const date = L.addDays(mon, i);
      const cls = ["day", date === S.sel ? "sel" : "", date === now.date ? "today" : "", myReps(date).length ? "has" : ""].join(" ");
      return `<button class="${cls}" data-act="day" data-date="${date}"><span class="dn">${n}</span><span class="dd">${Number(date.slice(8))}</span><span class="mark"></span></button>`;
    }).join("") + `</div>`;

    const list = (S.sched[S.group.course][S.group.name] || {})[L.DAYS[wd]] || [];
    const lessons = L.lessonsFor(list, label);
    const reps = myReps(S.sel);
    const repByPair = new Map(); const repNoPair = [];
    for (const r of reps) {
      const ps = L.pairNums(r.pair);
      if (!ps.length) repNoPair.push(r);
      ps.forEach((p) => { if (!repByPair.has(p)) repByPair.set(p, []); repByPair.get(p).push(r); });
    }
    const bells = L.bellsFor(S.cfg, S.sel);
    const isToday = S.sel === now.date;

    const repHtml = (r) => `<div class="chg"><b>Замена:</b> ${esc(r.who_replaces || "уточни в таблице")}${r.who_replaced ? ` <span class="dim">вместо ${esc(r.who_replaced)}</span>` : ""}${r.room ? ` · ауд. ${esc(r.room)}` : ""}${r.note ? ` <span class="dim">(${esc(r.note)})</span>` : ""}</div>`;

    if (repNoPair.length) h += repNoPair.map((r) => `<div class="lesson" style="grid-template-columns:1fr"><div><div class="sub">⚠ Замена (пара не указана)</div>${repHtml(r)}</div></div>`).join("");

    const cards = lessons.map((l) => ({ pair: l.pair, items: l.items, reps: repByPair.get(l.pair) || [] }));
    for (const [p, rs] of repByPair) if (!lessons.some((l) => l.pair === p)) cards.push({ pair: p, items: [], reps: rs });
    cards.sort((a, b) => a.pair - b.pair);

    if (!cards.length && !repNoPair.length) {
      h += `<div class="empty"><big>😴</big>Занятий нет</div>`;
    }
    for (const c of cards) {
      const b = bells[c.pair];
      const st = isToday ? L.pairState(bells, c.pair, now.minutes) : "future";
      const cls = ["lesson", st === "now" ? "now" : "", st === "done" ? "done" : "", c.items.length ? "" : "only-chg"].join(" ");
      const entries = c.items.map((e) => {
        const { title, teacher } = L.splitSubject(e.subject);
        const tag = !label && e.only ? `<span class="wk">${e.only}</span>` : "";
        const room = (e.room || "").trim();
        return `<div class="entry"><div class="sub">${tag}${esc(title)}</div>${teacher ? `<div class="meta">${esc(teacher)}</div>` : ""}${room && room !== "-" ? `<span class="room">ауд. ${esc(room)}</span>` : ""}</div>`;
      }).join("");
      h += `<div class="${cls}"><div class="num"><b>${c.pair}</b><span>${b ? b[0] + "<br>" + b[1] : ""}</span></div><div>${entries || `<div class="sub">Пара по замене</div>`}${c.reps.map(repHtml).join("")}</div>${st === "now" ? `<span class="nowtag">идёт · до ${b[1]}</span>` : ""}</div>`;
    }

    if (!label) h += `<div class="note">Тип недели (над/под чертой) определить не удалось — показаны обе недели. Он берётся из таблицы замен.</div>`;
    h += `<div class="note"><a data-ext href="${esc(S.cfg.schedule_sheets[S.group.course])}" target="_blank" rel="noopener">Открыть исходную таблицу расписания</a></div>`;
    return h;
  }

  /* ---------- экран: замены ---------- */
  function repDates() {
    const now = L.nowMsk().date;
    const all = S.repl.days.map((d) => d.date);
    let ds = all.filter((d) => d >= L.addDays(now, -1));
    if (!ds.length) ds = all.slice(-3);
    return ds;
  }
  function pickRepDate(ds) {
    if (S.repDate && ds.includes(S.repDate)) return S.repDate;
    const now = L.nowMsk().date;
    return ds.find((d) => d >= now) || ds[ds.length - 1] || null;
  }

  function viewChanges() {
    const ds = repDates();
    S.repDate = pickRepDate(ds);
    const now = L.nowMsk().date;
    let h = `<h2>Замены</h2>`;
    if (S.group) h += `<div class="seg"><button data-act="scope" data-v="mine" class="${S.repScope === "mine" ? "on" : ""}">Моя группа · ${esc(L.groupNum(S.group.name))}</button><button data-act="scope" data-v="all" class="${S.repScope === "all" ? "on" : ""}">Все группы</button></div>`;
    else S.repScope = "all";

    if (!ds.length) {
      h += `<div class="empty"><big>✅</big>В таблице пока нет замен</div>`;
    } else {
      h += `<div class="chips">` + ds.map((d) => {
        const day = dayRepl(d);
        const n = S.repScope === "mine" && S.group ? L.repsForGroup(day, S.group.name).length : day.items.length;
        const wd = L.weekday(d);
        const name = d === now ? "Сегодня" : d === L.addDays(now, 1) ? "Завтра" : `${L.DAY_SHORT[wd] || "Вс"}, ${fmtDay(d)}`;
        return `<button class="chip ${d === S.repDate ? "on" : ""}" data-act="repdate" data-date="${d}">${name}<small>${n}</small></button>`;
      }).join("") + `</div>`;

      const day = dayRepl(S.repDate);
      const lbl = L.weekLabel(S.repDate, S.anchor);
      h += `<div class="top" style="margin-bottom:8px"><span class="dim">${L.DAY_SHORT[L.weekday(S.repDate)] || "Вс"}, ${fmtDay(S.repDate)}</span>${weekPill(lbl)}</div>`;
      let items = S.repScope === "mine" && S.group ? L.repsForGroup(day, S.group.name) : day.items.slice();
      items.sort((a, b) => (a.groups[0] || "").localeCompare(b.groups[0] || "", "ru", { numeric: true }) || (L.pairNums(a.pair)[0] || 0) - (L.pairNums(b.pair)[0] || 0));
      if (!items.length) h += `<div class="empty"><big>✅</big>${S.repScope === "mine" ? "Для твоей группы замен нет" : "Замен нет"}</div>`;
      const mineNum = S.group && L.groupNum(S.group.name);
      for (const r of items) {
        const mine = mineNum && r.groups.includes(mineNum);
        h += `<div class="rep ${mine && S.repScope === "all" ? "mine" : ""}"><div class="h"><div>${esc(r.group)}</div><span>${r.pair ? "пара " + esc(r.pair) : ""}</span></div>
          <div class="b">${r.who_replaces ? esc(r.who_replaces) : `<i>преподаватель не указан</i>`}${r.who_replaced ? ` <i>вместо ${esc(r.who_replaced)}</i>` : ""}${r.room ? ` · ауд. ${esc(r.room)}` : ""}${r.note ? ` <i>(${esc(r.note)})</i>` : ""}</div></div>`;
      }
    }
    const upd = S.repl.updated_at ? new Date(S.repl.updated_at).toLocaleString("ru-RU", { timeZone: "Europe/Moscow", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : null;
    h += `<div class="note">${upd ? `Таблица менялась: ${upd} (МСК). ` : ""}Данные подтягиваются каждые ~10 минут.</div>`;
    h += `<div class="btnrow"><a class="btn" data-ext href="${esc(S.cfg.zamena_sheet)}" target="_blank" rel="noopener">Открыть таблицу замен</a></div>`;
    return h;
  }

  /* ---------- экран: звонки ---------- */
  function viewBells() {
    const now = L.nowMsk();
    const row = (bells, active) => Object.keys(bells).sort((a, b) => a - b).map((p) => {
      const [s, e] = bells[p];
      const cur = active && L.pairState(bells, p, now.minutes) === "now";
      return `<div class="bell ${cur ? "now" : ""}"><b>${p === "0" ? "0 пара" : p + " пара"}</b><span class="t">${s} – ${e}</span></div>`;
    }).join("");
    const sat = L.weekday(now.date) === 5;
    return `<h2>Звонки</h2><div class="dim" style="margin:0 0 8px">Понедельник – пятница</div>${row(S.cfg.bells.weekday, !sat)}
      <div class="brk">Большой перерыв 11:40 – 12:10</div>
      <div class="dim" style="margin:14px 0 8px">Суббота</div>${row(S.cfg.bells.sat, sat)}`;
  }

  /* ---------- выбор группы ---------- */
  function openPicker(course) {
    const courses = Object.keys(S.sched).sort();
    course = course || (S.group && S.group.course) || courses[0];
    const names = Object.keys(S.sched[course]);
    const el = $("#sheet");
    el.innerHTML = `<div class="panel"><h3>Выбери группу</h3>
      <div class="seg">${courses.map((c) => `<button data-act="pcourse" data-c="${c}" class="${c === course ? "on" : ""}">${c} курс</button>`).join("")}</div>
      <div class="gl">${names.map((n) => `<button data-act="pgroup" data-c="${esc(course)}" data-n="${esc(n)}" class="${S.group && S.group.name === n ? "on" : ""}">${esc(n)}</button>`).join("")}</div></div>`;
    el.hidden = false;
    if (tg && tg.BackButton) { tg.BackButton.show(); tg.BackButton.onClick(closePicker); }
  }
  function closePicker() {
    $("#sheet").hidden = true;
    if (tg && tg.BackButton) { tg.BackButton.hide(); tg.BackButton.offClick(closePicker); }
  }

  /* ---------- рендер и события ---------- */
  function render(keepScroll) {
    const v = $("#view");
    const y = keepScroll ? v.scrollTop : 0;
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === S.tab));
    if (S.loading) v.innerHTML = `<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>`;
    else if (S.error) v.innerHTML = `<div class="empty"><big>📡</big>${esc(S.error)}</div>`;
    else v.innerHTML = S.tab === "schedule" ? viewSchedule() : S.tab === "changes" ? viewChanges() : viewBells();
    v.scrollTop = y;
    extLinks(v);
    const dot = $("#chg-dot");
    if (dot) { const now = L.nowMsk().date; dot.hidden = !(S.group && S.repl.days.some((d) => d.date >= now && L.repsForGroup(d, S.group.name).length)); }
  }

  function shiftDay(dir) {
    let d = L.addDays(S.sel, dir);
    if (L.weekday(d) === 6) d = L.addDays(d, dir);
    S.sel = d; render();
  }

  document.addEventListener("click", (ev) => {
    const t = ev.target.closest("[data-act],[data-tab]");
    if (!t) { if (ev.target.id === "sheet") closePicker(); return; }
    if (t.dataset.tab) { S.tab = t.dataset.tab; haptic(); render(); $("#view").scrollTop = 0; return; }
    const a = t.dataset.act;
    if (a === "picker") openPicker();
    else if (a === "pcourse") openPicker(t.dataset.c);
    else if (a === "pgroup") {
      S.group = { course: t.dataset.c, name: t.dataset.n };
      store.set("group", JSON.stringify(S.group));
      haptic(); closePicker(); render();
    }
    else if (a === "day") { S.sel = t.dataset.date; haptic(); render(true); }
    else if (a === "week") { S.sel = L.addDays(S.sel, Number(t.dataset.d)); haptic(); render(true); }
    else if (a === "today") { S.sel = defaultDay(L.nowMsk().date); render(true); }
    else if (a === "scope") { S.repScope = t.dataset.v; haptic(); render(true); }
    else if (a === "repdate") { S.repDate = t.dataset.date; haptic(); render(true); }
  });

  // свайп влево/вправо — соседний день
  let tx = 0, ty = 0;
  document.addEventListener("touchstart", (e) => { tx = e.touches[0].clientX; ty = e.touches[0].clientY; }, { passive: true });
  document.addEventListener("touchend", (e) => {
    if (S.tab !== "schedule" || !S.group || !$("#sheet").hidden) return;
    const dx = e.changedTouches[0].clientX - tx, dy = e.changedTouches[0].clientY - ty;
    if (Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 2) { haptic(); shiftDay(dx < 0 ? 1 : -1); }
  }, { passive: true });

  init();
})();
