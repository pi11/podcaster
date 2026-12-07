from types import SimpleNamespace

from click.testing import CliRunner
from tortoise import Tortoise

from app import cli as cli_module
from app.models import TgChannel


def test_single_url_download_receives_selected_channel(monkeypatch):
    selected = []

    async def init_db():
        await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
        await Tortoise.generate_schemas()
        await TgChannel.create(id=7, name="Selected", tg_id="-1007")

    async def download(url, channel, *args):
        selected.append((url, channel.id if channel else None))
        return {"title": "Test", "id": 1}

    async def proxies():
        return []

    monkeypatch.setattr(cli_module, "init_db", init_db)
    monkeypatch.setattr(cli_module, "close_db", Tortoise.close_connections)
    monkeypatch.setattr(cli_module, "download_single_url", download)
    monkeypatch.setattr(cli_module.ProxyService, "get_urls_randomized", proxies)
    monkeypatch.setattr(cli_module, "check_pot_provider", lambda logger: True)
    monkeypatch.setattr(cli_module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))

    result = CliRunner().invoke(
        cli_module.cli,
        ["download", "--url", "https://www.youtube.com/watch?v=abcdefghijk", "--tg-channel", "7"],
    )
    assert result.exit_code == 0, result.output
    assert selected == [("https://www.youtube.com/watch?v=abcdefghijk", 7)]


import logging
from datetime import datetime

import pytest

from app.models import Podcast


@pytest.mark.asyncio
async def test_download_single_url_attaches_channel(monkeypatch, tmp_path):
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
    await Tortoise.generate_schemas()
    try:
        old = await TgChannel.create(name="Old", tg_id="-1001")
        new = await TgChannel.create(name="New", tg_id="-1002")
        audio = tmp_path / "audio.mp3"
        audio.write_bytes(b"x" * 10)

        def video_info(url, *args, **kwargs):
            video_id = url.rsplit("=", 1)[-1]
            return {"id": video_id, "title": f"Title {video_id}", "duration": 60}

        monkeypatch.setattr(cli_module, "get_video_info", video_info)
        monkeypatch.setattr(
            cli_module,
            "download_audio_with_retries",
            lambda *args, **kwargs: {"file_path": str(audio)},
        )
        logger = logging.getLogger("test")

        # Fresh download gets the requested channel.
        url = "https://www.youtube.com/watch?v=freshvideo1"
        result = await cli_module.download_single_url(url, new, "64", False, logger)
        assert (await Podcast.get(id=result["id"])).tg_channel_id == new.id

        # Already downloaded (file on disk) is re-attached, not skipped.
        existing = await Podcast.create(
            name="Existing",
            url="https://www.youtube.com/watch?v=existingvid",
            yt_id="existingvid",
            publication_date=datetime(2026, 1, 1),
            tg_channel_id=old.id,
            is_downloaded=True,
            file=str(audio),
        )
        result = await cli_module.download_single_url(
            existing.url, new, "64", False, logger
        )
        assert result["already_downloaded"] is True
        await existing.refresh_from_db()
        assert existing.tg_channel_id == new.id

        # Existing record without a file is re-downloaded and attached.
        missing = await Podcast.create(
            name="Missing",
            url="https://www.youtube.com/watch?v=missingfile",
            yt_id="missingfile",
            publication_date=datetime(2026, 1, 1),
            is_downloaded=False,
        )
        await cli_module.download_single_url(missing.url, new, "64", False, logger)
        await missing.refresh_from_db()
        assert (missing.tg_channel_id, missing.is_downloaded) == (new.id, True)

        # No channel given: the existing assignment is left alone.
        await cli_module.download_single_url(existing.url, None, "64", False, logger)
        await existing.refresh_from_db()
        assert existing.tg_channel_id == new.id
    finally:
        await Tortoise.close_connections()
