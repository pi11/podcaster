"""
Telegram Bot for Podcast Manager
This script runs a Telegram bot that can post podcasts to a Telegram channel.
"""

import asyncio
import logging
import os
import re
import sys
import traceback
from contextlib import ExitStack
from datetime import datetime
from urllib.parse import parse_qs, quote, unquote, urlparse

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackContext, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters
from telegram.request import HTTPXRequest

# App specific imports
from app.models import Moderator, Podcast, Source, TgChannel
from app.services import (
    PUBLISH_INTERVAL_MAX_HOURS,
    PodcastService,
    SourceService,
    parse_publish_interval,
)
from app.config import TG_TOKEN, TG_CHANNEL
from app.utils.helpers import close_db, init_db, extract_hashtags

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler("telegram_bot.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
# Proxy for Telegram API requests; empty means a direct connection
BOT_PROXY = os.getenv("BOT_PROXY", "").strip() or None


async def start(update: Update, context: CallbackContext) -> None:
    """Send a message when the command /start is issued."""
    await update.message.reply_text(
        "Бот подкастов. Отправьте ссылку на YouTube для загрузки аудио. "
        "Команда /list покажет готовые записи. /help — справка.\n"
        f"Ваш Telegram ID: {update.effective_user.id}"
    )


async def help_command(update: Update, context: CallbackContext) -> None:
    """Send a message when the command /help is issued."""
    help_text = (
        "/list — готовые записи для вашего канала\n"
        "Ссылка на YouTube — скачать и обработать аудио\n"
        "/addchannel URL [название] — добавить YouTube-канал\n"
        "/queue — запланированные публикации\n"
        "/speed [часы] — показать или изменить скорость публикации\n"
        "/channels — каналы (только администратор)\n"
        "/addmoderator ID_пользователя ID_канала — назначить редактора\n"
        "/removemoderator ID_пользователя — удалить редактора"
    )
    await update.message.reply_text(help_text)


async def status_command(update: Update, context: CallbackContext) -> None:
    """Show bot status and configuration."""

    channel_id = TG_CHANNEL

    # Count total and pending podcasts
    try:
        await init_db()
        total_count = await PodcastService.count()
        pending_count = await PodcastService.count(is_posted=False)

        status_text = (
            f"🤖 Bot Status:\n\n"
            f"Telegram Channel: {channel_id}\n"
            f"Total Podcasts: {total_count}\n"
            f"Pending Podcasts: {pending_count}\n"
        )

        await update.message.reply_text(status_text)
    except Exception as e:
        logger.error(f"Error in status command: {e}")
        await update.message.reply_text(f"Error getting status: {str(e)}")
    finally:
        await close_db()


async def post_telegram(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Post a specific podcast to the channel."""
    # Check if podcast_id is provided

    try:
        # Get the podcast
        podcast = await PodcastService.get_post()  # ready for posting podcasts
        if not podcast:
            print("No podcasts for posting, skip for now")
            return
        # Post to channel
        channel = await podcast.tg_channel
        if channel is None:
            logger.error("Podcast %s has no Telegram channel", podcast.id)
            return
        success = await post_podcast_to_telegram(podcast, context.bot, channel.tg_id)

        if success:
            # Update podcast status if it was successfully posted
            if not podcast.is_posted:
                podcast.is_posted = True
                await podcast.save()

                print(f"Podcast '{podcast.name}' posted to channel successfully.")

        else:
            print(f"Failed to post podcast '{podcast.name}' to channel.")
            if podcast.failed_times > 3:
                print("Failed 4 times, mark podcast as inactive")
                podcast.is_active = False
                await podcast.save()
            else:
                podcast.failed_times += 1
                await podcast.save()

    except Exception as e:
        logger.error(f"Error in post command: {e}")
        print(traceback.format_exc())
        print(f"Error posting podcast: {str(e)}")



async def post_podcast_to_telegram(podcast, bot, channel_id):
    """
    Post a podcast to the Telegram channel

    Args:
        podcast: Podcast object
        bot: Telegram bot instance
        channel_id: Channel ID to post to

    Returns:
        bool: True if successful, False otherwise
    """
    if not podcast:
        print("No podcast")
    else:
        print(f"Podcast: {podcast}")
    try:
        # Format the message according to requirements
        message = f"{podcast.name}\n{podcast.url}\n"
        cats = await podcast.categories
        source = await podcast.source
        if source:
            message += "\n"
            hashtag = "#" + source.name.replace(" ", "").replace("'", "").lower()
            message += f"{hashtag} "

        hashtags = [c.name.replace(" ", "").lower().strip() for c in cats]
        if source:
            if source.extract_tags:
                # also extract tags from description
                hashtags += extract_hashtags(podcast.description)
        else:  # by default extraxt tags anyway
            hashtags += extract_hashtags(podcast.description)

        proc_hashtags = [h.lower().strip() for h in hashtags]
        hashtags = list(set(proc_hashtags))

        for hashtag in hashtags[:8]:  # max 8 hash tags
            message += f"#{hashtag.lower()} "

        with open(podcast.file, "rb") as audio, ExitStack() as stack:
            if podcast.thumbnail and os.path.exists(podcast.thumbnail):
                thumbnail = stack.enter_context(open(podcast.thumbnail, "rb"))
                print("Posting with thumbnail!")
            else:
                print("Posting without thumb")
                thumbnail = None

            await bot.send_audio(
                chat_id=channel_id,
                audio=audio,
                caption=message,
                title=podcast.name,
                thumbnail=thumbnail,
                read_timeout=30,  # Read timeout in seconds
                write_timeout=50,  # Write timeout in seconds
                connect_timeout=10,
            )
        logger.info(f"Posted podcast '{podcast.name}' to Telegram channel")
        podcast.is_posted = True
        podcast.publication_date = datetime.now()
        await podcast.save()
        return True

    except Exception as e:
        logger.error(f"Failed to post podcast to Telegram: {e}")
        print(traceback.format_exc())
        return False


MAX_BOT_AUDIO_BYTES = 50_000_000
PAGE_SIZE = 8
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
active_downloads: set[str] = set()


def admin_ids() -> set[int]:
    """Telegram user IDs configured as bot administrators."""
    ids = set()
    for value in os.getenv("TG_ADMIN_IDS", "").split(","):
        try:
            ids.add(int(value.strip()))
        except ValueError:
            if value.strip():
                logger.warning("Invalid TG_ADMIN_IDS entry: %r", value)
    return ids


def private_user(update: Update):
    if update.effective_chat and update.effective_chat.type == "private":
        return update.effective_user
    return None


def youtube_video_url(text: str) -> str | None:
    """Accept one YouTube video URL and normalize it to its watch URL."""
    parts = text.strip().split()
    if len(parts) != 1:
        return None
    try:
        parsed = urlparse(parts[0])
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or parsed.port:
            return None
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            video_ids = parse_qs(parsed.query).get("v", [])
            video_id = video_ids[0] if len(video_ids) == 1 else ""
        elif parsed.path.startswith(("/shorts/", "/live/", "/embed/")):
            video_id = parsed.path.split("/")[2]
        else:
            return None
    elif host == "youtu.be":
        video_id = parsed.path.strip("/")
    else:
        return None
    if not VIDEO_ID.fullmatch(video_id):
        return None
    return f"https://www.youtube.com/watch?v={video_id}"


def youtube_channel_url(text: str) -> str | None:
    """Normalize a YouTube channel URL for the existing source downloader."""
    try:
        parsed = urlparse(text.strip())
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or parsed.port:
            return None
    except ValueError:
        return None
    if (parsed.hostname or "").lower() not in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        return None
    path = unquote(parsed.path).rstrip("/")
    path = re.sub(r"/(videos|featured|streams|shorts)$", "", path)
    if not re.fullmatch(r"/(?:@[\w.-]+|channel/[A-Za-z0-9_-]+|(?:c|user)/[\w.-]+)", path):
        return None
    if path.startswith("/@"):
        path = path.lower()
    url = f"https://www.youtube.com{quote(path, safe='/@._-')}"
    return url if len(url) <= 500 else None


async def moderator_for(update: Update):
    user = private_user(update)
    return await Moderator.filter(user_id=user.id).first() if user else None


async def channels_command(update: Update, context: CallbackContext) -> None:
    user = private_user(update)
    if not user or user.id not in admin_ids():
        await update.effective_message.reply_text("Доступ запрещён.")
        return
    channels = await TgChannel.all().order_by("id")
    lines = [f"{channel.id} — {channel.name} ({channel.tg_id})" for channel in channels]
    await update.message.reply_text("Каналы:\n" + ("\n".join(lines) or "Нет каналов."))


async def add_moderator(update: Update, context: CallbackContext) -> None:
    user = private_user(update)
    if not user or user.id not in admin_ids():
        await update.effective_message.reply_text("Доступ запрещён.")
        return
    if len(context.args) != 2:
        await update.message.reply_text("Формат: /addmoderator ID_пользователя ID_канала. Список: /channels")
        return
    try:
        user_id, channel_id = map(int, context.args)
    except ValueError:
        await update.message.reply_text("Оба ID должны быть числами.")
        return
    if user_id <= 0 or channel_id <= 0:
        await update.message.reply_text("Оба ID должны быть положительными.")
        return
    channel = await TgChannel.filter(id=channel_id).first()
    if channel is None:
        await update.message.reply_text("Канал не найден. Список: /channels")
        return
    await Moderator.update_or_create(defaults={"tg_channel_id": channel.id}, user_id=user_id)
    await update.message.reply_text(f"Редактор {user_id} назначен на канал «{channel.name}».")


async def remove_moderator(update: Update, context: CallbackContext) -> None:
    user = private_user(update)
    if not user or user.id not in admin_ids():
        await update.effective_message.reply_text("Доступ запрещён.")
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("Формат: /removemoderator ID_пользователя")
        return
    count = await Moderator.filter(user_id=int(context.args[0])).delete()
    await update.message.reply_text("Редактор удалён." if count else "Редактор не найден.")


async def add_channel(update: Update, context: CallbackContext) -> None:
    """Let a moderator add a YouTube source for their assigned Telegram channel."""
    moderator = await moderator_for(update)
    if moderator is None:
        await update.effective_message.reply_text("Доступ запрещён. Ваш Telegram ID: " + str(update.effective_user.id))
        return
    if not context.args:
        await update.message.reply_text("Формат: /addchannel URL_YouTube_канала [название]")
        return
    url = youtube_channel_url(context.args[0])
    if url is None:
        await update.message.reply_text("Нужна ссылка на YouTube-канал, например https://www.youtube.com/@example")
        return
    name = " ".join(context.args[1:]).strip() or urlparse(url).path.rsplit("/", 1)[-1]
    if len(name) > 200:
        await update.message.reply_text("Название канала слишком длинное (максимум 200 символов).")
        return
    existing = await Source.filter(url=url).first()
    if existing is not None:
        if existing.tg_channel_id == moderator.tg_channel_id:
            await update.message.reply_text("Этот YouTube-канал уже добавлен для вашего Telegram-канала.")
        else:
            await update.message.reply_text("Этот YouTube-канал уже привязан к другому Telegram-каналу.")
        return
    source = await SourceService.create(
        url=url, name=name, tg_channel_id=moderator.tg_channel_id,
        min_duration=1800,
    )
    if source is None:
        await update.message.reply_text("Канал уже добавлен. Обновите список позже.")
        return
    await update.message.reply_text(
        f"YouTube-канал «{source.name}» добавлен. Видео появятся после следующего запуска загрузчика."
    )


def ready_query(channel_id: int):
    return Podcast.filter(
        tg_channel_id=channel_id,
        is_active=True,
        is_posted=False,
        is_downloaded=True,
        is_processed=True,
        is_awaiting_post=False,
        filesize__gt=0,
        filesize__lt=MAX_BOT_AUDIO_BYTES,
    )


def valid_audio(podcast: Podcast) -> bool:
    try:
        return bool(podcast.file) and 0 < os.path.getsize(podcast.file) < MAX_BOT_AUDIO_BYTES
    except OSError:
        return False


async def list_command(update: Update, context: CallbackContext) -> None:
    moderator = await moderator_for(update)
    if not moderator:
        await update.effective_message.reply_text("Доступ запрещён. Сообщите администратору ваш Telegram ID: " + str(update.effective_user.id))
        return
    try:
        page = max(1, int(context.args[0])) if context.args else 1
    except ValueError:
        page = 1
    candidates = await ready_query(moderator.tg_channel_id).order_by("publication_date", "id")
    available = [podcast for podcast in candidates if valid_audio(podcast)]
    total = len(available)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    podcasts = available[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    await update.message.reply_text(f"Готовые записи: {total}. Страница {page}/{pages}.")
    for podcast in podcasts:
        buttons = InlineKeyboardMarkup([[
            InlineKeyboardButton("Загрузить", callback_data=f"upload:{podcast.id}"),
            InlineKeyboardButton("Запланировать", callback_data=f"schedule:{podcast.id}"),
            InlineKeyboardButton("Скрыть", callback_data=f"hide:{podcast.id}"),
        ]])
        title = podcast.name[:250]
        await update.message.reply_text(
            f"{title}\n{podcast.url}\n{podcast.get_size_mb()}",
            reply_markup=buttons,
            disable_web_page_preview=True,
        )
    if not podcasts:
        await update.message.reply_text("На этой странице нет доступных файлов.")
    if page < pages:
        await update.message.reply_text(f"Следующая страница: /list {page + 1}")


async def podcast_action(update: Update, context: CallbackContext) -> None:
    query = update.callback_query
    moderator = await moderator_for(update)
    if not moderator:
        await query.answer("Доступ запрещён.", show_alert=True)
        return
    try:
        action, raw_id = query.data.split(":", 1)
        podcast_id = int(raw_id)
    except (AttributeError, TypeError, ValueError):
        await query.answer("Неизвестное действие.", show_alert=True)
        return
    podcast = await ready_query(moderator.tg_channel_id).filter(id=podcast_id).first()
    if podcast is None or not valid_audio(podcast):
        await query.answer("Запись больше не доступна.", show_alert=True)
        return
    if action == "upload":
        changed = await ready_query(moderator.tg_channel_id).filter(id=podcast_id).update(is_awaiting_post=True, scheduled_at=None)
        result = "Поставлено в очередь на публикацию."
    elif action == "schedule":
        scheduled = await PodcastService.schedule(podcast_id, tg_channel_id=moderator.tg_channel_id)
        changed = scheduled is not None and scheduled.scheduled_at is not None
        if changed:
            result = f"Публикация запланирована на {scheduled.get_scheduled()}."
    elif action == "hide":
        changed = await ready_query(moderator.tg_channel_id).filter(id=podcast_id).update(is_active=False)
        result = "Запись скрыта."
    else:
        await query.answer("Неизвестное действие.", show_alert=True)
        return
    if not changed:
        await query.answer("Запись уже обработана.", show_alert=True)
        return
    await query.answer(result)
    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text(result)


async def speed_command(update: Update, context: CallbackContext) -> None:
    """Show or change the moderator's channel publish interval in hours."""
    moderator = await moderator_for(update)
    if moderator is None:
        await update.effective_message.reply_text("Доступ запрещён. Ваш Telegram ID: " + str(update.effective_user.id))
        return
    channel = await TgChannel.get(id=moderator.tg_channel_id)
    if not context.args:
        await update.message.reply_text(
            f"Скорость публикации канала «{channel.name}»: раз в {channel.publish_interval_hours} ч.\n"
            "Изменить: /speed ЧАСЫ"
        )
        return
    hours = parse_publish_interval(context.args[0]) if len(context.args) == 1 else None
    if hours is None:
        await update.message.reply_text(f"Формат: /speed ЧАСЫ (целое число от 1 до {PUBLISH_INTERVAL_MAX_HOURS}).")
        return
    channel.publish_interval_hours = hours
    await channel.save(update_fields=["publish_interval_hours"])
    await update.message.reply_text(
        f"Скорость публикации канала «{channel.name}»: раз в {hours} ч. "
        "Применяется к новым запланированным записям."
    )


async def queue_command(update: Update, context: CallbackContext) -> None:
    """List the moderator's channel podcasts scheduled for publication."""
    moderator = await moderator_for(update)
    if moderator is None:
        await update.effective_message.reply_text("Доступ запрещён. Ваш Telegram ID: " + str(update.effective_user.id))
        return
    scheduled = await Podcast.filter(
        tg_channel_id=moderator.tg_channel_id,
        is_active=True,
        is_posted=False,
        is_awaiting_post=True,
        scheduled_at__isnull=False,
    ).order_by("scheduled_at", "id")
    if not scheduled:
        await update.message.reply_text("Запланированных публикаций нет.")
        return
    lines = [f"{podcast.get_scheduled()} — {podcast.name[:100]}" for podcast in scheduled[:50]]
    await update.message.reply_text(
        f"Запланировано: {len(scheduled)}\n" + "\n".join(lines),
        disable_web_page_preview=True,
    )


async def download_video(url: str, channel_id: int, message) -> None:
    """Use the existing CLI pipeline without blocking Telegram polling."""
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.cli", "download", "--url", url,
        "--tg-channel", str(channel_id),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        cwd=PROJECT_DIR,
    )
    output, _ = await process.communicate()
    if process.returncode != 0 or b"Failed to download from URL" in output:
        logger.error("Download failed for %s: %s", url, output.decode(errors="replace")[-2000:])
        await message.reply_text("Не удалось скачать видео. Проверьте ссылку или попробуйте позже.")
        return
    video_id = parse_qs(urlparse(url).query)["v"][0]
    podcast = await Podcast.filter(yt_id=video_id, tg_channel_id=channel_id, is_downloaded=True).first()
    if podcast is None:
        await message.reply_text("Загрузка завершилась, но запись не найдена.")
        return
    if not podcast.is_processed:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.cli", "process-files", "--podcast-id", str(podcast.id),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            cwd=PROJECT_DIR,
        )
        output, _ = await process.communicate()
        await podcast.refresh_from_db()
        if process.returncode != 0 or not podcast.is_processed:
            logger.error("Processing failed for %s: %s", url, output.decode(errors="replace")[-2000:])
            await message.reply_text("Аудио скачано, но обработка не удалась. Попробуйте позже.")
            return
    if not valid_audio(podcast):
        await message.reply_text("Аудио обработано, но его размер превышает лимит бота 50 МБ.")
        return
    queued = await ready_query(channel_id).filter(id=podcast.id).update(is_awaiting_post=True)
    if queued:
        await message.reply_text("Аудио готово и поставлено в очередь публикации на ваш канал.")
    else:
        await message.reply_text("Аудио готово, но его не удалось поставить в очередь. Проверьте /list.")


