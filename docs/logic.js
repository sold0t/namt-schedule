/* Чистая логика без DOM — используется в app.js и тестируется в Node. */
(function (root) {
  "use strict";

  const DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота"];
  const DAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб"];
  const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
  const DAY_MS = 86400000;

  /* ---------- даты (строки YYYY-MM-DD, арифметика в UTC, без часовых поясов) ---------- */
  const toUTC = (s) => { const [y, m, d] = s.split("-").map(Number); return Date.UTC(y, m - 1, d); };
  const fromUTC = (ms) => new Date(ms).toISOString().slice(0, 10);
  const addDays = (s, n) => fromUTC(toUTC(s) + n * DAY_MS);
  /** 0 = понедельник … 6 = воскресенье */
  const weekday = (s) => (new Date(toUTC(s)).getUTCDay() + 6) % 7;
  const mondayOf = (s) => addDays(s, -weekday(s));

  /** Текущие дата и время в Москве (НАМТ — Нижний Новгород, UTC+3, без переходов). */
  function nowMsk(date = new Date()) {
    const msk = new Date(date.getTime() + 3 * 3600000);
    const iso = msk.toISOString();
    return { date: iso.slice(0, 10), minutes: msk.getUTCHours() * 60 + msk.getUTCMinutes() };
  }

  /* ---------- неделя над / под чертой ---------- */
  /**
   * anchor = {date, label:'над'|'под'} — любая известная дата с типом недели.
   * Возвращает 'над' | 'под' | null (если опоры нет).
   */
  function weekLabel(dateStr, anchor) {
    if (!anchor) return null;
    const diffWeeks = Math.round((toUTC(mondayOf(dateStr)) - toUTC(mondayOf(anchor.date))) / (7 * DAY_MS));
    const same = ((diffWeeks % 2) + 2) % 2 === 0;
    return same ? anchor.label : (anchor.label === "над" ? "под" : "над");
  }

  /** Опорная дата с известным типом недели: сначала ручная из config (week_anchor), иначе из таблицы замен. */
  function pickAnchor(repl, cfg, today) {
    const a = cfg && cfg.week_anchor;
    if (a && a.date && (a.label === "над" || a.label === "под")) return { ...a, source: "config" };
    const cand = ((repl && repl.days) || []).filter((d) => d.week === "над" || d.week === "под");
    if (cand.length) {
      cand.sort((x, y) => Math.abs(toUTC(x.date) - toUTC(today)) - Math.abs(toUTC(y.date) - toUTC(today)));
      return { date: cand[0].date, label: cand[0].week, source: "table" };
    }
    return null;
  }

  /* ---------- расписание ---------- */
  const groupNum = (name) => String(name).trim().split(/\s+/)[0];

  /**
   * Пары на день с учётом типа недели. week в данных: null = каждую неделю, 'над' | 'под' = только на такой неделе.
   * label=null (тип недели неизвестен) → показываем всё, недельные записи помечаем (only).
   */
  function lessonsFor(list, label) {
    const by = new Map();
    for (const e of list || []) {
      if (label && e.week && e.week !== label) continue;
      if (!by.has(e.pair)) by.set(e.pair, []);
      by.get(e.pair).push({ ...e, only: e.week || null });
    }
    return [...by.keys()].sort((a, b) => a - b).map((pair) => ({ pair: Number(pair), items: by.get(pair) }));
  }

  /** «Предмет Фамилия И.О.» → {title, teacher}. Если фамилию не нашли — всё в title. */
  function splitSubject(s) {
    const str = String(s || "").trim();
    const m = str.match(/^(.*?)\s+([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s[А-ЯЁ]\.\s?[А-ЯЁ]?\.?.*)$/);
    return m && m[1] ? { title: m[1], teacher: m[2] } : { title: str, teacher: "" };
  }

  /* ---------- замены ---------- */
  const pairNums = (p) => (String(p || "").match(/\d+/g) || []).map(Number);

  function repsForGroup(day, group) {
    if (!day) return [];
    const g = groupNum(group);
    return day.items.filter((i) => (i.groups || []).includes(g));
  }

  /* ---------- звонки ---------- */
  const toMin = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
  function bellsFor(cfg, dateStr) {
    return weekday(dateStr) === 5 ? cfg.bells.sat : cfg.bells.weekday;
  }
  /** Состояние пары относительно текущего момента: 'now' | 'next' | 'done' | 'future' */
  function pairState(bells, pair, nowMin) {
    const b = bells[pair];
    if (!b) return "future";
    const s = toMin(b[0]), e = toMin(b[1]);
    if (nowMin >= s && nowMin < e) return "now";
    if (nowMin >= e) return "done";
    return "future";
  }

  const api = { DAYS, DAY_SHORT, MONTHS, toUTC, fromUTC, addDays, weekday, mondayOf, nowMsk, weekLabel,
    pickAnchor, groupNum, lessonsFor, splitSubject, pairNums, repsForGroup, toMin, bellsFor, pairState };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.L = api;
})(typeof window !== "undefined" ? window : globalThis);
