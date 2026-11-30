import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from tortoise import Tortoise

import tg_bot
from app.models import Moderator, Podcast, Source, TgChannel
from app.utils import helpers


def update(user_id, *, callback=None):
    message = SimpleNamespace(reply_text=AsyncMock())
    query = None
    if callback:
        query = SimpleNamespace(
            data=callback,
            answer=AsyncMock(),
            edit_message_reply_markup=AsyncMock(),
            message=message,
        )
    return SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id),
        effective_chat=SimpleNamespace(type="private"),
        effective_message=message,
        message=message,
        callback_query=query,
    )


@pytest.mark.asyncio
async def test_admin_assigns_one_channel_and_can_remove_moderator(monkeypatch):
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
    await Tortoise.generate_schemas()
    monkeypatch.setenv("TG_ADMIN_IDS", "10")
    try:
        first = await TgChannel.create(name="First", tg_id="-1001")
        second = await TgChannel.create(name="Second", tg_id="-1002")
        await tg_bot.add_moderator(update(11), SimpleNamespace(args=["20", str(first.id)]))
        assert not await Moderator.filter(user_id=20).exists()

        await tg_bot.add_moderator(update(10), SimpleNamespace(args=["20", str(first.id)]))
        assert (await Moderator.get(user_id=20)).tg_channel_id == first.id
        await tg_bot.add_moderator(update(10), SimpleNamespace(args=["20", str(second.id)]))
        assert await Moderator.all().count() == 1
        assert (await Moderator.get(user_id=20)).tg_channel_id == second.id
        await tg_bot.remove_moderator(update(10), SimpleNamespace(args=["20"]))
        assert not await Moderator.filter(user_id=20).exists()
    finally:
        await Tortoise.close_connections()


@pytest.mark.asyncio
async def test_moderator_list_and_buttons_are_channel_scoped(tmp_path):
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
    await Tortoise.generate_schemas()
    try:
        first = await TgChannel.create(name="First", tg_id="-1001")
        second = await TgChannel.create(name="Second", tg_id="-1002")
        await Moderator.create(user_id=20, tg_channel_id=first.id)
        audio = tmp_path / "episode.mp3"
        audio.write_bytes(b"test audio")

        async def make(name, channel, **kwargs):
            return await Podcast.create(
                name=name,
                url=f"https://www.youtube.com/watch?v={name:0<11}",
                yt_id=f"{name:0<11}",
                publication_date=datetime(2026, 1, 1),
                tg_channel_id=channel.id,
                is_processed=True,
                is_downloaded=True,
                file=str(audio),
                filesize=audio.stat().st_size,
                **kwargs,
            )

        ready = await make("ready", first)
        foreign = await make("foreign", second)
        large = await make("large", first)
        large.filesize = 50_000_000
        await large.save(update_fields=["filesize"])
        missing = await make("missing", first)
        missing.file = str(tmp_path / "missing.mp3")
        await missing.save(update_fields=["file"])

        shown = update(20)
        await tg_bot.list_command(shown, SimpleNamespace(args=[]))
        texts = [call.args[0] for call in shown.message.reply_text.await_args_list]
        assert texts[0].startswith("Готовые записи: 1.")
        assert any("ready" in text for text in texts)
        assert not any("foreign" in text or "large" in text or "missing" in text for text in texts)

        denied = update(20, callback=f"upload:{foreign.id}")
        await tg_bot.podcast_action(denied, None)
        assert (await Podcast.get(id=foreign.id)).is_awaiting_post is False
        assert denied.callback_query.answer.await_args.kwargs["show_alert"] is True

        queued = update(20, callback=f"upload:{ready.id}")
        await tg_bot.podcast_action(queued, None)
        assert (await Podcast.get(id=ready.id)).is_awaiting_post is True

        hidden = await make("hidden", first)
        action = update(20, callback=f"hide:{hidden.id}")
        await tg_bot.podcast_action(action, None)
        assert (await Podcast.get(id=hidden.id)).is_active is False
    finally:
        await Tortoise.close_connections()


def test_youtube_url_validation():
    assert tg_bot.youtube_video_url("https://youtu.be/abcdefghijk?t=2") == (
        "https://www.youtube.com/watch?v=abcdefghijk"
    )
    assert tg_bot.youtube_video_url("https://www.youtube.com/shorts/abcdefghijk") == (
        "https://www.youtube.com/watch?v=abcdefghijk"
    )
    assert tg_bot.youtube_video_url("https://youtube.com.evil.test/watch?v=abcdefghijk") is None
    assert tg_bot.youtube_video_url("https://youtube.com:bad/watch?v=abcdefghijk") is None


