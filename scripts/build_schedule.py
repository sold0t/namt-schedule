#!/usr/bin/env python3
"""
Собирает docs/data/schedule.json из xlsx-таблиц расписания НАМТ (по одной на курс).

Как читается таблица (у каждой пары две строки — «Над черт.» и «Под черт.»):
  * ячейка объединена на обе строки            → пара каждую неделю  (week = null)
  * заполнена только строка «Над черт.»         → только над чертой   (week = "над")
  * заполнена только строка «Под черт.»         → только под чертой   (week = "под")
  * в обеих строках разный текст                → две записи, над и под

Использование:
    python3 scripts/build_schedule.py 1_курс.xlsx 2_курс.xlsx 3_курс.xlsx 4_курс.xlsx
    python3 scripts/build_schedule.py --dir папка_с_xlsx [--out docs/data/schedule.json]

Нужен openpyxl (pip install openpyxl).
"""
import argparse
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота"]
GROUP_RE = re.compile(r"^\d{2}-\d{1,2}\s")
_FIO = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s[А-ЯЁ]\.\s?[А-ЯЁ]\."
# строка, где только фамилия(и) преподавателя: на 4 курсе ячейка занимает две строки (предмет / преподаватель)
TEACHER_ONLY = re.compile(rf"^{_FIO}(?:\s*[/,]\s*{_FIO})*$")


