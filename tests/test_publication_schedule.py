from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from tortoise import Tortoise

import tg_bot
from app.models import Moderator, Podcast, TgChannel
from app.routes import main
from app.services import PodcastService


@asynccontextmanager
async def database():
    # Same as production config (app/config.py): naive local datetimes.
    await Tortoise.init(
        db_url="sqlite://:memory:", modules={"models": ["app.models"]}, use_tz=False
    )
    await Tortoise.generate_schemas()
    try:
        yield
    finally:
        await Tortoise.close_connections()


async def make(name, channel, tmp_path=None, **kwargs):
    data = dict(
        name=name,
        url=f"https://www.youtube.com/watch?v={name:0<11}",
        yt_id=f"{name:0<11}",
        publication_date=datetime(2026, 1, 1),
        tg_channel_id=channel.id if channel else None,
        is_processed=True,
        is_downloaded=True,
    )
    if tmp_path is not None:
        audio = tmp_path / f"{name}.mp3"
        audio.write_bytes(b"audio")
        data.update(file=str(audio), filesize=audio.stat().st_size)
    data.update(kwargs)
    return await Podcast.create(**data)


def close_to(moment, expected):
    return abs((moment - expected).total_seconds()) < 5


@pytest.mark.asyncio
async def test_slots_chain_from_last_publication():
    async with database():
        channel = await TgChannel.create(name="Ch", tg_id="-1001", publish_interval_hours=6)
        other = await TgChannel.create(name="Other", tg_id="-1002")
        now = datetime.now()

        # Channel never posted: first scheduled podcast is due right away.
        first = await PodcastService.schedule((await make("first", channel)).id)
        assert first.is_awaiting_post and close_to(first.scheduled_at, now)

        # Next ones chain after the latest scheduled slot.
        second = await PodcastService.schedule((await make("second", channel)).id)
        assert close_to(second.scheduled_at, first.scheduled_at + timedelta(hours=6))
        third = await PodcastService.schedule((await make("third", channel)).id)
        assert close_to(third.scheduled_at, second.scheduled_at + timedelta(hours=6))

        # Scheduling again is a no-op; other channels are independent.
        again = await PodcastService.schedule(third.id)
        assert again.scheduled_at == third.scheduled_at
        foreign = await PodcastService.schedule((await make("foreign", other)).id)
        assert close_to(foreign.scheduled_at, now)

        # Only podcasts whose time has come are handed to the poster.
        due = await PodcastService.get_post()
        assert due.id in {first.id, foreign.id}
        await Podcast.filter(id__in=[first.id, foreign.id]).update(is_posted=True)
        assert await PodcastService.get_post() is None

        # Unassigned or mismatched-channel podcasts cannot be scheduled.
        assert await PodcastService.schedule((await make("nochan", None)).id) is None
        loose = await make("loose", channel)
        assert await PodcastService.schedule(loose.id, tg_channel_id=other.id) is None


@pytest.mark.asyncio
async def test_slot_after_recent_post_and_interval_change():
    async with database():
        channel = await TgChannel.create(name="Ch", tg_id="-1001", publish_interval_hours=2)
        posted_at = datetime.now() - timedelta(hours=1)
        await make("posted", channel, is_posted=True, publication_date=posted_at)
        scheduled = await PodcastService.schedule((await make("next", channel)).id)
        assert close_to(scheduled.scheduled_at, posted_at + timedelta(hours=2))

        # A post long ago does not push the slot into the past.
        quiet = await TgChannel.create(name="Quiet", tg_id="-1003")
        await make("old", quiet, is_posted=True, publication_date=datetime.now() - timedelta(days=3))
        soon = await PodcastService.schedule((await make("soon", quiet)).id)
        assert close_to(soon.scheduled_at, datetime.now())

        # Immediate posting overrides an existing schedule.
        immediate = await PodcastService.mark_for_post(scheduled.id)
        assert immediate.scheduled_at is None


