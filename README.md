# YouTube to Telegram Podcast Manager

An application for automating YouTube video downloads and publishing them as audio files to Telegram channels. This project was created for easing publishing to telegram channel - https://t.me/mp3dreams

## Features

### Core Capabilities
- **Automatic downloading** of YouTube channel videos in MP3 format
- **Telegram bot** for automated podcast publishing
- **Content filtering** by keywords and categories
- **Channel and source management** via web interface
- **Statistics** and publication monitoring
- **Automatic tagging** with hashtag extraction
- **Web panel** for content management

### Technical Features
- **Audio compression** for files larger than 50 MB
- **Metadata embedding** and cover art in MP3 files
- **Publication scheduler** (not used for now)
- **Video duration filtering**
- **Thumbnail support**
- **CLI interface** for automation


## Installation

### Requirements
- Python 3.12+
- PostgreSQL
- yt-dlp
- ffmpeg (for compression)

### Install Dependencies
```bash
pip install -r requirements.txt
```

### Environment Setup
Copy the example config; it reads its settings from `.env`:
```bash
cp app/config.example.py app/config.py
```

Create a `.env` file:
```env
DB_URL=postgres://username:password@localhost:5432/podcaster
TG_TOKEN=your_telegram_bot_token
TG_CHANNEL=@your_channel_name
TG_ADMIN_IDS=123456789
# Optional proxy for the bot's Telegram requests; leave empty to connect directly
# Example: socks5://127.0.0.1:10808
BOT_PROXY=
# Password for the web panel (required to start web.py)
WEB_PASSWORD=choose_a_long_password
DEBUG=False
MEDIA_DIR=media
POT_PROVIDER_URL=http://127.0.0.1:4416
# Primary yt-dlp player client; "default" uses yt-dlp's own current choice
YOUTUBE_PLAYER_CLIENT=default
# Cookie-free clients tried after the primary download fails
YOUTUBE_FALLBACK_CLIENTS=tv_simply,mweb,android_vr,web_safari
# Optional YouTube player JS variant; leave empty to let yt-dlp choose
# (forcing "tv" currently causes Googlevideo 403s)
YOUTUBE_PLAYER_JS_VARIANT=
```

### Database Initialization
Run these commands from the repository root. Setting `PYTHONPATH` ensures
Aerich imports this project's `app.config` if other projects also use an `app`
package.
```bash
PYTHONPATH=. aerich init -t app.config.TORTOISE_ORM
PYTHONPATH=. aerich init-db
PYTHONPATH=. aerich migrate
PYTHONPATH=. aerich upgrade
```

## Usage

### CLI Commands

#### Content Download
```bash
# Download from all sources
poetry run podcast download

# Download from specific source
poetry run podcast download --source-id 1

# Download specific video
poetry run podcast download --url "https://youtube.com/watch?v=..." --tg-channel 1

# Override the proxy list for one run
poetry run podcast download --url "https://youtube.com/watch?v=..." \
  --proxy "http://user:pass@ip:port" --verbose

```

If YouTube channel discovery ends with an HTTP 404 after yt-dlp's retries,
that source is disabled for future download runs. Re-enable it from `/sources`
after correcting its URL or when the channel becomes available again. Apply
database migrations before running this version of the downloader.

### Telegram editors

Set `TG_ADMIN_IDS` to the Telegram numeric user ID of each bot administrator
(comma separated for several admins). Apply migrations with
`PYTHONPATH=. aerich upgrade` and restart the bot. Send `/start` to the bot to
see your own ID. The administrator can use `/channels` to see internal channel
IDs, then `/addmoderator USER_ID CHANNEL_ID` to assign an editor to one channel.
Running the command again changes that editor's channel. Use
`/removemoderator USER_ID` to revoke access.

Editors send a YouTube video URL in a private chat with the bot. The bot
downloads and processes its audio using the existing CLI pipeline and queues
it for publishing. `/list` shows other pending, processed audio for the
editor's channel when the file is under 50 MB. Each entry has **Загрузить**
(queue for the bot's posting job) and **Скрыть** (deactivate). Editors cannot
manage another channel. The bot must be an administrator of each destination
channel with permission to post messages.

Editors can add a YouTube channel as a source with
`/addchannel https://www.youtube.com/@example [optional name]`. It is assigned
to their Telegram channel and picked up by the next regular download run.

### Proxy management

Open `/proxies` in the web panel to create, view, update, and delete proxy
servers. Store each proxy as a full URL, for example
`http://user:pass@ip:port`. A proxy is selected randomly from the database for
each CLI download run. If the list is empty, downloads use the direct
connection. Debug logs redact proxy passwords.

### YouTube PO tokens

YouTube media downloads use the cookie-free `tv_simply` client first. The
fallback list includes `mweb`, which uses automatically generated GVS PO tokens.
Install the Python dependencies and build the local Node.js provider:

```bash
poetry install
scripts/install-pot-provider.sh
```

Start the provider in a separate terminal before running downloads:

```bash
scripts/start-pot-provider.sh
```

The start script removes inherited proxy environment variables from the Node.js
process. yt-dlp supplies the selected download proxy with each token request;
keeping both mechanisms enabled would proxy the provider's Axios requests twice.

The application connects to `http://127.0.0.1:4416` by default. Override this
with `POT_PROVIDER_URL`. Run `podcast download --verbose` to include PO-token
provider trace information in the download log.

Downloads also use yt-dlp's Chrome impersonation through `curl-cffi`. This is
required when Googlevideo accepts the PO token but rejects yt-dlp's default
HTTP/TLS fingerprint with status 403.

If a Googlevideo media request returns 403, the downloader tries the cookie-free
clients in `YOUTUBE_FALLBACK_CLIENTS`. Set the variable to an empty value to
disable client fallbacks. The downloader checks the provider's `/ping` endpoint
before processing channels and warns if the `mweb` fallback will be unavailable.

### Run Web Interface
```bash
python web.py
# Available at http://localhost:8002
```

The panel asks for `WEB_PASSWORD` from `.env` and keeps you signed in for 30 days.
Restart `web.py` after changing the password; this also signs everyone out.

![Web Interface Example](web-1.png)

### Run Telegram Bot
```bash
python tg_bot.py
```

### Run as systemd Services
Example units for the web panel, Telegram bot, PO-token provider, and daily download, with
installation steps, are in [deploy/systemd](deploy/systemd/README.md).

## Features

### Audio Compression
Files larger than 50 MB are automatically compressed: (Telegram limit for media size for bots)
- First to 96 kbps
- If needed, to 64 kbps

### Tags and Hashtags
- Automatic extraction from titles and descriptions
- Maximum 8 hashtags per post
- Telegram formatting


### Migrations
```bash
# Create migration
PYTHONPATH=. aerich migrate --name "description"

# Apply migrations
PYTHONPATH=. aerich upgrade
```

## License

WTFPL - Do What The F*ck You Want To Public License