def clean(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def parse_sheet(ws) -> tuple:
    merged = {}
    for rng in ws.merged_cells.ranges:
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                merged[(r, c)] = rng

    def val(r, c):
        rng = merged.get((r, c))
        if rng:
            r, c = rng.min_row, rng.min_col
        return clean(ws.cell(r, c).value)

    def same_block(r1, r2, c):
        a, b = merged.get((r1, c)), merged.get((r2, c))
        return a is not None and a is b

    # заголовок с группами
    hdr_row, groups = None, []
    for r in range(1, 15):
        g = [(c, clean(ws.cell(r, c).value)) for c in range(1, ws.max_column + 1)
             if GROUP_RE.match(clean(ws.cell(r, c).value) + " ")]
        if len(g) >= 3:
            hdr_row, groups = r, g
            break
    if not groups:
        raise ValueError("не найден заголовок с группами")
    last_col = groups[-1][0] + 1  # правее — служебные дубли подписей

    # колонка «Над черт.» → слева номер пары, ещё левее день
    over_col = next(c for c in range(1, 8) for r in range(hdr_row + 1, hdr_row + 6)
                    if clean(ws.cell(r, c).value).lower().startswith("над черт"))
    pair_col, day_col = over_col - 1, over_col - 2

    title = " ".join(clean(ws.cell(r, c).value) for r in range(1, 4) for c in range(1, 12))
    m = re.search(r"(\d)\s*-?\s*(?:го|й|ый|ого)?\s*курс", title, re.I)
    course = int(m.group(1)) if m else None
    prefix = int(groups[0][1][:2])

    result = {name: {d: [] for d in DAYS} for _, name in groups}
    spans = []
    for i, (c, name) in enumerate(groups):
        end = (groups[i + 1][0] - 1) if i + 1 < len(groups) else last_col
        spans.append((name, c, end))

    # 1) строки «Над/Под» → блоки пар. В блоке может не хватать одной из строк
    #    (например, у субботней 1-й пары есть только «Под черт.»).
    blocks, day = [], None
    for r in range(hdr_row + 1, ws.max_row + 1):
        d = val(r, day_col).lower()
        if d in DAYS:
            day = d
        role_txt = val(r, over_col).lower()
        role = "над" if role_txt.startswith("над черт") else "под" if role_txt.startswith("под черт") else None
        if day is None or role is None:
            continue
        pm = re.search(r"\d+", val(r, pair_col))
        if not pm:
            continue
        pair = int(pm.group())
        cur = blocks[-1] if blocks else None
        if (role == "под" and cur and cur["day"] == day and cur["pair"] == pair
                and cur["над"] is not None and cur["под"] is None and cur["над"] == r - 1):
            cur["под"] = r
        else:
            blocks.append({"day": day, "pair": pair, "над": r if role == "над" else None,
                           "под": r if role == "под" else None})

    # 2) содержимое блоков по группам
    def room_of(r, c0, c1):
        if r is None:
            return ""
        parts = []
        for c in range(c0 + 1, c1 + 1):
            v = val(r, c)
            if v and v != "-" and v not in parts:
                parts.append(v)
        return "/".join(parts)

    for blk in blocks:
        ro_, ru_ = blk["над"], blk["под"]
        for name, c0, c1 in spans:
            so = val(ro_, c0) if ro_ else ""
            su = val(ru_, c0) if ru_ else ""
            ro, ru = room_of(ro_, c0, c1), room_of(ru_, c0, c1)
            both = ro_ is not None and ru_ is not None
            if both and so and su and TEACHER_ONLY.match(su) and not TEACHER_ONLY.match(so):
                so, su = f"{so} {su}", ""
                every_forced = True
            else:
                every_forced = False
            every = every_forced or (both and (same_block(ro_, ru_, c0) or (so and so == su and ro == ru)))
            if every:
                entries = [(None, so, ro or ru)] if so else []
            else:
                entries = ([("над", so, ro)] if so else []) + ([("под", su, ru)] if su else [])
            for week, subj, room in entries:
                result[name][blk["day"]].append(
                    {"pair": blk["pair"], "week": week, "subject": subj, "room": room})
    return course, prefix, result


def download_all(cfg: dict, dest: Path) -> list[Path]:
    """Скачивает xlsx всех курсов из Google Sheets (таблицы должны быть открыты «по ссылке»)."""
    files = []
    for course, url in sorted(cfg["schedule_sheets"].items()):
        u = url.split("/edit")[0].rstrip("/") + "/export?format=xlsx"
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (namt-miniapp updater)"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read()
        if not body.startswith(b"PK"):
            raise RuntimeError(f"курс {course}: Google вернул не xlsx (таблица закрыта для просмотра?)")
        f = dest / f"course{course}.xlsx"
        f.write_bytes(body)
        files.append(f)
    return files


def count_entries(data: dict) -> int:
    return sum(len(v) for c in data.values() for g in c.values() for v in g.values())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--dir")
    ap.add_argument("--download", action="store_true", help="скачать xlsx из Google Sheets (ссылки из config.json)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "data" / "schedule.json"))
    args = ap.parse_args()
    files = [Path(f) for f in args.files]
    if args.dir:
        files += sorted(Path(args.dir).glob("*.xlsx"))
    tmp = None
    if args.download:
        cfg = json.loads((ROOT / "docs" / "data" / "config.json").read_text(encoding="utf-8"))
        tmp = tempfile.TemporaryDirectory()
        try:
            files += download_all(cfg, Path(tmp.name))
        except Exception as e:
            print(f"Не удалось скачать расписание: {e}", file=sys.stderr)
            return 1
    if not files:
        ap.error("укажи xlsx-файлы, --dir или --download")

    parsed = []
    for f in files:
        wb = openpyxl.load_workbook(f)
        ws = wb["Лист1"] if "Лист1" in wb.sheetnames else wb.worksheets[0]
        course, prefix, data = parse_sheet(ws)
        parsed.append([f, course, prefix, data])
    # курс не найден в заголовке → определяем по году набора (26 → 1 курс, 25 → 2 …)
    by_prefix = sorted({p[2] for p in parsed}, reverse=True)
    out = {}
    for f, course, prefix, data in parsed:
        course = course or (by_prefix.index(prefix) + 1)
        out[str(course)] = data
        print(f"{f.name}: курс {course}, групп {len(data)}, записей {count_entries({'x': data})}")
    out = dict(sorted(out.items()))

    out_path = Path(args.out)
    try:
        old = json.loads(out_path.read_text(encoding="utf-8"))
    except Exception:
        old = None
    # защита: не затираем рабочие данные, если таблицу разобрали подозрительно плохо
    if old and count_entries(out) < 0.7 * count_entries(old):
        print("Новое расписание подозрительно короче старого — файл не обновлён", file=sys.stderr)
        return 1
    if old == out:
        print("Расписание не изменилось")
        return 0
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("schedule.json обновлён")
    return 0


if __name__ == "__main__":
    sys.exit(main())
