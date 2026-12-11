#!/usr/bin/env python3
"""
Скачивает таблицу замен НАМТ (Google Sheets, CSV) и превращает её в
docs/data/replacements.json. Запускается из GitHub Actions каждые ~10 минут.

Только стандартная библиотека. Парсер намеренно «терпимый»: не опирается на
номера колонок (пустые ячейки в таблице часто «схлопываются»), а узнаёт поля
по виду значения: группа вида 26-2, пара 1/2/«1,2», аудитория 303 / П303 / -.

Использование:
    python3 scripts/update_replacements.py              # скачать и обновить
    python3 scripts/update_replacements.py --input f.csv  # разобрать локальный файл
"""
import argparse
import csv
import io
import json
import re
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "data"

DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})(?:\.(\d{4}|\d{2}))?(?!\d)")
GROUP_START_RE = re.compile(r"^\s*\d{2}-\d{1,2}(?!\d)")
GROUP_RE = re.compile(r"(?<!\d)(\d{2}-\d{1,2})(?!\d)")
PAIR_RE = re.compile(r"^\d{1,2}(\s*[,;/\-–]\s*\d{1,2})*$")
ROOM_WORDS = {"-", "—", "–", "а/з", "с/з", "сз", "спортзал", "спорт зал", "акт.зал", "актовый зал"}
ROOM_RE = re.compile(r"^[A-Za-zА-Яа-я]{0,2}\d{1,3}(?:\s*[/\-,]\s*[A-Za-zА-Яа-я]{0,2}\d{0,3})*$")
WEEK_OVER_RE = re.compile(r"над\s+черт", re.I)
WEEK_UNDER_RE = re.compile(r"под\s+черт", re.I)


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (namt-miniapp updater)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8-sig")


def parse_date_in(text: str, today: date) -> date | None:
    m = DATE_RE.search(text)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    if y is None:
        year = today.year
    else:
        year = int(y) + (2000 if len(y) == 2 else 0)
    try:
        return date(year, mo, d)
    except ValueError:
        return None


def looks_like_room(c: str) -> bool:
    c = c.strip()
    return c.lower() in ROOM_WORDS or bool(ROOM_RE.match(c))


def parse_table_row(cells: list[str], hdr: dict) -> dict | None:
    ne = [(i, c.strip()) for i, c in enumerate(cells) if c.strip()]
    if not ne:
        return None
    group_raw = ne[0][1]
    groups = GROUP_RE.findall(group_raw)
    if not groups:
        return None
    rest = ne[1:]

    # пара — первая «числовая» ячейка сразу после группы
    pair = ""
    if rest and PAIR_RE.match(rest[0][1]):
        pair = rest[0][1]
        rest = rest[1:]

    # аудитория: по колонке из заголовка, иначе — последняя ячейка, похожая на аудиторию
    room = ""
    ir = hdr.get("room")
    if ir is not None and ir < len(cells) and cells[ir].strip():
        room = cells[ir].strip()
        rest = [(i, c) for i, c in rest if i != ir]
    elif rest and looks_like_room(rest[-1][1]):
        room = rest[-1][1]
        rest = rest[:-1]

    names = [c for _, c in rest]
    return {
        "groups": groups,
        "group": group_raw,
        "pair": pair,
        "who_replaces": names[0] if names else "",
        "who_replaced": names[1] if len(names) > 1 else "",
        "note": "; ".join(names[2:]) if len(names) > 2 else "",
        "room": "" if room in ("-", "—", "–") else room,
        "raw": [c for _, c in ne],
    }


def parse(csv_text: str, today: date | None = None) -> list[dict]:
    today = today or date.today()
    rows = list(csv.reader(io.StringIO(csv_text)))

    days: dict[date, dict] = {}
    cur: date | None = None
    in_table = False
    hdr: dict = {}

    for row in rows:
        nonempty = [c.strip() for c in row if c.strip()]
        if not nonempty:
            continue
        text = " ".join(nonempty)
        low = [c.lower() for c in nonempty]

        # заголовок таблицы: «Группа | Пара | ...»
        if any(c.startswith("групп") for c in low) and any(c.startswith("пар") for c in low):
            in_table = True
            hdr = {}
            for i, c in enumerate(row):
                cl = c.strip().lower()
                if "аудит" in cl or cl.startswith("каб"):
                    hdr["room"] = i
            continue

        # строка с данными замены
        if in_table and cur and GROUP_START_RE.match(nonempty[0]):
            item = parse_table_row(row, hdr)
            if item:
                days[cur]["items"].append(item)
            continue

        # служебные строки: дата / день недели / тип недели
        d = parse_date_in(text, today)
        if d:
            cur = d
            in_table = False
            hdr = {}
            days.setdefault(cur, {"date": cur, "week": None, "items": []})
        if cur:
            if WEEK_OVER_RE.search(text):
                days[cur]["week"] = "над"
            elif WEEK_UNDER_RE.search(text):
                days[cur]["week"] = "под"

    out = []
    for d in sorted(days):
        v = days[d]
        out.append({"date": d.isoformat(), "week": v["week"], "items": v["items"]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", help="локальный CSV вместо скачивания")
    ap.add_argument("--out", default=str(DATA / "replacements.json"))
    args = ap.parse_args()

    cfg = json.loads((DATA / "config.json").read_text(encoding="utf-8"))
    if args.input:
        raw = Path(args.input).read_text(encoding="utf-8-sig")
    else:
        try:
            raw = fetch(cfg["zamena_csv"])
        except Exception as e:  # сеть/доступ: данные не трогаем
            print(f"Не удалось скачать таблицу замен: {e}", file=sys.stderr)
            return 1
        if raw.lstrip().lower().startswith("<!doctype html") or "<html" in raw[:500].lower():
            print("Google вернул HTML вместо CSV (таблица закрыта для просмотра?)", file=sys.stderr)
            return 1

    days = parse(raw)
    out_path = Path(args.out)
    new = {"days": days}
    try:
        old = json.loads(out_path.read_text(encoding="utf-8"))
    except Exception:
        old = {}

    if {"days": old.get("days")} == new:
        print("Замены не изменились")
    else:
        new = {"updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **new}
        out_path.write_text(json.dumps(new, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Обновлено: {len(days)} дн., {sum(len(d['items']) for d in days)} замен")

    if not args.input:
        # Сырой CSV — для отладки, если формат таблицы поменяется
        (DATA / "zamena_raw.csv").write_text(raw, encoding="utf-8")
        # раз в неделю меняем файл, чтобы GitHub не отключил расписание из-за неактивности репозитория
        (DATA / "heartbeat.txt").write_text(date.today().strftime("%G-W%V") + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
