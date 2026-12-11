"""
Telegram-бот расписания и замен НАМТ (Нижегородский автомеханический техникум)
"""
import asyncio
import json
import logging
from datetime import date, datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import BOT_TOKEN, SCHEDULE_SHEETS, GROUPS, DAYS, DAYS_LOWER, ZAMENA_SHEET, BELLS
from parser import get_zamena, format_zamena_message, filter_by_group, get_bell_time
from schedule import format_day, format_week

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# Хранилище подписок (user_id -> group)
# В реальном проекте лучше SQLite, здесь простой JSON для быстрого старта
DATA_FILE = Path(__file__).parent / "users.json"


def load_users() -> dict:
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {}


def save_users(data: dict):
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


users = load_users()
# Последний известный хэш замен (чтобы не слать повторно)
last_zamena_hash: str | None = None


class Form(StatesGroup):
    choosing_course = State()
    choosing_group = State()
    choosing_day = State()


# ==================== КЛАВИАТУРЫ ====================

def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📅 Расписание"), KeyboardButton(text="🔄 Замены")],
            [KeyboardButton(text="⏰ Звонки"), KeyboardButton(text="⚙️ Моя группа")],
            [KeyboardButton(text="🔔 Подписка на замены")],
        ],
        resize_keyboard=True
    )


