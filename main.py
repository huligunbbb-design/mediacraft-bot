import asyncio
import hashlib
import logging
import os
import re
import subprocess
import tempfile
import uuid
from io import BytesIO

import imageio_ffmpeg
from PIL import Image

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message,
    KeyboardButton,
    ReplyKeyboardMarkup,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BufferedInputFile,
    InputSticker,
    Update,
)

# SETTINGS

TOKEN = os.getenv("BOT_TOKEN")
PORT = int(os.getenv("PORT", "10000"))
BASE_URL = os.getenv(
    "WEBHOOK_BASE_URL",
    "https://mediacraft-bot.onrender.com"
).rstrip("/")

if not TOKEN:
    raise RuntimeError("BOT_TOKEN is missing")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

# WEBHOOK SECURITY

WEBHOOK_SECRET = hashlib.sha256(
    TOKEN.encode()
).hexdigest()[:32]

WEBHOOK_PATH = f"/webhook/{WEBHOOK_SECRET}"

# MAIN MENU

menu = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🎬 Создать GIF")],
        [KeyboardButton(text="📸 Создать стикер")],
        [KeyboardButton(text="ℹ️ Инструкция")],
    ],
    resize_keyboard=True
)

# STATES

class MediaState(StatesGroup):
    waiting_media = State()
    waiting_action = State()
    waiting_title = State()
    waiting_pack_link = State()

# KEYBOARD

def action_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📦 Создать новый пак",
                    callback_data="new_pack"
                )
            ],
            [
                InlineKeyboardButton(
                    text="➕ Добавить в существующий",
                    callback_data="add_pack"
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ Отмена",
                    callback_data="cancel"
                )
            ]
        ]
    )

# DOWNLOAD FILE

async def download_file(message):
    file_id = None

    if message.photo:
        file_id = message.photo[-1].file_id
    elif message.video:
        file_id = message.video.file_id
    elif message.document:
        file_id = message.document.file_id

    if not file_id:
        return None

    file_info = await bot.get_file(file_id)

    if file_info.file_size and file_info.file_size > 15 * 1024 * 1024:
        raise ValueError("File is too large")

    data = BytesIO()

    await bot.download_file(
        file_info.file_path,
        destination=data
    )

    return data.getvalue()

# PHOTO STICKER

def make_photo_sticker(data):
    image = Image.open(BytesIO(data)).convert("RGBA")
    image.thumbnail((512, 512))

    canvas = Image.new(
        "RGBA",
        (512, 512),
        (0, 0, 0, 0)
    )

    x = (512 - image.width) // 2
    y = (512 - image.height) // 2

    canvas.alpha_composite(image, (x, y))

    output = BytesIO()
    canvas.save(output, format="WEBP")

    return output.getvalue()

# VIDEO STICKER

