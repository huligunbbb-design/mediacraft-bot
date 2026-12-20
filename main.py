
import asyncio
import os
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
    KeyboardButton, FSInputFile
)
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is not configured")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


class MediaState(StatesGroup):
    waiting_media = State()


class SupportState(StatesGroup):
    waiting_ticket = State()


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
        [InlineKeyboardButton(text="🎬 GIF из видео", callback_data="gif_video")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back")]
    ])


def sticker_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎬 Стикер из видео", callback_data="sticker_video")],
        [InlineKeyboardButton(text="🖼 Стикер из фото", callback_data="sticker_photo")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back")]
    ])


@dp.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 Добро пожаловать в MediaCraft Bot!\n\n"
        "🎬 Создавай GIF из видео.\n"
        "🎨 Создавай стикеры из фото и видео.\n\n"
        "Выбери нужный раздел:",
        reply_markup=main_keyboard()
    )


@dp.message(F.text == "📖 Инструкция")
async def instruction(message: Message):
    await message.answer(
        "📖 Инструкция\n\n"
        "1. Выбери нужный раздел.\n"
        "2. Выбери тип обработки.\n"
        "3. Отправь фото или видео.\n"
        "4. Дождись готового файла."
    )


@dp.message(F.text == "🎞 Создать GIF")
async def gif_menu(message: Message):
    await message.answer("Выбери способ:", reply_markup=gif_keyboard())


@dp.message(F.text == "🎨 Создать стикер")
async def sticker_menu(message: Message):
    await message.answer("Выбери тип:", reply_markup=sticker_keyboard())


@dp.callback_query(F.data == "gif_video")
async def gif_video(callback: CallbackQuery, state: FSMContext):
    await state.update_data(mode="gif")
    await state.set_state(MediaState.waiting_media)
    await callback.message.answer("🎬 Отправь видео для создания GIF.")
    await callback.answer()


@dp.callback_query(F.data == "sticker_video")
async def sticker_video(callback: CallbackQuery, state: FSMContext):
    await state.update_data(mode="sticker_video")
    await state.set_state(MediaState.waiting_media)
    await callback.message.answer("🎬 Отправь видео для создания стикера.")
    await callback.answer()


@dp.callback_query(F.data == "sticker_photo")
async def sticker_photo(callback: CallbackQuery, state: FSMContext):
    await state.update_data(mode="sticker_photo")
    await state.set_state(MediaState.waiting_media)
    await callback.message.answer("🖼 Отправь фотографию.")
    await callback.answer()


@dp.callback_query(F.data == "back")
async def go_back(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.answer("Главное меню:", reply_markup=main_keyboard())
    await callback.answer()


@dp.message(F.text == "💬 Поддержка")
async def support(message: Message, state: FSMContext):
    await state.set_state(SupportState.waiting_ticket)
    await message.answer("Опиши свою проблему одним сообщением.")


@dp.message(SupportState.waiting_ticket)
async def create_ticket(message: Message, state: FSMContext):
    if not ADMIN_ID:
        await message.answer("⚠️ Поддержка пока не настроена.")
        await state.clear()
        return

    try:
        await bot.send_message(
            ADMIN_ID,
            f"📩 Обращение в поддержку\n"
            f"Пользователь: {message.from_user.full_name}\n"
            f"ID: {message.from_user.id}\n\n"
            f"{message.text or '[Медиафайл]'}"
        )
        await message.answer("✅ Обращение отправлено!", reply_markup=main_keyboard())
    except Exception:
        await message.answer("❌ Не удалось отправить обращение.")

    await state.clear()


async def download_file(file_id, suffix):
    file = await bot.get_file(file_id)
    temp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    temp.close()
    await bot.download_file(file.file_path, destination=temp.name)
    return temp.name


def run_ffmpeg(args):
    subprocess.run(
        [FFMPEG, "-y", "-threads", "1"] + args,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=90
    )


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

    media = message.photo[-1] if is_photo else (
        message.video or message.document
    )

    if media.file_size and media.file_size > 15 * 1024 * 1024:
        await message.answer("❌ Максимальный размер видео — 15 МБ.")
        return

    input_path = None
    output_path = None

    await message.answer("⏳ Начинаю обработку...")

    try:
        if is_photo:
            input_path = await download_file(media.file_id, ".jpg")
        else:
            input_path = await download_file(media.file_id, ".mp4")

        if mode == "gif":
            output_path = tempfile.mktemp(suffix=".gif")

            run_ffmpeg([
                "-i", input_path,
                "-t", "5",
                "-vf", "fps=8,scale=320:-1:flags=fast_bilinear",
                "-threads", "1",
                "-loop", "0",
                output_path
            ])

        elif mode == "sticker_photo":
            output_path = tempfile.mktemp(suffix=".webp")

            image = Image.open(input_path).convert("RGBA")
            image.thumbnail((512, 512))

            canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
            x = (512 - image.width) // 2
            y = (512 - image.height) // 2
            canvas.alpha_composite(image, (x, y))
            canvas.save(output_path, "WEBP", quality=85)

        elif mode == "sticker_video":
            output_path = tempfile.mktemp(suffix=".webm")

            run_ffmpeg([
                "-i", input_path,
                "-t", "3",
                "-an",
                "-vf", "fps=15,scale=256:256:force_original_aspect_ratio=decrease,pad=256:256:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libvpx-vp9",
                "-threads", "1",
                "-b:v", "150K",
                "-deadline", "realtime",
                "-cpu-used", "5",
                "-pix_fmt", "yuv420p",
                output_path
            ])

        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            raise RuntimeError("Empty output")

        if os.path.getsize(output_path) > 45 * 1024 * 1024:
            await message.answer("❌ Результат слишком большой.")
            return

        await message.answer_document(
            FSInputFile(output_path),
            caption="✅ Готово! MediaCraft Bot"
        )

    except Exception:
        logging.exception("Processing error")
        await message.answer(
            "❌ Не удалось обработать файл. Попробуй другое видео."
        )

    finally:
        for path in (input_path, output_path):
            if path and os.path.exists(path):
                os.remove(path)
        await state.clear()


async def main():
    logging.info("MediaCraft Bot started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
