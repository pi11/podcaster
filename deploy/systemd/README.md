# Running Podcaster with systemd

| Unit | Runs | Port |
| --- | --- | --- |
| `podcaster-web.service` | `web.py`, the web panel | 8002 |
| `podcaster-bot.service` | `tg_bot.py`, the Telegram bot | none |
| `podcaster-pot-provider.service` | `scripts/start-pot-provider.sh`, YouTube PO tokens | 4416 |
| `podcaster-daily.timer` | `scripts/daily.sh` once a day, via `podcaster-daily.service` | none |

The examples assume the project is in `/data2/podcaster`, its virtualenv is in
`/data2/podcaster/.venv`, and the services run as the user `podcaster`.

## 1. Prepare the project

You need Python 3.12+, PostgreSQL, ffmpeg, git, and Node.js 22+ with npm.
Node must be installed system-wide (for example `/usr/bin/node`): the services
do not see an nvm installation in someone's home directory.

Create the service user and give it the project, which it needs to write to for
logs and media:

```bash
sudo useradd --system --home-dir /data2/podcaster --shell /usr/sbin/nologin podcaster
sudo git clone https://github.com/pi11/podcaster.git /data2/podcaster  # skip if already there
sudo chown -R podcaster:podcaster /data2/podcaster
```

If `MEDIA_DIR` points outside the project, the `podcaster` user must be able to
write there too.

Install the dependencies and the PO-token provider:

```bash
cd /data2/podcaster
sudo -u podcaster python3 -m venv .venv
sudo -u podcaster .venv/bin/pip install -r requirements.txt
sudo -u podcaster -H scripts/install-pot-provider.sh
```

Create `/data2/podcaster/.env` (see the main README for its settings) and
`app/config.py`. Git ignores both, so a fresh clone has neither. `WEB_PASSWORD` is required by the
web panel and `TG_TOKEN` by the bot. Then restrict `.env` and apply migrations:

```bash
sudo cp app/config.example.py app/config.py  # skip if it already exists
sudo chown podcaster:podcaster .env app/config.py
sudo chmod 600 .env
sudo -u podcaster env PYTHONPATH=. .venv/bin/aerich upgrade
```

If the server cannot reach Telegram directly, set `BOT_PROXY` in `.env`, for
example `BOT_PROXY=socks5://127.0.0.1:10808`.

## 2. Install the services

```bash
sudo cp deploy/systemd/*.service deploy/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now podcaster-pot-provider podcaster-web podcaster-bot podcaster-daily.timer
```

For a different path, replace it while copying:

```bash
for unit in deploy/systemd/*.service deploy/systemd/*.timer; do
  sed 's#/data2/podcaster#/opt/podcaster#g' "$unit" |
    sudo tee "/etc/systemd/system/$(basename "$unit")" >/dev/null
done
```

To use another user, virtualenv, or port, run
`sudo systemctl edit --full podcaster-web` (or the relevant unit).

## 3. Check them

```bash
systemctl status podcaster-pot-provider podcaster-web podcaster-bot
curl http://127.0.0.1:4416/ping
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8002/login  # 200
journalctl -u podcaster-bot -f
```

Port 4416 has no authentication and the provider listens on all interfaces, so
block it from outside with your firewall. If a reverse proxy on the same machine
serves the panel, set `HOST=127.0.0.1` in `podcaster-web.service`.

## Daily download

The timer downloads new episodes from all active sources and processes them
every day at about 04:00 server time. Change `OnCalendar` in
`podcaster-daily.timer` to use another time. Remove any old cron entry for
`daily.sh` so it does not run twice.

```bash
systemctl list-timers podcaster-daily.timer           # next run
sudo systemctl start --no-block podcaster-daily       # run now
journalctl -u podcaster-daily -f                      # follow the log
```

## Updating

```bash
cd /data2/podcaster
sudo -u podcaster git pull
sudo -u podcaster .venv/bin/pip install -r requirements.txt
sudo -u podcaster env PYTHONPATH=. .venv/bin/aerich upgrade
sudo systemctl restart podcaster-web podcaster-bot
```

After changing `.env`, restart the web and bot services. After changing a unit
file, copy it again and run `sudo systemctl daemon-reload` before restarting.

## Troubleshooting

- **Web service keeps restarting:** check that `WEB_PASSWORD` is set in `.env`.
- **Bot is `inactive (dead)` right after starting:** `TG_TOKEN` is missing.
- **`node: not found`:** add node's directory to `PATH` in the provider unit.
- **`Permission denied` on a log file:** it was created by another user; run the
  `chown -R` command from step 1 again.