async def video_message(update: Update, context: CallbackContext) -> None:
    moderator = await moderator_for(update)
    if moderator is None:
        await update.message.reply_text("Доступ запрещён. Ваш Telegram ID: " + str(update.effective_user.id))
        return
    url = youtube_video_url(update.message.text)
    if url is None:
        await update.message.reply_text("Отправьте одну ссылку на видео YouTube.")
        return
    video_id = parse_qs(urlparse(url).query)["v"][0]
    existing = await Podcast.filter(yt_id=video_id).first()
    if existing:
        if existing.tg_channel_id != moderator.tg_channel_id:
            await update.message.reply_text("Видео уже привязано к другому каналу.")
            return
        if existing.is_posted:
            await update.message.reply_text("Видео уже опубликовано в канале.")
            return
        if not existing.is_active:
            await update.message.reply_text("Видео скрыто. Для повторной активации обратитесь к администратору.")
            return
        if existing.is_awaiting_post:
            await update.message.reply_text("Видео уже в очереди на публикацию.")
            return
        if existing.is_processed and valid_audio(existing):
            queued = await ready_query(moderator.tg_channel_id).filter(id=existing.id).update(is_awaiting_post=True)
            await update.message.reply_text(
                "Видео уже скачано и поставлено в очередь публикации."
                if queued else "Видео уже есть в базе, но сейчас не готово к публикации."
            )
            return
        if existing.is_processed and existing.file and os.path.isfile(existing.file):
            await update.message.reply_text("Аудио превышает лимит бота 50 МБ.")
            return
    if video_id in active_downloads:
        await update.message.reply_text("Это видео уже скачивается. Дождитесь уведомления.")
        return
    await update.message.reply_text("Скачиваю и обрабатываю аудио. Сообщу, когда оно будет готово.")
    active_downloads.add(video_id)
    async def run_download():
        try:
            await download_video(url, moderator.tg_channel_id, update.message)
        finally:
            active_downloads.discard(video_id)
    context.application.create_task(run_download(), update=update)


