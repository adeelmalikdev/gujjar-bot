# Gujjar Bot

A Discord bot that gives 1 point for every hour with your camera or screen share on, and ranks the server by day, week, month and all time. Both on at once still counts as one hour. Voice only earns nothing.

*Cam on, parhai on.*

## Commands

| Command | Who | What it does |
|---|---|---|
| `/credibility-points` | Everyone | The leaderboard, with buttons for each period |
| `/credibility-points member` | Everyone | One person's points for all four periods |
| `/credibility-channels` | Manage Server | Exclude a voice channel, count it again, or list the excluded ones |

Periods follow Pakistan time. Days start at midnight, weeks on Monday and months on the 1st. Excluding a channel also hides its past hours, and counting it again brings them back.

## What it stores

Member IDs, display names, voice channel IDs, and when each camera, screen or voice session started and ended. It never sees or stores video or audio.

## Create the bot in Discord

1. Open the [Developer Portal](https://discord.com/developers/applications) and create an application called **Gujjar Bot**.
2. On the **Bot** page, choose **Reset Token** and copy the token. Treat it like a password: it goes in `.env` and nowhere else.
3. Leave all three privileged intents off. The bot doesn't need them.
4. On the **OAuth2** page, under the URL generator, tick the scopes `bot` and `applications.commands`, then the permissions **View Channels**, **Send Messages** and **Embed Links**.
5. Open the generated link and add the bot to your server.

The bot sees only the voice channels it can view, so give it access to any private study channel.

## Run it

Needs Python 3.11 or later.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # then put your token after DISCORD_TOKEN=
.venv/bin/python -m gujjarbot
```

Stop it with Ctrl+C, which saves first. To run it all day on a server, follow [deploy/LAUNCH.md](deploy/LAUNCH.md).

## Run the tests

```
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```
