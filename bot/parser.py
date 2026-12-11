"""
Парсер замен расписания НАМТ из Google Sheets (CSV)
"""
import csv
import io
import re
from datetime import datetime, date
from typing import Optional

import aiohttp

from config import ZAMENA_CSV


async def fetch_csv(url: str) -> str:
    async with aiohttp.ClientSession() as session:
        async with session.get(url, headers={"User-Agent": "Mozilla/5.0"}) as resp:
            resp.raise_for_status()
            return await resp.text(encoding="utf-8")


def parse_date(text: str) -> Optional[date]:
    """Пытается распарсить дату вида 09.12.2026"""
    text = text.strip()
    for fmt in ("%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


async def get_zamena(target_date: Optional[date] = None) -> dict:
    """
    Возвращает словарь:
    {
        "date": date,
        "day_name": "Среда",
        "week": "НЕДЕЛЯ НАД ЧЕРТОЙ" | "НЕДЕЛЯ ПОД ЧЕРТОЙ" | None,
        "items": [
            {
                "group": "26-2",
                "pair": "3",
                "who_replaces": "Семаева С.Л.",
                "who_replaced": "Ионова В.Н.",
                "room": "227",
                "raw_pair": "3"
            },
            ...
        ]
    }
    """
    if target_date is None:
        target_date = date.today()

    raw = await fetch_csv(ZAMENA_CSV)
    reader = csv.reader(io.StringIO(raw))

    rows = list(reader)

    # Ищем блок с заменами на нужную дату
    current_date = None
    current_day = None
    current_week = None
    items = []
    in_table = False

    for row in rows:
        # Убираем пустые ячейки по краям
        cells = [c.strip() for c in row if c.strip()]

        if not cells:
            continue

        # Дата
        d = parse_date(cells[0]) if len(cells) == 1 else None
        if d:
            current_date = d
            in_table = False
            continue

        # День недели
        if cells[0] in ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"):
            current_day = cells[0]
            continue

        # Неделя
        if "НАД ЧЕРТОЙ" in cells[0].upper():
            current_week = "над чертой"
            continue
        if "ПОД ЧЕРТОЙ" in cells[0].upper():
            current_week = "под чертой"
            continue

        # Заголовок таблицы
        if "Группа" in cells and "Пара" in cells:
            in_table = True
            continue

        # Строки замен — собираем всё, потом отфильтруем по дате
        if in_table and current_date and len(cells) >= 3:
            group = cells[0]
            pair = cells[1] if len(cells) > 1 else ""
            who_replaces = cells[2] if len(cells) > 2 else ""
            who_replaced = cells[3] if len(cells) > 3 else ""
            room = cells[4] if len(cells) > 4 else ""

            # Иногда аудитория попадает не в ту колонку
            if (not room or room == "-") and who_replaced and who_replaced.replace("/", "").isdigit():
                room = who_replaced
                who_replaced = ""

            items.append({
                "date": current_date,
                "day_name": current_day,
                "week": current_week,
                "group": group,
                "pair": pair,
                "who_replaces": who_replaces,
                "who_replaced": who_replaced,
                "room": room,
                "raw_pair": pair,
            })

    # Оставляем только замены на нужную дату.
    # Если на target_date ничего нет — берём самый свежий день из таблицы.
    matched = [i for i in items if i["date"] == target_date]
    if not matched and items:
        latest = max(i["date"] for i in items)
        matched = [i for i in items if i["date"] == latest]
        target_date = latest

    day_name = matched[0]["day_name"] if matched else None
    week = matched[0]["week"] if matched else None

    return {
        "date": target_date,
        "day_name": day_name,
        "week": week,
        "items": matched,
    }


def filter_by_group(zamena_data: dict, group: str) -> list:
    """Фильтрует замены по группе (поддерживает частичное совпадение, например 26-2)"""
    group_clean = group.split()[0].strip()  # берём только номер типа 26-2
    result = []
    for item in zamena_data.get("items", []):
        # точное сравнение номеров: раньше «26-1» ошибочно совпадало с «26-10», «26-11»…
        nums = re.findall(r"(?<!\d)\d{2}-\d{1,2}(?!\d)", item["group"])
        if group_clean in nums:
            result.append(item)
    return result


def format_zamena_message(zamena_data: dict, group: str | None = None) -> str:
    """Красивое сообщение о заменах"""
    d = zamena_data.get("date")
    day = zamena_data.get("day_name") or ""
    week = zamena_data.get("week") or ""

    header = f"📅 <b>Замены на {d.strftime('%d.%m.%Y') if d else 'сегодня'}</b>"
    if day:
        header += f" ({day})"
    if week:
        header += f"\n🗓 Неделя {week}"

    items = zamena_data.get("items", [])
    if group:
        items = filter_by_group(zamena_data, group)

    if not items:
        return header + "\n\n✅ <b>На сегодня замен нет</b>"

    lines = [header, ""]
    for it in items:
        pair = it["pair"]
        who = it["who_replaces"]
        whom = it["who_replaced"]
        room = it["room"]

        line = f"🔸 <b>{it['group']}</b> · пара {pair}"
        if who:
            line += f"\n   👤 {who}"
        if whom:
            line += f" → вместо {whom}"
        if room and room != "-":
            line += f"\n   🚪 ауд. {room}"
        lines.append(line)

    return "\n".join(lines)


def get_bell_time(pair_num: int | str, is_saturday: bool = False) -> str:
    """Возвращает время пары"""
    from config import BELLS
    try:
        p = int(re.search(r"\d+", str(pair_num)).group())
    except Exception:
        return ""

    key = "сб" if is_saturday else "пн-пт"
    times = BELLS.get(key, {}).get(p)
    if times:
        return f"{times[0]}–{times[1]}"
    return ""
