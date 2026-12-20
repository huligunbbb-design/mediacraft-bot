
import asyncio
import os
import tempfile
import subprocess
import logging

from pathlib import Path
from PIL import Image
import imageio_ffmpeg

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup,
    InlineKeyboardButton, ReplyKeyboardMarkup,
    KeyboardButton, FSInputFile
)
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.utils.keyboard import InlineKeyboardBuilder

# =========================
# НАСТРОЙКИ
# =========================

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is not configured")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

# =========================
# СОСТОЯНИЯ
# =========================

class MediaState(StatesGroup):
    waiting_media = State()

class SupportState(StatesGroup):
    waiting_ticket = State()

# =========================
# КЛАВИАТУРЫ
# =========================

def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📖 Инструкция"),
             KeyboardButton(text="🎞 Создать GIF")],
            [KeyboardButton(text="🎨 Создать стикер"),
             KeyboardButton(text="💬 Поддержка")]
        ],
        resize_keyboard=True
    )

def gif_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎬 GIF из видео", callback_data="gif_video"
        )],
        [InlineKeyboardButton(
            text="⬅️ Назад", callback_data="back"
        )]
    ])

def sticker_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🎬 Стикер из видео", callback_data="sticker_video"
        )],
        [InlineKeyboardButton(
            text="🖼 Стикер из фото", callback_data="sticker_photo"
        )],
        [InlineKeyboardButton(
            text="⬅️ Назад", callback_data="back"
        )]
    ])

def settings_keyboard(mode):
    builder = InlineKeyboardBuilder()

    for size in ["256", "512"]:
        builder.button(
            text=f"{size}×{size}",
            callback_data=f"size_{size}"
        )

    for speed in ["0.5", "1.0", "1.5", "2.0"]:
        builder.button(
            text=f"Скорость {speed}x",
            callback_data=f"speed_{speed}"
        )

    builder.button(
        text="✅ Начать",
        callback_data="start_processing"
    )
    builder.adjust(2, 2, 2, 1)

    return builder.as_markup()

# =========================
# ВРЕМЕННЫЕ НАСТРОЙКИ
# =========================

user_settings = {}

def get_settings(user_id):
    return user_settings.setdefault(
        user_id,
        {"size": 512, "speed": 1.0}
    )

# =========================
# СТАРТ
# =========================

@dp.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👋 Добро пожаловать в MediaCraft Bot!\n\n"
        "🎬 Создавай GIF из видео.\n"
        "🎨 Создавай стикеры из фото и видео.\n"
        "⚙️ Настраивай скорость и разрешение.\n"
        "💬 Получай помощь через поддержку.\n\n"
        "Выбери нужный раздел в меню ниже 👇",
        reply_markup=main_keyboard()
    )

# =========================
# ИНСТРУКЦИЯ
# =========================

@dp.message(F.text == "📖 Инструкция")
async def instruction(message: Message):
    await message.answer(
        "📖 КАК ПОЛЬЗОВАТЬСЯ БОТОМ\n\n"
        "1. Выбери GIF или стикеры.\n"
        "2. Выбери нужный тип обработки.\n"
        "3. Настрой скорость и разрешение.\n"
        "4. Отправь фото или видео.\n"
        "5. Дождись готового файла.\n\n"
        "Поддерживаются фотографии и видео.\n"
        "Если возникли проблемы — обращайся в поддержку."
    )

# =========================
# GIF
# =========================

@dp.message(F.text == "🎞 Создать GIF")
async def gif_menu(message: Message):
    await message.answer(
        "🎞 Создание GIF\n\nВыбери способ:",
        reply_markup=gif_keyboard()
    )

@dp.callback_query(F.data == "gif_video")
async def gif_video(callback: CallbackQuery, state: FSMContext):
    await state.update_data(mode="gif")
    await state.set_state(MediaState.waiting_media)

    await callback.message.answer(
        "🎬 Отправь видео для создания GIF."
    )
    await callback.answer()

# =========================
# СТИКЕРЫ
# =========================

@dp.message(F.text == "🎨 Создать стикер")
async def sticker_menu(message: Message):
    await message.answer(
        "🎨 Создание стикера\n\nВыбери тип:",
        reply_markup=sticker_keyboard()
    )

@dp.callback_query(F.data == "sticker_video")
async def sticker_video(callback: CallbackQuery, state: FSMContext):
    await state.update_data(mode="sticker_video")
    await state.set_state(MediaState.waiting_media)

    await callback.message.answer(
        "🎬 Отправь видео для создания анимированного стикера."
    )
    await callback.answer()

@dp.callback_query(F.data == "sticker_photo")
async def sticker_photo(callback: CallbackQuery, state: FSMContext):
    await state.update_data(mode="sticker_photo")
    await state.set_state(MediaState.waiting_media)

    await callback.message.answer(
        "🖼 Отправь фотографию для создания стикера."
    )
    await callback.answer()

# =========================
# НАСТРОЙКИ
# =========================

@dp.callback_query(F.data.startswith("size_"))
async def choose_size(callback: CallbackQuery):
    size = int(callback.data.split("_")[1])
    get_settings(callback.from_user.id)["size"] = size

    await callback.answer(f"Разрешение: {size}×{size}")

@dp.callback_query(F.data.startswith("speed_"))
async def choose_speed(callback: CallbackQuery):
    speed = float(callback.data.split("_")[1])
    get_settings(callback.from_user.id)["speed"] = speed

    await callback.answer(f"Скорость: {speed}x")