@pytest.mark.asyncio
async def test_tg_form_publish_interval():
    async with database():
        def request(form):
            return SimpleNamespace(form=form, headers={})

        await main.tg_create(request({"id": "-1001", "name": "Default"}))
        assert (await TgChannel.get(tg_id="-1001")).publish_interval_hours == 6
        await main.tg_create(request({"id": "-1002", "name": "Fast", "publish_interval_hours": "3"}))
        assert (await TgChannel.get(tg_id="-1002")).publish_interval_hours == 3
        bad = await main.tg_create(request({"id": "-1003", "name": "Bad", "publish_interval_hours": "0"}))
        assert bad.status == 400
        assert not await TgChannel.filter(tg_id="-1003").exists()


@pytest.mark.asyncio
async def test_web_schedule_route(monkeypatch):
    async with database():
        channel = await TgChannel.create(name="Ch", tg_id="-1001")
        podcast = await make("web", channel)
        rendered = {}

        async def fake_render(template, context):
            rendered.update(template=template, p=context["p"])
            return main.response.text("ok")

        monkeypatch.setattr(main, "render", fake_render)
        result = await main.podcasts_schedule(SimpleNamespace(), podcast.id)
        assert result.status == 200
        assert rendered["template"] == "podcasts/posted.html"
        assert (await Podcast.get(id=podcast.id)).scheduled_at is not None

        unassigned = await make("unassigned", None)
        result = await main.podcasts_schedule(SimpleNamespace(), unassigned.id)
        assert "TG канал" in result.body.decode()
        assert (await Podcast.get(id=unassigned.id)).is_awaiting_post is False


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
async def test_moderator_schedules_and_changes_speed(tmp_path):
    async with database():
        channel = await TgChannel.create(name="Ch", tg_id="-1001")
        other = await TgChannel.create(name="Other", tg_id="-1002")
        await Moderator.create(user_id=20, tg_channel_id=channel.id)

        shown = update(20)
        await tg_bot.speed_command(shown, SimpleNamespace(args=[]))
        assert "6 ч" in shown.message.reply_text.await_args.args[0]

        changed = update(20)
        await tg_bot.speed_command(changed, SimpleNamespace(args=["4"]))
        assert (await TgChannel.get(id=channel.id)).publish_interval_hours == 4
        assert (await TgChannel.get(id=other.id)).publish_interval_hours == 6
        invalid = update(20)
        await tg_bot.speed_command(invalid, SimpleNamespace(args=["abc"]))
        assert (await TgChannel.get(id=channel.id)).publish_interval_hours == 4
        denied = update(99)
        await tg_bot.speed_command(denied, SimpleNamespace(args=["1"]))
        assert (await TgChannel.get(id=channel.id)).publish_interval_hours == 4

        first = await make("first", channel, tmp_path)
        second = await make("second", channel, tmp_path)
        foreign = await make("foreign", other, tmp_path)

        listed = update(20)
        await tg_bot.list_command(listed, SimpleNamespace(args=[]))
        markups = [c.kwargs.get("reply_markup") for c in listed.message.reply_text.await_args_list]
        callbacks = [b.callback_data for m in markups if m for row in m.inline_keyboard for b in row]
        assert f"schedule:{first.id}" in callbacks

        for podcast in (first, second):
            action = update(20, callback=f"schedule:{podcast.id}")
            await tg_bot.podcast_action(action, None)
            assert "запланирована" in action.callback_query.answer.await_args.args[0]
        first, second = await Podcast.get(id=first.id), await Podcast.get(id=second.id)
        assert close_to(second.scheduled_at, first.scheduled_at + timedelta(hours=4))

        blocked = update(20, callback=f"schedule:{foreign.id}")
        await tg_bot.podcast_action(blocked, None)
        assert (await Podcast.get(id=foreign.id)).is_awaiting_post is False

        queue = update(20)
        await tg_bot.queue_command(queue, SimpleNamespace(args=[]))
        text = queue.message.reply_text.await_args.args[0]
        assert text.startswith("Запланировано: 2") and "first" in text and "foreign" not in text
