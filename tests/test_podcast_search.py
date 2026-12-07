from datetime import datetime
from types import SimpleNamespace

import pytest
from tortoise import Tortoise

from app.models import Podcast
from app.routes import main
from app.services import PodcastService


@pytest.mark.asyncio
async def test_podcast_search_and_status_filters(monkeypatch):
    await Tortoise.init(db_url="sqlite://:memory:", modules={"models": ["app.models"]})
    await Tortoise.generate_schemas()
    try:
        rows = [
            ("Python news", "weekly digest", True, True, True),
            ("Cooking show", "python recipes inside", True, False, True),
            ("Garden talk", None, False, False, False),
            ("Python deep dive", "", False, True, True),
        ]
        for index, (name, description, active, posted, downloaded) in enumerate(rows):
            await Podcast.create(
                name=name,
                description=description,
                url=f"https://example.com/{index}",
                yt_id=f"vid-{index}",
                publication_date=datetime(2026, 1, 1),
                is_active=active,
                is_posted=posted,
                is_downloaded=downloaded,
            )

        async def names(**kwargs):
            podcasts, total, _, _ = await PodcastService.get_page(page=1, **kwargs)
            assert total == len(podcasts)
            return sorted(p.name for p in podcasts)

        # Title or description, case-insensitive.
        assert await names(search="PYTHON") == [
            "Cooking show",
            "Python deep dive",
            "Python news",
        ]
        assert await names(search="  digest ") == ["Python news"]
        assert await names(statuses={"is_active": False}) == [
            "Garden talk",
            "Python deep dive",
        ]
        assert await names(
            search="python", statuses={"is_active": True, "is_posted": False}
        ) == ["Cooking show"]
        # Unknown fields are ignored rather than passed to the ORM.
        assert len(await names(statuses={"name": "x"})) == 4

        async def capture_render(template, context):
            return context

        monkeypatch.setattr(main, "render", capture_render)
        context = await main.podcasts_list(
            SimpleNamespace(
                args={
                    "q": " python ",
                    "posted": "1",
                    "downloaded": "bogus",
                    "page": "1",
                }
            )
        )
        assert sorted(p.name for p in context["podcasts"]) == [
            "Python deep dive",
            "Python news",
        ]
        assert context["q"] == "python"
        assert context["filters"]["downloaded"] == ""
        assert context["has_filters"] is True
        assert context["return_query"] == "q=python&posted=1"
        assert context["reset_url"] == "/podcasts"

        result = await main.podcasts_update_channel(
            SimpleNamespace(
                form={"tg_channel_id": ""},
                args={"q": "python", "active": "0", "page": "2"},
            ),
            context["podcasts"][0].id,
        )
        assert result.headers["Location"] == "/podcasts?q=python&active=0&page=2"
    finally:
        await Tortoise.close_connections()