def test_youtube_channel_url_validation():
    assert tg_bot.youtube_channel_url("https://youtube.com/@Example/videos?si=test") == (
        "https://www.youtube.com/@example"
    )
    assert tg_bot.youtube_channel_url("https://m.youtube.com/channel/UC123/featured") == (
        "https://www.youtube.com/channel/UC123"
    )
    assert tg_bot.youtube_channel_url("https://youtube.com/@история") == (
        "https://www.youtube.com/@%D0%B8%D1%81%D1%82%D0%BE%D1%80%D0%B8%D1%8F"
    )
    assert tg_bot.youtube_channel_url("https://youtube.com/watch?v=abcdefghijk") is None
    assert tg_bot.youtube_channel_url("https://youtube.com.evil.test/@example") is None


@pytest.mark.asyncio
async def test_moderator_can_add_youtube_source_only_for_assigned_channel():
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
    await Tortoise.generate_schemas()
    try:
        first = await TgChannel.create(name="First", tg_id="-1001")
        second = await TgChannel.create(name="Second", tg_id="-1002")
        await Moderator.create(user_id=20, tg_channel_id=first.id)
        await Moderator.create(user_id=30, tg_channel_id=second.id)

        unauthorized = update(40)
        await tg_bot.add_channel(
            unauthorized, SimpleNamespace(args=["https://youtube.com/@example"])
        )
        assert await Source.all().count() == 0

        added = update(20)
        await tg_bot.add_channel(
            added, SimpleNamespace(args=["https://youtube.com/@Example/videos", "Example channel"])
        )
        source = await Source.get(url="https://www.youtube.com/@example")
        assert (source.name, source.tg_channel_id, source.min_duration) == (
            "Example channel", first.id, 1800
        )
        assert source.is_active is True
        assert source.max_videos_per_channel == 15

        other = update(30)
        await tg_bot.add_channel(
            other, SimpleNamespace(args=["https://www.youtube.com/@example"])
        )
        assert await Source.all().count() == 1
        assert (await Source.get(id=source.id)).tg_channel_id == first.id
        assert "другому" in other.message.reply_text.await_args.args[0]
    finally:
        await Tortoise.close_connections()


def test_main_builds_telegram_application(monkeypatch):
    monkeypatch.setattr(tg_bot, "TG_TOKEN", "123456:TEST_TOKEN")
    monkeypatch.setattr(tg_bot.Application, "run_polling", lambda self, **kwargs: None)
    real_request = tg_bot.HTTPXRequest
    proxies = []

    def request(**kwargs):
        proxies.append(kwargs.get("proxy"))
        return real_request(**kwargs)

    monkeypatch.setattr(tg_bot, "HTTPXRequest", request)
    tg_bot.main()
    assert proxies == [tg_bot.BOT_PROXY, tg_bot.BOT_PROXY]


@pytest.mark.asyncio
async def test_database_is_available_to_preexisting_background_task(monkeypatch):
    config = {
        "connections": {"default": "sqlite://:memory:"},
        "apps": {"models": {"models": ["app.models"], "default_connection": "default"}},
        "use_tz": False,
    }
    monkeypatch.setattr(helpers, "TORTOISE_ORM", config)
    ready = asyncio.Event()

    async def query_from_other_task():
        await ready.wait()
        return await TgChannel.all().count()

    task = asyncio.create_task(query_from_other_task())
    try:
        await helpers.init_db(global_fallback=True)
        await Tortoise.generate_schemas()
        ready.set()
        assert await task == 0
    finally:
        ready.set()
        await helpers.close_db()


@pytest.mark.asyncio
async def test_sent_link_is_queued_after_download_and_processing(tmp_path, monkeypatch):
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
    await Tortoise.generate_schemas()
    try:
        channel = await TgChannel.create(name="Channel", tg_id="-1001")
        audio = tmp_path / "audio.mp3"
        audio.write_bytes(b"audio")
        url = "https://www.youtube.com/watch?v=abcdefghijk"

        async def spawn(*command, **kwargs):
            assert kwargs["cwd"] == tg_bot.PROJECT_DIR
            stage = command[3]

            async def communicate():
                if stage == "download":
                    await Podcast.create(
                        name="Video", url=url, yt_id="abcdefghijk",
                        publication_date=datetime(2026, 1, 1),
                        tg_channel_id=channel.id, file=str(audio),
                        filesize=audio.stat().st_size, is_downloaded=True,
                    )
                else:
                    assert stage == "process-files"
                    await Podcast.filter(url=url).update(is_processed=True)
                return b"ok", None

            return SimpleNamespace(communicate=communicate, returncode=0)

        monkeypatch.setattr(tg_bot.asyncio, "create_subprocess_exec", spawn)
        message = SimpleNamespace(reply_text=AsyncMock())
        await tg_bot.download_video(url, channel.id, message)
        assert (await Podcast.get(url=url)).is_awaiting_post is True
        assert "очередь" in message.reply_text.await_args.args[0]
    finally:
        await Tortoise.close_connections()
