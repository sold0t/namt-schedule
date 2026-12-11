# -*- coding: utf-8 -*-
"""
Загрузка и форматирование расписания занятий (schedule.json).

schedule.json строится из таблиц расписания техникума:
{
  "1": {                                  # курс
    "26-2 ОРП": {                         # группа
      "понедельник": [
        {"pair": 1, "week": "над"|"под"|null,
         "subject": "Математика Чернобай Л.С.", "room": "228"},
        ...
      ], ...
    }, ...
  }, ...
}
"""
import json
from pathlib import Path

from config import BELLS, DAYS_LOWER

SCHEDULE_FILE = Path(__file__).parent / "schedule.json"

_schedule: dict | None = None


def load_schedule() -> dict:
    global _schedule
    if _schedule is None:
        _schedule = json.loads(SCHEDULE_FILE.read_text(encoding="utf-8"))
    return _schedule


def find_group(course: int, group: str):
    """Возвращает (курс, точное имя группы) или None"""
    sched = load_schedule()
    course_key = str(course)
    if course_key not in sched:
        return None
    # Точное совпадение
    if group in sched[course_key]:
        return course_key, group
    # Совпадение по номеру (например "26-2" в "26-2 ОРП")
    num = group.split()[0]
    for name in sched[course_key]:
        if name.split()[0] == num:
            return course_key, name
    return None


def get_day_schedule(course: int, group: str, day_lower: str) -> list | None:
    """Список занятий группы на день (day_lower — 'понедельник' и т.п.)"""
    found = find_group(course, group)
    if not found:
        return None
    course_key, exact = found
    return load_schedule()[course_key][exact].get(day_lower, [])


def get_week_schedule(course: int, group: str) -> dict | None:
    """Расписание на всю неделю: {день: [занятия]}"""
    found = find_group(course, group)
    if not found:
        return None
    course_key, exact = found
    return load_schedule()[course_key][exact]


def bell_time(pair: int, is_saturday: bool) -> str:
    times = BELLS["сб" if is_saturday else "пн-пт"].get(pair)
    return f"{times[0]}–{times[1]}" if times else ""


def format_entry(entry: dict, is_saturday: bool, prefix_week: bool) -> str:
    """Одно занятие: 'Математика Чернобай Л.С. — ауд. 228'"""
    line = ""
    if prefix_week:
        label = "над черт." if entry.get("week") == "над" else "под черт."
        line += f"<i>{label}:</i> "
    line += entry["subject"]
    room = (entry.get("room") or "").strip()
    if room and room != "-":
        line += f" — ауд. {room}"
    return line


def format_day(course: int, group: str, day_lower: str, day_title: str,
               is_saturday: bool, header: str | None = None) -> str:
    """Красивый текст расписания на один день"""
    lessons = get_day_schedule(course, group, day_lower) or []
    title = header or f"📚 <b>{group}</b> · {day_title}"

    if not lessons:
        return f"{title}\n\n😴 Занятий нет"

    # Если на одну пару есть и «над», и «под» — помечаем недели явно
    by_pair: dict[int, list] = {}
    for e in lessons:
        by_pair.setdefault(e["pair"], []).append(e)

    lines = [title, ""]
    for pair in sorted(by_pair):
        entries = by_pair[pair]
        time_str = bell_time(pair, is_saturday)
        head = f"<b>{pair} пара"
        head += f" ({time_str})" if time_str else ""
        head += "</b>"
        lines.append(head)
        show_week = len(entries) > 1
        for e in entries:
            lines.append(format_entry(e, is_saturday, prefix_week=show_week))
        lines.append("")
    return "\n".join(lines).rstrip()


def format_week(course: int, group: str) -> list[str]:
    """Возвращает список сообщений (на всю неделю), разбитых, если длинно"""
    week = get_week_schedule(course, group)
    if week is None:
        return [f"Расписание для группы <b>{group}</b> не найдено 🤷"]

    chunks = []
    current = f"🗓 <b>{group}</b> · расписание на неделю\n"
    for i, day in enumerate(DAYS_LOWER):
        is_sat = day == "суббота"
        day_title = day.capitalize()
        block = format_day(course, group, day, day_title, is_sat,
                           header=f"<b>{day_title}</b>")
        block = block + "\n"
        # Telegram лимит 4096 символов — режем по дням
        if len(current) + len(block) > 3900:
            chunks.append(current.rstrip())
            current = ""
        current += block + "\n"
    chunks.append(current.rstrip())
    return chunks