def courses_kb() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=f"{c} курс", callback_data=f"course:{c}")]
        for c in sorted(GROUPS.keys())
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def groups_kb(course: int) -> InlineKeyboardMarkup:
    groups = GROUPS.get(course, [])
    buttons = []
    row = []
    for g in groups:
        row.append(InlineKeyboardButton(text=g, callback_data=f"group:{course}:{g}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="« Назад", callback_data="back_to_courses")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def days_kb(course: int, group: str) -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for d in DAYS:
        row.append(InlineKeyboardButton(text=d[:2], callback_data=f"day:{course}:{group}:{d}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([
        InlineKeyboardButton(text="Сегодня", callback_data=f"day:{course}:{group}:today"),
        InlineKeyboardButton(text="Завтра", callback_data=f"day:{course}:{group}:tomorrow"),
    ])
    buttons.append([InlineKeyboardButton(text="« К группам", callback_data=f"course:{course}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ==================== ХЕНДЛЕРЫ ====================

@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    text = (
        "👋 Привет! Я бот расписания <b>НАМТ</b>\n"
        "(Нижегородский автомеханический техникум)\n\n"
        "Что умею:\n"
        "• Показывать расписание твоей группы прямо в чате — на день или на неделю\n"
        "• Показывать замены на сегодня\n"
        "• Уведомлять о новых заменах\n"
        "• Показывать расписание звонков\n\n"
        "Выбери действие в меню или нажми «Моя группа», чтобы сохранить свою группу."
    )
    await message.answer(text, reply_markup=main_menu_kb(), parse_mode="HTML")


@dp.message(F.text == "⚙️ Моя группа")
async def my_group(message: Message, state: FSMContext):
    uid = str(message.from_user.id)
    if uid in users and users[uid].get("group"):
        g = users[uid]["group"]
        c = users[uid].get("course", "?")
        await message.answer(
            f"Твоя группа: <b>{g}</b> ({c} курс)\n\n"
            "Чтобы сменить — выбери заново:",
            parse_mode="HTML",
            reply_markup=courses_kb()
        )
    else:
        await message.answer("Сначала выбери курс и группу:", reply_markup=courses_kb())
    await state.set_state(Form.choosing_course)


@dp.message(F.text == "📅 Расписание")
async def schedule_start(message: Message, state: FSMContext):
    await state.set_state(Form.choosing_course)
    await message.answer("Выбери курс:", reply_markup=courses_kb())


@dp.callback_query(F.data == "back_to_courses")
async def back_to_courses(callback: CallbackQuery, state: FSMContext):
    await state.set_state(Form.choosing_course)
    await callback.message.edit_text("Выбери курс:", reply_markup=courses_kb())
    await callback.answer()


@dp.callback_query(F.data.startswith("course:"))
async def choose_course(callback: CallbackQuery, state: FSMContext):
    course = int(callback.data.split(":")[1])
    await state.update_data(course=course)
    await state.set_state(Form.choosing_group)
    await callback.message.edit_text(
        f"Курс {course}. Выбери группу:",
        reply_markup=groups_kb(course)
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("group:"))
async def choose_group(callback: CallbackQuery, state: FSMContext):
    _, course_s, group = callback.data.split(":", 2)
    course = int(course_s)
    await state.update_data(course=course, group=group)

    # Сохраняем выбор пользователя
    uid = str(callback.from_user.id)
    users[uid] = users.get(uid, {})
    users[uid]["course"] = course
    users[uid]["group"] = group
    save_users(users)

    await state.set_state(Form.choosing_day)
    await callback.message.edit_text(
        f"Группа <b>{group}</b>\nВыбери день:",
        reply_markup=days_kb(course, group),
        parse_mode="HTML"
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("day:"))
async def show_day(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split(":")
    course = int(parts[1])
    group = parts[2]
    day_key = parts[3]

    from datetime import timedelta
    from zoneinfo import ZoneInfo
    # Московское время (сервер может быть в UTC — тогда после 21:00 «сегодня» было бы вчерашним)
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    if day_key == "today":
        target = today
        day_name = DAYS[today.weekday()] if today.weekday() < 6 else "Воскресенье"
    elif day_key == "tomorrow":
        target = today + timedelta(days=1)
        day_name = DAYS[target.weekday()] if target.weekday() < 6 else "Воскресенье"
    else:
        day_name = day_key
        # Дата выбранного дня в текущей неделе (в воскресенье — в следующей)
        monday = today - timedelta(days=today.weekday())
        if today.weekday() == 6:
            monday += timedelta(days=7)
        target = monday + timedelta(days=DAYS.index(day_key))

    day_lower = day_name.lower()
    is_saturday = day_name == "Суббота"

    # Основное расписание из schedule.json
    if day_lower in DAYS_LOWER:
        text = format_day(course, group, day_lower, day_name, is_saturday)
    else:
        text = f"📚 <b>{group}</b> · {day_name}\n\n😴 Воскресенье — выходной"

    # Получаем замены
    try:
        zamena = await get_zamena(target)
        # get_zamena при отсутствии замен на дату отдаёт самый свежий день — его не показываем как «этот день»
        group_zamena = filter_by_group(zamena, group) if zamena["date"] == target else []
    except Exception:
        logger.exception("Ошибка получения замен")
        group_zamena = []

    if group_zamena:
        text += "\n\n⚠️ <b>Замены на этот день:</b>\n"
        for it in group_zamena:
            pair = it["pair"]
            time_str = get_bell_time(pair, is_saturday=is_saturday)
            time_part = f" ({time_str})" if time_str else ""
            text += f"\n🔸 Пара {pair}{time_part}\n"
            text += f"   👤 {it['who_replaces']}"
            if it["who_replaced"]:
                text += f" (вместо {it['who_replaced']})"
            if it["room"] and it["room"] != "-":
                text += f"\n   🚪 ауд. {it['room']}"
            text += "\n"

    sheet_url = SCHEDULE_SHEETS.get(course, ZAMENA_SHEET)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗓 Вся неделя", callback_data=f"week:{course}:{group}")],
        [InlineKeyboardButton(text="📊 Открыть таблицу расписания", url=sheet_url)],
        [InlineKeyboardButton(text="🔄 Все замены на сегодня", callback_data="all_zamena")],
        [InlineKeyboardButton(text="« Выбрать другой день", callback_data=f"group:{course}:{group}")],
    ])

    await callback.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await callback.answer()


@dp.callback_query(F.data.startswith("week:"))
async def show_week(callback: CallbackQuery, state: FSMContext):
    _, course_s, group = callback.data.split(":", 2)
    course = int(course_s)

    await callback.message.edit_text(
        f"🗓 Группа <b>{group}</b> · расписание на неделю:",
        parse_mode="HTML"
    )
    for chunk in format_week(course, group):
        await callback.message.answer(chunk, parse_mode="HTML")

    sheet_url = SCHEDULE_SHEETS.get(course, ZAMENA_SHEET)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="« Выбрать день", callback_data=f"group:{course}:{group}")],
        [InlineKeyboardButton(text="📊 Открыть таблицу", url=sheet_url)],
    ])
    await callback.message.answer("Что дальше?", reply_markup=kb)
    await callback.answer()


