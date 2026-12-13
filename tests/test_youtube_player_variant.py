import logging

from app import cli


def _capture_video_info_options(monkeypatch):
    options = {}

    class FakeYoutubeDL:
        def __init__(self, ydl_opts):
            options.update(ydl_opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def extract_info(self, url, download):
            return {"id": "example"}

    monkeypatch.setattr(cli.yt_dlp, "YoutubeDL", FakeYoutubeDL)
    assert cli.get_video_info("https://www.youtube.com/watch?v=example")["id"] == "example"
    return options["extractor_args"]["youtube"]


def _download_extractor_args():
    command = ["yt-dlp"]
    cli.add_youtube_extractor_arguments(command, logging.getLogger("test"))
    return command[command.index("--extractor-args") + 1]


def test_defaults_let_yt_dlp_choose_client_and_player_variant(monkeypatch):
    monkeypatch.setattr(cli, "YOUTUBE_PLAYER_JS_VARIANT", "")

    extractor_args = _download_extractor_args()
    assert "player_client=default" in extractor_args
    assert "player_js_variant" not in extractor_args

    youtube_options = _capture_video_info_options(monkeypatch)
    assert youtube_options["player_client"] == ["default"]
    assert "player_js_variant" not in youtube_options


def test_configured_player_variant_is_passed_through(monkeypatch):
    monkeypatch.setattr(cli, "YOUTUBE_PLAYER_JS_VARIANT", "tv")

    assert "player_js_variant=tv" in _download_extractor_args()
    assert _capture_video_info_options(monkeypatch)["player_js_variant"] == ["tv"]