@dp.callback_query(F.data == "start_processing")
async def start_processing(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    if not data.get("mode"):
        await callback.answer("Сначала выбери тип обработки", show_alert=True)
        return

    await state.set_state(MediaState.waiting_media)

    await callback.message.answer(
        "📤 Теперь отправь фотографию или видео."
    )
    await callback.answer()

@dp.callback_query(F.data == "back")
async def go_back(callback: CallbackQuery):
    await callback.message.answer(
        "Главное меню:",
        reply_markup=main_keyboard()
    )
    await callback.answer()

# =========================
# ПОДДЕРЖКА И ТИКЕТЫ
# =========================

@dp.message(F.text == "💬 Поддержка")
async def support(message: Message, state: FSMContext):
    await state.set_state(SupportState.waiting_ticket)

    await message.answer(
        "💬 Поддержка MediaCraft Bot\n\n"
        "Опиши свою проблему или предложение одним сообщением.\n"
        "Твоё обращение будет отправлено администратору."
    )

@dp.message(SupportState.waiting_ticket)
async def create_ticket(message: Message, state: FSMContext):
    if message.text and message.text.startswith("/"):
        return

    ticket_id = message.message_id

    if ADMIN_ID:
        try:
            await bot.send_message(
                ADMIN_ID,
                f"📩 НОВЫЙ ТИКЕТ №{ticket_id}\n\n"
                f"👤 Пользователь: {message.from_user.full_name}\n"
                f"🆔 ID: {message.from_user.id}\n"
                f"💬 Сообщение:\n{message.text or '[Медиафайл]'}"
            )
        except Exception:
            await message.answer(
                "❌ Не удалось отправить обращение. Попробуй позже."
            )
            return

    else:
        await message.answer(
            "⚠️ Поддержка пока не настроена."
        )
        await state.clear()
        return

    await message.answer(
        f"✅ Твоё обращение №{ticket_id} отправлено!\n"
        "Ожидай ответа администратора.",
        reply_markup=main_keyboard()
    )
    await state.clear()

# =========================
# ОБРАБОТКА ФАЙЛОВ
# =========================

async def download_file(file_id, suffix):
    file = await bot.get_file(file_id)

    temp = tempfile.NamedTemporaryFile(
        suffix=suffix, delete=False
    )
    temp.close()

    await bot.download_file(file.file_path, destination=temp.name)
    return temp.name

def run_ffmpeg(args):
    subprocess.run(
        [FFMPEG, "-y"] + args,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=120
    )

@dp.message(MediaState.waiting_media)
async def process_media(message: Message, state: FSMContext):
    data = await state.get_data()
    mode = data.get("mode")
    settings = get_settings(message.from_user.id)

    is_photo = bool(message.photo)
    is_video = bool(message.video or message.document)

    if mode == "sticker_photo" and not is_photo:
        await message.answer("❌ Отправь фотографию.")
        return

    if mode != "sticker_photo" and not is_video:
        await message.answer("❌ Отправь видео.")
        return

    if message.document:
        mime = message.document.mime_type or ""
        if not mime.startswith("video/"):
            await message.answer("❌ Это не видеофайл.")
            return

    await message.answer("⏳ Начинаю обработку...")

    input_path = None
    output_path = None

    try:
        if is_photo:
            input_path = await download_file(
                message.photo[-1].file_id, ".jpg"
            )
        else:
            video = message.video or message.document

            if video.file_size and video.file_size > 20 * 1024 * 1024:
                await message.answer(
                    "❌ Файл слишком большой. Максимум 20 МБ."
                )
                return

            input_path = await download_file(
                video.file_id, ".mp4"
            )

        output_path = tempfile.mktemp(
            suffix=".webp" if mode == "sticker_photo"
            else ".webm" if mode == "sticker_video"
            else ".gif"
        )

        size = settings["size"]
        speed = settings["speed"]

        if mode == "sticker_photo":
            image = Image.open(input_path).convert("RGBA")
            image.thumbnail((size, size))

            canvas = Image.new(
                "RGBA", (size, size), (0, 0, 0, 0)
            )

            x = (size - image.width) // 2
            y = (size - image.height) // 2

            canvas.alpha_composite(image, (x, y))
            canvas.save(output_path, "WEBP", quality=90)

        elif mode == "gif":
            filter_complex = (
                f"setpts=PTS/{speed},"
                f"fps=15,scale={size}:-1:flags=lanczos,"
                f"split[s0][s1];"
                f"[s0]palettegen[p];"
                f"[s1][p]paletteuse"
            )

            run_ffmpeg([
                "-i", input_path,
                "-t", "10",
                "-filter_complex", filter_complex,
                output_path
            ])

        elif mode == "sticker_video":
            run_ffmpeg([
                "-i", input_path,
                "-t", "3",
                "-an",
                "-vf",
                f"setpts=PTS/{speed},"
                f"fps=30,scale={size}:{size}:force_original_aspect_ratio=decrease,"
                f"pad={size}:{size}:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libvpx-vp9",
                "-b:v", "200K",
                "-deadline", "realtime",
                "-cpu-used", "5",
                "-pix_fmt", "yuv420p",
                output_path
            ])

        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            raise RuntimeError("Empty output")

        if os.path.getsize(output_path) > 50 * 1024 * 1024:
            await message.answer("❌ Результат слишком большой.")
            return

        await message.answer_document(
            FSInputFile(output_path),
            caption="✅ Готово! MediaCraft Bot"
        )

    except Exception as error:
        logging.exception("Processing error")
        await message.answer(
            "❌ Не удалось обработать файл.\n"
            "Попробуй другое видео или фотографию."
        )

    finally:
        for path in [input_path, output_path]:
            if path and os.path.exists(path):
                os.remove(path)

        await state.clear()

# =========================
# ЗАПУСК
# =========================

async def main():
    logging.info("MediaCraft Bot started")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