def make_video_sticker(data):
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "input.mp4")
        result = os.path.join(folder, "sticker.webm")

        with open(source, "wb") as file:
            file.write(data)

        command = [
            FFMPEG,
            "-y",
            "-i", source,
            "-t", "3",
            "-an",
            "-vf",
            "scale=512:512:force_original_aspect_ratio=decrease,"
            "pad=512:512:(ow-iw)/2:(oh-ih)/2:color=black@0,"
            "fps=30,format=yuva420p",
            "-c:v", "libvpx-vp9",
            "-pix_fmt", "yuva420p",
            "-b:v", "200K",
            "-deadline", "good",
            "-cpu-used", "5",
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
            video_data = file.read()

        if len(video_data) > 256 * 1024:
            raise ValueError("Video sticker is too large")

        return video_data

# CREATE GIF

def make_gif(data):
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "input.mp4")
        result = os.path.join(folder, "result.gif")

        with open(source, "wb") as file:
            file.write(data)

        command = [
            FFMPEG,
            "-y",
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

# PACK LINK

def get_pack_name(link):
    match = re.search(
        r"(?:https?://)?t\.me/addstickers/([A-Za-z0-9_]+)",
        link.strip()
    )

    return match.group(1) if match else None

# INPUT STICKER

def make_input_sticker(data, sticker_format):
    extension = "webp" if sticker_format == "static" else "webm"

    return InputSticker(
        sticker=BufferedInputFile(
            data,
            filename=f"sticker.{extension}"
        ),
        format=sticker_format,
        emoji_list=["🙂"]
    )

# START

@dp.message(Command("start"))
async def start(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "👋 Добро пожаловать в MediaCraft Bot!\n\n"
        "Создавай GIF и стикеры прямо в Telegram.",
        reply_markup=menu
    )

# INSTRUCTION

@dp.message(F.text == "ℹ️ Инструкция")
async def instruction(message: Message):
    await message.answer(
        "📖 Инструкция\n\n"
        "🎬 Создать GIF — отправь видео.\n"
        "📸 Создать стикер — отправь фото или видео.\n\n"
        "Можно создать новый стикерпак "
        "или добавить стикер в существующий."
    )

# GIF BUTTON

@dp.message(F.text == "🎬 Создать GIF")
async def gif_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(MediaState.waiting_media)
    await state.update_data(mode="gif")

    await message.answer(
        "Отправь видео для создания GIF (до 15 МБ)."
    )

# STICKER BUTTON

@dp.message(F.text == "📸 Создать стикер")
async def sticker_start(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(MediaState.waiting_media)
    await state.update_data(mode="sticker")

    await message.answer(
        "Отправь фото или видео для создания стикера (до 15 МБ)."
    )

# PROCESS MEDIA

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
                BufferedInputFile(
                    result,
                    filename="result.gif"
                )
            )

            await state.clear()
            return

        if message.photo:
            sticker_format = "static"
            result = await asyncio.to_thread(
                make_photo_sticker,
                data
            )

        elif message.video or message.document:
            sticker_format = "video"

            await message.answer("⏳ Обрабатываю видео...")

            result = await asyncio.to_thread(
                make_video_sticker,
                data
            )

        else:
            await message.answer("Отправь фото или видео.")
            return

        await state.update_data(
            sticker_data=result,
            sticker_format=sticker_format
        )

        await state.set_state(MediaState.waiting_action)

        await message.answer(
            "✅ Стикер готов!\n\nЧто делаем дальше?",
            reply_markup=action_keyboard()
        )

    except Exception:
        logging.exception("Media processing error")

        await message.answer(
            "Не удалось обработать файл. "
            "Попробуй другое фото или видео."
        )

        await state.clear()

# CANCEL BUTTON

@dp.callback_query(F.data == "cancel")
async def cancel(callback, state: FSMContext):
    await state.clear()

    await callback.message.edit_text("Действие отменено.")
    await callback.answer()

# CREATE NEW PACK

@dp.callback_query(
    MediaState.waiting_action,
    F.data == "new_pack"
)
async def new_pack(callback, state: FSMContext):
    await state.set_state(MediaState.waiting_title)

    await callback.message.answer(
        "Напиши название нового стикерпака."
    )

    await callback.answer()

@dp.message(MediaState.waiting_title)
async def create_pack(message: Message, state: FSMContext):
    title = (
        message.text.strip()[:64]
        if message.text
        else "MediaCraft Bot"
    )

    if not title:
        title = "MediaCraft Bot"

    info = await state.get_data()

    try:
        me = await bot.get_me()
        suffix = uuid.uuid4().hex[:8]

        pack_name = (
            f"mc{message.from_user.id}_{suffix}_by_{me.username}"
        )

        sticker = make_input_sticker(
            info["sticker_data"],
            info["sticker_format"]
        )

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
        logging.exception("Pack creation error")

        await message.answer(
            "Не удалось создать стикерпак. "
            "Попробуй ещё раз."
        )

    await state.clear()

# ADD TO EXISTING PACK

@dp.callback_query(
    MediaState.waiting_action,
    F.data == "add_pack"
)
async def add_pack_start(callback, state: FSMContext):
    await state.set_state(MediaState.waiting_pack_link)

    await callback.message.answer(
        "Отправь ссылку на свой стикерпак.\n\n"
        "Пример:\n"
        "https://t.me/addstickers/НазваниеПака"
    )

    await callback.answer()

@dp.message(MediaState.waiting_pack_link)
async def add_to_pack(message: Message, state: FSMContext):
    pack_name = get_pack_name(message.text or "")

    if not pack_name:
        await message.answer(
            "Не понял ссылку. Отправь ссылку ещё раз."
        )
        return

    info = await state.get_data()

    try:
        sticker = make_input_sticker(
            info["sticker_data"],
            info["sticker_format"]
        )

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
        logging.exception("Add sticker error")

        await message.answer(
            "Не удалось добавить стикер.\n"
            "Проверь, что пак принадлежит тебе "
            "и формат подходит."
        )

    await state.clear()

# CANCEL COMMAND

@dp.message(Command("cancel"))
async def cancel_command(message: Message, state: FSMContext):
    await state.clear()

    await message.answer(
        "Действие отменено.",
        reply_markup=menu
    )

# WEBHOOK

async def health_check(request):
    return web.Response(text="MediaCraft Bot is running")

async def webhook_handler(request):
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
        raise web.HTTPForbidden()

    try:
        data = await request.json()
        update = Update.model_validate(
            data,
            context={"bot": bot}
        )

        await dp.feed_update(bot, update)

        return web.Response(text="OK")

    except Exception:
        logging.exception("Webhook processing error")
        return web.Response(status=500, text="Error")

async def on_startup(app):
    webhook_url = BASE_URL + WEBHOOK_PATH

    await bot.set_webhook(
        url=webhook_url,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=dp.resolve_used_update_types(),
        drop_pending_updates=False
    )

    logging.info("MediaCraft Bot webhook started")
    logging.info("Webhook URL: %s", webhook_url)

async def on_shutdown(app):
    await bot.session.close()
    logging.info("MediaCraft Bot stopped")

# APP

app = web.Application()
app.router.add_get("/", health_check)
app.router.add_post(WEBHOOK_PATH, webhook_handler)

app.on_startup.append(on_startup)
app.on_shutdown.append(on_shutdown)

if __name__ == "__main__":
    web.run_app(
        app,
        host="0.0.0.0",
        port=PORT
    )
