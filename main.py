import asyncio
import logging
import os
import re
import subprocess
import tempfile
import uuid
from io import BytesIO

import imageio_ffmpeg
from PIL import Image

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BufferedInputFile,
    InputSticker,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder


TOKEN = os.getenv("BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🎬 Создать GIF")],
        [KeyboardButton(text="📸 Создать стикер")],
        [KeyboardButton(text="ℹ️ Инструкция")],
    ],
    resize_keyboard=True
)


class MediaState(StatesGroup):
    waiting_media = State()
    waiting_action = State()
    waiting_title = State()
    waiting_pack_link = State()


def action_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="📦 Создать новый пак",
                callback_data="new_pack"
            )],
            [InlineKeyboardButton(
                text="➕ Добавить в существующий",
                callback_data="add_pack"
            )],
            [InlineKeyboardButton(
                text="❌ Отмена",
                callback_data="cancel"
            )]
        ]
    )


async def download_file(message: Message):
    file_id = None

    if message.photo:
        file_id = message.photo[-1].file_id
    elif message.video:
        file_id = message.video.file_id
    elif message.document:
        file_id = message.document.file_id

    if not file_id:
        return None

    file = await bot.get_file(file_id)
    if file.file_size and file.file_size > 15 * 1024 * 1024:
        raise ValueError("Файл больше 15 МБ.")

    data = BytesIO()
    await bot.download_file(file.file_path, destination=data)
    return data.getvalue()


def make_photo_sticker(data):
    image = Image.open(BytesIO(data)).convert("RGBA")
    image.thumbnail((512, 512))

    canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    x = (512 - image.width) // 2
    y = (512 - image.height) // 2
    canvas.alpha_composite(image, (x, y))

    output = BytesIO()
    canvas.save(output, format="WEBP")
    return output.getvalue()


def make_video_sticker(data):
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "input.mp4")
        result = os.path.join(folder, "sticker.webm")

        with open(source, "wb") as file:
            file.write(data)

        command = [
            FFMPEG, "-y",
            "-i", source,
            "-t", "3",
            "-an",
            "-vf",
            "scale=512:512:force_original_aspect_ratio=decrease,"
            "pad=512:512:(ow-iw)/2:(oh-ih)/2:color=black,"
            "fps=30,format=yuv420p",
            "-c:v", "libvpx-vp9",
            "-b:v", "200K",
            "-deadline", "good",
            "-cpu-used", "5",
            "-fs", "250000",
            result
        ]

        subprocess.run(
            command,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=90
        )

        with open(result, "rb") as file:
            return file.read()


def make_gif(data):
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "input.mp4")
        result = os.path.join(folder, "result.gif")

        with open(source, "wb") as file:
            file.write(data)

        command = [
            FFMPEG, "-y",
            "-i", source,
            "-t", "5",
            "-vf", "fps=8,scale=320:-1:flags=lanczos",
            "-threads", "1",
            result
        ]

        subprocess.run(
            command,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=90
        )

        with open(result, "rb") as file:
            return file.read()


def get_pack_name(link):
    link = link.strip()
    match = re.search(
        r"(?:https?://)?t\.me/addstickers/([A-Za-z0-9_]+)",
        link
    )
    return match.group(1) if match else None


async def make_input_sticker(data, sticker_format):
    return InputSticker(
        sticker=BufferedInputFile(data, filename="sticker"),
        format=sticker_format,
        emoji_list=["🙂"]
    )


@dp.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 Добро пожаловать в MediaCraft Bot!\n\n"
        "Создавай GIF и стикеры прямо в Telegram.",
        reply_markup=menu
    )


@dp.message(F.text == "ℹ️ Инструкция")
async def instruction(message: Message):
    await message.answer(
        "📖 Инструкция\n\n"
        "🎬 Создать GIF — отправь видео.\n"
        "📸 Создать стикер — отправь фото или видео.\n\n"
        "Для стикеров можно создать новый пак "
        "или добавить их в существующий."
    )


@dp.message(F.text == "🎬 Создать GIF")
async def gif_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(MediaState.waiting_media)
    await state.update_data(mode="gif")
    await message.answer("Отправь видео для создания GIF (до 15 МБ).")


@dp.message(F.text == "📸 Создать стикер")
async def sticker_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(MediaState.waiting_media)
    await state.update_data(mode="sticker")
    await message.answer("Отправь фото или видео для стикера (до 15 МБ).")


