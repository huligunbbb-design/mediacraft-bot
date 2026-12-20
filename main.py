import asyncio
import os
import re
import uuid
import sqlite3
import tempfile
import subprocess
import logging

from PIL import Image
import imageio_ffmpeg

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup,
    InlineKeyboardButton, ReplyKeyboardMarkup,
    KeyboardButton, FSInputFile, InputSticker,
    StickerFormat
)
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage


# ---------------- CONFIG ----------------

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is not configured")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
DB_FILE = "mediacraft.db"
BOT_USERNAME = None


# ---------------- DATABASE ----------------

def init_db():
    with sqlite3.connect(DB_FILE) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS sticker_packs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                name TEXT NOT NULL UNIQUE,
                format TEXT NOT NULL
            )
        """)


def save_pack(user_id, title, name, fmt):
    with sqlite3.connect(DB_FILE) as db:
        db.execute(
            "INSERT INTO sticker_packs "
            "(user_id, title, name, format) VALUES (?, ?, ?, ?)",
            (user_id, title, name, fmt)
        )


def get_packs(user_id, fmt):
    with sqlite3.connect(DB_FILE) as db:
        return db.execute(
            "SELECT id, title, name FROM sticker_packs "
            "WHERE user_id = ? AND format = ? ORDER BY id DESC",
            (user_id, fmt)
        ).fetchall()


def get_pack(pack_id, user_id, fmt):
    with sqlite3.connect(DB_FILE) as db:
        return db.execute(
            "SELECT id, title, name FROM sticker_packs "
            "WHERE id = ? AND user_id = ? AND format = ?",
            (pack_id, user_id, fmt)
        ).fetchone()


# ---------------- STATES ----------------

class MediaState(StatesGroup):
    waiting_media = State()


class SupportState(StatesGroup):
    waiting_ticket = State()


class AdminReplyState(StatesGroup):
    waiting_reply = State()


class PackState(StatesGroup):
    choose_pack = State()
    waiting_title = State()


# ---------------- KEYBOARDS ----------------

def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📖 Инструкция"),
                KeyboardButton(text="🎞 Создать GIF")
            ],
            [
                KeyboardButton(text="🎨 Создать стикер"),
                KeyboardButton(text="💬 Поддержка")
            ]
        ],
        resize_keyboard=True
    )


def gif_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🎬 GIF из видео",
                callback_data="gif_video"
            )
        ],
        [
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data="back"
            )
        ]
    ])


def sticker_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🎬 Стикер из видео",
                callback_data="sticker_video"
            )
        ],
        [
            InlineKeyboardButton(
                text="🖼 Стикер из фото",
                callback_data="sticker_photo"
            )
        ],
        [
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data="back"
            )
        ]
    ])


def pack_keyboard(user_id, fmt):
    packs = get_packs(user_id, fmt)

    buttons = [
        [
            InlineKeyboardButton(
                text="➕ Создать новый стикерпак",
                callback_data="pack:new"
            )
        ]
    ]

    for pack_id, title, name in packs:
        buttons.append([
            InlineKeyboardButton(
                text=f"📦 {title[:35]}",
                callback_data=f"pack:{pack_id}"
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            text="❌ Отмена",
            callback_data="pack:cancel"
        )
    ])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


def default_title_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🤖 MediaCraft Bot",
                callback_data="pack:default"
            )
        ],
        [
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data="pack:cancel"
            )
        ]
    ])


# ---------------- START ----------------

@dp.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👋 Добро пожаловать в MediaCraft Bot!\n\n"
        "🎞 Создание GIF из видео.\n"
        "🎨 Создание стикеров и стикерпаков.\n"
        "📦 Хранение своих наборов.\n"
        "💬 Поддержка пользователей.\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_keyboard()
    )


@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    data = await state.get_data()
    path = data.get("input_path")

    if path and os.path.exists(path):
        os.remove(path)

    await state.clear()
    await message.answer(
        "❌ Действие отменено.",
        reply_markup=main_keyboard()
    )


@dp.message(F.text == "📖 Инструкция")
async def instruction(message: Message):
    await message.answer(
        "📖 ИНСТРУКЦИЯ\n\n"
        "1. Выбери нужный раздел.\n"
        "2. Выбери фото или видео.\n"
        "3. Для стикера выбери новый или существующий набор.\n"
        "4. Получи готовый результат и ссылку.\n\n"
        "Если нужна помощь — нажми «Поддержка»."
    )


# ---------------- GIF ----------------

@dp.message(F.text == "🎞 Создать GIF")
async def gif_menu(message: Message):
    await message.answer(
        "🎞 Создание GIF\n\nВыбери способ:",
        reply_markup=gif_keyboard()
    )


@dp.callback_query(F.data == "gif_video")
async def gif_video(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.update_data(mode="gif")
    await state.set_state(MediaState.waiting_media)

    await callback.message.answer(
        "🎬 Отправь видео для создания GIF.\n"
        "Будут использованы первые 5 секунд."
    )
    await callback.answer()


# ---------------- STICKERS ----------------

@dp.message(F.text == "🎨 Создать стикер")
async def sticker_menu(message: Message):
    await message.answer(
        "🎨 Создание стикера\n\nВыбери тип:",
        reply_markup=sticker_keyboard()
    )


@dp.callback_query(F.data == "sticker_photo")
async def sticker_photo(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.update_data(mode="sticker_photo")
    await state.set_state(MediaState.waiting_media)

    await callback.message.answer("🖼 Отправь фотографию.")
    await callback.answer()


@dp.callback_query(F.data == "sticker_video")
async def sticker_video(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.update_data(mode="sticker_video")
    await state.set_state(MediaState.waiting_media)

    await callback.message.answer(
        "🎬 Отправь короткое видео для видеостикера.\n"
        "Максимальная длительность — 3 секунды."
    )
    await callback.answer()


@dp.callback_query(F.data == "back")
async def go_back(callback: CallbackQuery, state: FSMContext):
    await state.clear()

    await callback.message.answer(
        "Главное меню:",
        reply_markup=main_keyboard()
    )
    await callback.answer()


# ---------------- SUPPORT ----------------

@dp.message(F.text == "💬 Поддержка")
async def support(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(SupportState.waiting_ticket)

    await message.answer(
        "💬 Поддержка MediaCraft Bot\n\n"
        "Опиши свою проблему одним сообщением."
    )


@dp.message(SupportState.waiting_ticket)
async def create_ticket(message: Message, state: FSMContext):
    if not ADMIN_ID:
        await message.answer("⚠️ Поддержка пока не настроена.")
        await state.clear()
        return

    user = message.from_user

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="✉️ Ответить",
                callback_data=f"reply:{user.id}"
            )
        ]]
    )

    try:
        await bot.send_message(
            ADMIN_ID,
            "📩 НОВОЕ ОБРАЩЕНИЕ\n\n"
            f"👤 Пользователь: {user.full_name}\n"
            f"🆔 ID: {user.id}\n\n"
            f"💬 Сообщение:\n"
            f"{message.text or message.caption or '[Медиафайл]'}",
            reply_markup=keyboard
        )

        await message.answer(
            "✅ Обращение отправлено администратору!",
            reply_markup=main_keyboard()
        )

    except Exception:
        logging.exception("Ticket error")
        await message.answer("❌ Не удалось отправить обращение.")

    await state.clear()


@dp.callback_query(F.data.startswith("reply:"))
async def admin_reply_button(
    callback: CallbackQuery,
    state: FSMContext
):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer(
            "⛔ Только для администратора.",
            show_alert=True
        )
        return

    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка обращения.")
        return

    await state.clear()
    await state.update_data(target_user_id=user_id)
    await state.set_state(AdminReplyState.waiting_reply)

    await callback.message.answer(
        f"✉️ Напиши ответ пользователю ID {user_id}.\n"
        "Для отмены отправь /cancel."
    )

    await callback.answer()


@dp.message(AdminReplyState.waiting_reply)
async def send_admin_reply(
    message: Message,
    state: FSMContext
):
    if message.from_user.id != ADMIN_ID:
        return

    if not message.text:
        await message.answer("Отправь ответ текстом.")
        return

    data = await state.get_data()
    user_id = data.get("target_user_id")

    if not user_id:
        await message.answer("❌ Пользователь не найден.")
        await state.clear()
        return

    try:
        await bot.send_message(
            user_id,
            "📩 Ответ поддержки MediaCraft Bot:\n\n"
            + message.text
        )
        await message.answer("✅ Ответ отправлен!")

    except Exception:
        logging.exception("Admin reply error")
        await message.answer(
            "❌ Не удалось отправить ответ пользователю."
        )

    await state.clear()


# ---------------- FILE DOWNLOAD ----------------

async def download_file(file_id, suffix):
    file = await bot.get_file(file_id)

    temp = tempfile.NamedTemporaryFile(
        suffix=suffix,
        delete=False
    )
    temp.close()

    await bot.download_file(
        file.file_path,
        destination=temp.name
    )

    return temp.name


def run_ffmpeg(args):
    subprocess.run(
        [FFMPEG, "-y", "-threads", "1"] + args,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=90
    )


# ---------------- MEDIA RECEIVING ----------------

@dp.message(MediaState.waiting_media)
async def process_media(message: Message, state: FSMContext):
    data = await state.get_data()
    mode = data.get("mode")

    is_photo = bool(message.photo)
    is_video = bool(message.video or message.document)

    if mode == "sticker_photo" and not is_photo:
        await message.answer("❌ Отправь фотографию.")
        return

    if mode != "sticker_photo" and not is_video:
        await message.answer("❌ Отправь видео.")
        return

    if message.document:
        if not (message.document.mime_type or "").startswith("video/"):
            await message.answer("❌ Отправь видеофайл.")
            return

    media = (
        message.photo[-1]
        if is_photo
        else message.video or message.document
    )

    max_size = 15 * 1024 * 1024

    if media.file_size and media.file_size > max_size:
        await message.answer("❌ Максимальный размер — 15 МБ.")
        return

    input_path = None

    try:
        if is_photo:
            input_path = await download_file(
                media.file_id, ".jpg"
            )
        else:
            input_path = await download_file(
                media.file_id, ".mp4"
            )

        if mode == "gif":
            await message.answer("⏳ Создаю GIF...")

            output_path = tempfile.mktemp(suffix=".gif")

            try:
                run_ffmpeg([
                    "-i", input_path,
                    "-t", "5",
                    "-vf", "fps=8,scale=320:-1:flags=fast_bilinear",
                    "-threads", "1",
                    "-loop", "0",
                    output_path
                ])

                if not os.path.exists(output_path):
                    raise RuntimeError("GIF not created")

                await message.answer_document(
                    FSInputFile(output_path),
                    caption="✅ Готово! MediaCraft Bot"
                )
            finally:
                if os.path.exists(output_path):
                    os.remove(output_path)

            os.remove(input_path)
            await state.clear()
            return

        fmt = "static" if mode == "sticker_photo" else "video"

        await state.update_data(
            input_path=input_path,
            sticker_format=fmt
        )
        await state.set_state(PackState.choose_pack)

        await message.answer(
            "📦 Что делаем со стикером?",
            reply_markup=pack_keyboard(
                message.from_user.id,
                fmt
            )
        )

    except Exception:
        logging.exception("Media receiving error")

        if input_path and os.path.exists(input_path):
            os.remove(input_path)

        await state.clear()
        await message.answer("❌ Не удалось получить файл.")


# ---------------- PACK CHOICE ----------------

@dp.callback_query(
    PackState.choose_pack,
    F.data == "pack:new"
)
async def new_pack(callback: CallbackQuery, state: FSMContext):
    await state.set_state(PackState.waiting_title)

    await callback.message.answer(
        "✏️ Напиши название нового стикерпака.\n\n"
        "Или нажми кнопку ниже, чтобы использовать "
        "название MediaCraft Bot.",
        reply_markup=default_title_keyboard()
    )

    await callback.answer()


@dp.callback_query(
    PackState.choose_pack,
    F.data == "pack:cancel"
)
async def cancel_pack(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    path = data.get("input_path")

    if path and os.path.exists(path):
        os.remove(path)

    await state.clear()
    await callback.message.answer("❌ Создание отменено.")
    await callback.answer()


@dp.callback_query(
    PackState.waiting_title,
    F.data == "pack:cancel"
)
async def cancel_title(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    path = data.get("input_path")

    if path and os.path.exists(path):
        os.remove(path)

    await state.clear()
    await callback.message.answer("❌ Создание отменено.")
    await callback.answer()


@dp.message(PackState.waiting_title)
async def receive_pack_title(
    message: Message,
    state: FSMContext
):
    if not message.text:
        await message.answer("❌ Напиши название текстом.")
        return

    title = message.text.strip()

    if not title or len(title) > 64:
        await message.answer(
            "Название должно содержать от 1 до 64 символов."
        )
        return

    await create_pack_and_sticker(
        message,
        state,
        title
    )


@dp.callback_query(
    PackState.waiting_title,
    F.data == "pack:default"
)
async def default_pack_title(
    callback: CallbackQuery,
    state: FSMContext
):
    await create_pack_and_sticker(
        callback.message,
        state,
        "MediaCraft Bot",
        user_id=callback.from_user.id
    )
    await callback.answer()


@dp.callback_query(
    PackState.choose_pack,
    F.data.startswith("pack:")
)
async def add_to_existing_pack(
    callback: CallbackQuery,
    state: FSMContext
):
    if callback.data in ("pack:new", "pack:cancel"):
        return

    try:
        pack_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Ошибка набора.")
        return

    data = await state.get_data()
    fmt = data.get("sticker_format")
    path = data.get("input_path")

    pack = get_pack(
        pack_id,
        callback.from_user.id,
        fmt
    )

    if not pack:
        await callback.answer(
            "Набор не найден.",
            show_alert=True
        )
        return

    await callback.answer("Добавляю стикер...")

    await add_sticker_to_pack(
        callback.message,
        state,
        pack,
        path,
        fmt
    )


# ---------------- STICKER CREATION ----------------

async def create_pack_and_sticker(
    message,
    state,
    title,
    user_id=None
):
    if user_id is None:
        user_id = message.from_user.id

    data = await state.get_data()
    path = data.get("input_path")
    fmt = data.get("sticker_format")

    if not path or not os.path.exists(path):
        await message.answer("❌ Исходный файл не найден.")
        await state.clear()
        return

    output_path = None

    try:
        await message.answer("⏳ Создаю стикер и стикерпак...")

        if fmt == "static":
            output_path = tempfile.mktemp(suffix=".webp")

            image = Image.open(path).convert("RGBA")
            image.thumbnail((512, 512))

            canvas = Image.new(
                "RGBA",
                (512, 512),
                (0, 0, 0, 0)
            )

            x = (512 - image.width) // 2
            y = (512 - image.height) // 2

            canvas.alpha_composite(image, (x, y))
            canvas.save(
                output_path,
                "WEBP",
                lossless=True
            )

            sticker_format = StickerFormat.STATIC

        else:
            output_path = tempfile.mktemp(suffix=".webm")

            run_ffmpeg([
                "-i", path,
                "-t", "3",
                "-an",
                "-vf",
                "fps=30,scale=512:512:force_original_aspect_ratio=decrease,"
                "pad=512:512:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libvpx-vp9",
                "-b:v", "120K",
                "-deadline", "realtime",
                "-cpu-used", "5",
                "-threads", "1",
                "-pix_fmt", "yuv420p",
                "-fs", "256000",
                "-f", "webm",
                output_path
            ])

            if os.path.getsize(output_path) > 256000:
                raise RuntimeError(
                    "Video sticker exceeds Telegram size limit"
                )

            sticker_format = StickerFormat.VIDEO

        if not os.path.exists(output_path):
            raise RuntimeError("Sticker not created")

        sticker = InputSticker(
            sticker=FSInputFile(output_path),
            format=sticker_format,
            emoji_list=["🙂"]
        )

        bot_info = await bot.get_me()
        username = bot_info.username

        if not username:
            raise RuntimeError("Bot username not found")

        safe_username = re.sub(
            r"[^a-zA-Z0-9_]",
            "",
            username
        )

        suffix = uuid.uuid4().hex[:8]

        pack_name = (
            f"mc_{user_id}_{suffix}_by_{safe_username}"
        )

        await bot.create_new_sticker_set(
            user_id=user_id,
            name=pack_name,
            title=title,
            stickers=[sticker]
        )

        save_pack(
            user_id,
            title,
            pack_name,
            fmt
        )

        await message.answer(
            "🎉 Стикерпак создан!\n\n"
            f"📦 Название: {title}\n"
            f"🔗 https://t.me/addstickers/{pack_name}"
        )

    except Exception:
        logging.exception("Sticker pack creation error")

        await message.answer(
            "❌ Не удалось создать стикерпак.\n\n"
            "Проверь формат файла или попробуй другое фото/видео."
        )

    finally:
        for file_path in (path, output_path):
            if file_path and os.path.exists(file_path):
                os.remove(file_path)

        await state.clear()


async def add_sticker_to_pack(
    message,
    state,
    pack,
    path,
    fmt
):
    output_path = None

    try:
        await message.answer("⏳ Добавляю стикер в набор...")

        if fmt == "static":
            output_path = tempfile.mktemp(suffix=".webp")

            image = Image.open(path).convert("RGBA")
            image.thumbnail((512, 512))

            canvas = Image.new(
                "RGBA",
                (512, 512),
                (0, 0, 0, 0)
            )

            x = (512 - image.width) // 2
            y = (512 - image.height) // 2

            canvas.alpha_composite(image, (x, y))
            canvas.save(
                output_path,
                "WEBP",
                lossless=True
            )

            sticker_format = StickerFormat.STATIC

        else:
            output_path = tempfile.mktemp(suffix=".webm")

            run_ffmpeg([
                "-i", path,
                "-t", "3",
                "-an",
                "-vf",
                "fps=30,scale=512:512:force_original_aspect_ratio=decrease,"
                "pad=512:512:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libvpx-vp9",
                "-b:v", "120K",
                "-deadline", "realtime",
                "-cpu-used", "5",
                "-threads", "1",
                "-pix_fmt", "yuv420p",
                "-fs", "256000",
                "-f", "webm",
                output_path
            ])

            if os.path.getsize(output_path) > 256000:
                raise RuntimeError("Video sticker too large")

            sticker_format = StickerFormat.VIDEO

        sticker = InputSticker(
            sticker=FSInputFile(output_path),
            format=sticker_format,
            emoji_list=["🙂"]
        )

        await bot.add_sticker_to_set(
            user_id=message.chat.id,
            name=pack[2],
            sticker=sticker
        )

        await message.answer(
            "✅ Стикер добавлен в набор!\n\n"
            f"📦 {pack[1]}\n"
            f"🔗 https://t.me/addstickers/{pack[2]}"
        )

    except Exception:
        logging.exception("Add sticker error")

        await message.answer(
            "❌ Не удалось добавить стикер.\n"
            "Возможно, набор заполнен или формат не подходит."
        )

    finally:
        for file_path in (path, output_path):
            if file_path and os.path.exists(file_path):
                os.remove(file_path)

        await state.clear()


# ---------------- RUN ----------------

async def main():
    init_db()

    global BOT_USERNAME
    info = await bot.get_me()
    BOT_USERNAME = info.username

    logging.info(
        "MediaCraft Bot started: @%s",
        BOT_USERNAME
    )

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
