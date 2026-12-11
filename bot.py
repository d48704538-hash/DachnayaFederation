
import os
import asyncio
import asyncpg

from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, WebAppInfo

TOKEN = os.environ["BOT_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]
WEBAPP_URL = os.environ["WEBAPP_URL"]

bot = Bot(token=TOKEN)
dp = Dispatcher()


async def get_db():
    return await asyncpg.connect(DATABASE_URL)


async def init_db():
    db = await get_db()
    try:
        await db.execute("""
            CREATE SEQUENCE IF NOT EXISTS passport_seq START 1
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS citizens (
                telegram_id BIGINT PRIMARY KEY,
                passport TEXT UNIQUE NOT NULL,
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                registered TIMESTAMPTZ DEFAULT NOW()
            )
        """)
    finally:
        await db.close()


@dp.message(Command("start"))
async def start(message: Message):
    keyboard = ReplyKeyboardMarkup(
        keyboard=[[
            KeyboardButton(
                text="🌿 Открыть Дачную Федерацию",
                web_app=WebAppInfo(url=WEBAPP_URL)
            )
        ]],
        resize_keyboard=True
    )

    await message.answer(
        "🌿 Добро пожаловать в Дачную Федерацию!\n\n"
        "Здесь можно оформить паспорт и ознакомиться "
        "с Конституцией Федерации.\n\n"
        "Для регистрации напишите:\n"
        "/register Имя Фамилия",
        reply_markup=keyboard
    )


@dp.message(Command("register"))
async def register(message: Message):
    parts = (message.text or "").split(maxsplit=2)

    if len(parts) != 3:
        await message.answer(
            "Формат регистрации:\n/register Имя Фамилия"
        )
        return

    first_name = parts[1].strip()
    last_name = parts[2].strip()
    uid = message.from_user.id

    if len(first_name) > 50 or len(last_name) > 50:
        await message.answer("Слишком длинное имя или фамилия.")
        return

    db = await get_db()

    try:
        existing = await db.fetchrow(
            "SELECT passport FROM citizens WHERE telegram_id=$1",
            uid
        )

        if existing:
            await message.answer(
                f"Вы уже зарегистрированы!\n"
                f"Паспорт: {existing['passport']}"
            )
            return

        async with db.transaction():
            number = await db.fetchval(
                "SELECT nextval('passport_seq')"
            )

            passport = f"DF-2026-{number:06d}"

            await db.execute("""
                INSERT INTO citizens
                (telegram_id, passport, first_name, last_name)
                VALUES ($1, $2, $3, $4)
            """, uid, passport, first_name, last_name)

        await message.answer(
            "🌿 Регистрация завершена!\n\n"
            f"Гражданин: {first_name} {last_name}\n"
            f"Паспорт: {passport}\n"
            "Статус: Активный"
        )

    except asyncpg.UniqueViolationError:
        await message.answer("Вы уже зарегистрированы.")
    finally:
        await db.close()


@dp.message(Command("myid"))
async def myid(message: Message):
    await message.answer(
        f"Ваш Telegram ID: {message.from_user.id}"
    )


async def main():
    await init_db()

    await bot.set_chat_menu_button(
        menu_button=__import__(
            "aiogram.types", fromlist=["MenuButtonWebApp"]
        ).MenuButtonWebApp(
            text="Дачная Федерация",
            web_app=WebAppInfo(url=WEBAPP_URL)
        )
    )

    print("Дачная Федерация: бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