async def bot_start(application) -> None:
    await init_db(global_fallback=True)
    await application.bot.set_my_commands([
        BotCommand("start", "Начать"), BotCommand("help", "Справка"),
        BotCommand("list", "Готовые записи"),
        BotCommand("addchannel", "Добавить YouTube-канал"),
        BotCommand("queue", "Запланированные публикации"),
        BotCommand("speed", "Скорость публикации"),
        BotCommand("channels", "Каналы (администратор)"),
        BotCommand("addmoderator", "Назначить редактора (администратор)"),
        BotCommand("removemoderator", "Удалить редактора (администратор)"),
    ])


async def bot_stop(application) -> None:
    await close_db()


async def error_handler(update: Update, context: CallbackContext) -> None:
    """Log the error and send a message to the user."""
    logger.error(f"Exception while handling an update: {context.error}")

    if update and update.effective_message:
        await update.effective_message.reply_text(
            "An error occurred while processing your request. Please try again later."
        )


async def post_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Job to post awaited"""
    print("hello")
    logger.info("Scheduled job: hello")


def main():
    """Start the bot."""
    # Load configuration

    token = TG_TOKEN
    if not token:
        logger.error("Bot token not found in configuration. Exiting.")
        return

    # Create the Application
    request = HTTPXRequest(
        proxy=BOT_PROXY,
        connect_timeout=60.0,
        read_timeout=90.0,
        write_timeout=620.0,  # для загрузки больших файлов
        pool_timeout=90.0,
    )
    updates_request = HTTPXRequest(
        proxy=BOT_PROXY,
        connect_timeout=60.0,
        read_timeout=90.0,
        write_timeout=90.0,
        pool_timeout=90.0,
    )
    application = (Application.builder().token(token).request(request)
                   .get_updates_request(updates_request)
                   .post_init(bot_start).post_shutdown(bot_stop).build())

    # Add command handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("channels", channels_command))
    application.add_handler(CommandHandler("addmoderator", add_moderator))
    application.add_handler(CommandHandler("removemoderator", remove_moderator))
    application.add_handler(CommandHandler("list", list_command))
    application.add_handler(CommandHandler("addchannel", add_channel))
    application.add_handler(CommandHandler("speed", speed_command))
    application.add_handler(CommandHandler("queue", queue_command))
    application.add_handler(CallbackQueryHandler(podcast_action, pattern=r"^(upload|schedule|hide):\d+$"))
    application.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, video_message))
    # application.add_handler(CommandHandler("status", status_command))
    # application.add_handler(CommandHandler("post", post_command))

    # Add error handler
    application.add_error_handler(error_handler)

    job_queue = application.job_queue
    job_minute = job_queue.run_repeating(post_telegram, interval=30, first=10)

    # Start the Bot
    logger.info("Starting Telegram Bot")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