@dp.message(MediaState.waiting_media)
async def process_media(message: Message, state: FSMContext):
    info = await state.get_data()
    mode = info.get("mode")

    try:
        data = await download_file(message)

        if not data:
            await message.answer("Отправь фото или видео.")
            return

        if mode == "gif":
            if not message.video and not message.document:
                await message.answer("Для GIF отправь видео.")
                return

            await message.answer("⏳ Создаю GIF...")
            result = await asyncio.to_thread(make_gif, data)

            await message.answer_animation(
                BufferedInputFile(result, filename="result.gif")
            )
            await state.clear()
            return

        if message.photo:
            sticker_format = "static"
            result = await asyncio.to_thread(make_photo_sticker, data)

        elif message.video or message.document:
            sticker_format = "video"
            await message.answer("⏳ Обрабатываю видео...")
            result = await asyncio.to_thread(make_video_sticker, data)

        else:
            await message.answer("Отправь фото или видео.")
            return

        await state.update_data(
            sticker_data=result,
            sticker_format=sticker_format
        )
        await state.set_state(MediaState.waiting_action)

        await message.answer(
            "Готово! Что делаем со стикером?",
            reply_markup=action_keyboard()
        )

    except Exception:
        logging.exception("Ошибка обработки файла")
        await message.answer(
            "Не удалось обработать файл. "
            "Попробуй другое фото или видео."
        )
        await state.clear()


@dp.callback_query(F.data == "cancel")
async def cancel(callback, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Действие отменено.")
    await callback.answer()


@dp.callback_query(
    MediaState.waiting_action,
    F.data == "new_pack"
)
async def new_pack(callback, state: FSMContext):
    await state.set_state(MediaState.waiting_title)
    await callback.message.answer(
        "Напиши название нового стикерпака.\n"
        "Или отправь слово: MediaCraft Bot"
    )
    await callback.answer()


@dp.message(MediaState.waiting_title)
async def create_pack(message: Message, state: FSMContext):
    title = message.text.strip()[:64] if message.text else "MediaCraft Bot"

    if not title:
        title = "MediaCraft Bot"

    info = await state.get_data()
    data = info["sticker_data"]
    sticker_format = info["sticker_format"]

    try:
        me = await bot.get_me()
        suffix = uuid.uuid4().hex[:8]
        pack_name = f"mc{message.from_user.id}{suffix}_by_{me.username}"

        sticker = await make_input_sticker(data, sticker_format)

        await message.answer("⏳ Создаю стикерпак...")

        await bot.create_new_sticker_set(
            user_id=message.from_user.id,
            name=pack_name,
            title=title,
            stickers=[sticker]
        )

        await message.answer(
            "✅ Стикерпак создан!\n\n"
            f"📦 Название: {title}\n"
            f"🔗 https://t.me/addstickers/{pack_name}"
        )

    except Exception:
        logging.exception("Ошибка создания пака")
        await message.answer(
            "Не удалось создать стикерпак. "
            "Проверь формат файла и попробуй ещё раз."
        )

    await state.clear()


@dp.callback_query(
    MediaState.waiting_action,
    F.data == "add_pack"
)
async def add_pack_start(callback, state: FSMContext):
    await state.set_state(MediaState.waiting_pack_link)
    await callback.message.answer(
        "Отправь ссылку на свой стикерпак.\n\n"
        "Пример: https://t.me/addstickers/НазваниеПака"
    )
    await callback.answer()


@dp.message(MediaState.waiting_pack_link)
async def add_to_pack(message: Message, state: FSMContext):
    pack_name = get_pack_name(message.text or "")

    if not pack_name:
        await message.answer("Не понял ссылку. Отправь ссылку на пак ещё раз.")
        return

    info = await state.get_data()
    data = info["sticker_data"]
    sticker_format = info["sticker_format"]

    try:
        sticker = await make_input_sticker(data, sticker_format)

        await bot.add_sticker_to_set(
            user_id=message.from_user.id,
            name=pack_name,
            sticker=sticker
        )

        await message.answer(
            "✅ Стикер добавлен!\n\n"
            f"https://t.me/addstickers/{pack_name}"
        )

    except Exception:
        logging.exception("Ошибка добавления стикера")
        await message.answer(
            "Не удалось добавить стикер.\n"
            "Проверь, что это твой пак и формат стикера подходит."
        )

    await state.clear()


@dp.message(Command("cancel"))
async def cancel_command(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=menu)


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