@dp.message(F.text == "🔄 Замены")
async def show_zamena_today(message: Message):
    try:
        data = await get_zamena()
        uid = str(message.from_user.id)
        group = users.get(uid, {}).get("group")
        text = format_zamena_message(data, group)
    except Exception as e:
        logger.exception("Ошибка")
        text = "❌ Не удалось загрузить замены. Попробуй позже."

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Открыть таблицу замен", url=ZAMENA_SHEET)],
    ])
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@dp.callback_query(F.data == "all_zamena")
async def all_zamena_cb(callback: CallbackQuery):
    try:
        data = await get_zamena()
        text = format_zamena_message(data)
    except Exception:
        text = "❌ Не удалось загрузить замены."
    await callback.message.answer(text, parse_mode="HTML")
    await callback.answer()


@dp.message(F.text == "⏰ Звонки")
async def bells(message: Message):
    text = "⏰ <b>Расписание звонков НАМТ</b>\n\n"
    text += "<b>Понедельник – Пятница</b>\n"
    for p, (start, end) in BELLS["пн-пт"].items():
        text += f"{p} пара: {start} – {end}\n"
    text += "\nБольшой перерыв: 11:40 – 12:10\n\n"
    text += "<b>Суббота</b>\n"
    for p, (start, end) in BELLS["сб"].items():
        text += f"{p} пара: {start} – {end}\n"
    await message.answer(text, parse_mode="HTML")


@dp.message(F.text == "🔔 Подписка на замены")
async def subscription(message: Message):
    uid = str(message.from_user.id)
    users[uid] = users.get(uid, {})
    current = users[uid].get("subscribed", False)

    if not users[uid].get("group"):
        await message.answer(
            "Сначала выбери свою группу (кнопка «Моя группа»), "
            "чтобы я знал, какие замены тебе слать."
        )
        return

    users[uid]["subscribed"] = not current
    save_users(users)

    if users[uid]["subscribed"]:
        await message.answer(
            f"✅ Подписка включена!\n"
            f"Буду присылать замены для группы <b>{users[uid]['group']}</b>, "
            f"как только они появятся.",
            parse_mode="HTML"
        )
    else:
        await message.answer("🔕 Подписка отключена.")


# ==================== УВЕДОМЛЕНИЯ О ЗАМЕНАХ ====================

async def check_zamena_job():
    """Фоновая задача: проверяет замены и уведомляет подписчиков"""
    global last_zamena_hash
    try:
        data = await get_zamena()
        items = data.get("items", [])
        # Простой хэш по содержимому
        content = json.dumps(items, ensure_ascii=False, sort_keys=True)
        current_hash = str(hash(content))

        if last_zamena_hash is None:
            last_zamena_hash = current_hash
            return

        if current_hash == last_zamena_hash:
            return  # ничего не изменилось

        last_zamena_hash = current_hash
        logger.info("Обнаружены новые замены, рассылаю...")

        for uid, info in users.items():
            if not info.get("subscribed"):
                continue
            group = info.get("group")
            if not group:
                continue
            group_items = filter_by_group(data, group)
            if not group_items:
                continue

            text = format_zamena_message(data, group)
            try:
                await bot.send_message(int(uid), "🔔 <b>Новые замены!</b>\n\n" + text, parse_mode="HTML")
            except Exception as e:
                logger.warning(f"Не удалось отправить {uid}: {e}")

    except Exception as e:
        logger.exception("Ошибка в check_zamena_job")


async def main():
    if not BOT_TOKEN:
        print("❌ Укажи BOT_TOKEN в файле .env")
        return

    scheduler = AsyncIOScheduler()
    # Проверяем замены каждые 10 минут
    scheduler.add_job(check_zamena_job, "interval", minutes=10)
    scheduler.start()

    # Первый запуск — просто запоминаем текущее состояние
    await check_zamena_job()

    logger.info("Бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
