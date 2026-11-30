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
