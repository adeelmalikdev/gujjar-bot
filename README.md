# Gujjar Bot

A Discord bot for study servers. It gives 1 point for every hour with your camera or screen share on, runs pomodoro timers in voice channels, and ranks the server by day, week, month and all time. Both on at once still counts as one hour. Voice only earns no points.

*Cam on, parhai on.*

## Commands

| Command | Who | What it does |
|---|---|---|
| `/credibility-points` | Everyone | The leaderboard as an image, with buttons for each period |
| `/credibility-points member` | Everyone | One person's points for all four periods |
| `/focus-time` | Everyone | The leaderboard for time in focus rooms, camera or not |
| `/focus-time member` | Everyone | One person's focus time for all four periods |
| `/focus-room` | Manage Server | Set up a focus room, change it, remove it, or list them |
| `/credibility-channels` | Manage Server | Exclude a voice channel, count it again, or list the excluded ones |

Periods follow Pakistan time. Days start at midnight, weeks on Monday and months on the 1st. Excluding a channel also hides its past hours, and counting it again brings them back.

## Focus rooms

`/focus-room` turns a voice channel into a pomodoro room with its own focus time, break time, texting penalty and presence limit. The timer starts when the first person joins and stops a minute after the last one leaves.

- **Texting:** the first message in the room's chat during focus is a warning, once a day in each room. After that, every message costs points: 0.1 unless an admin changes it. Nobody goes below zero, and breaks are free.
- **Present button:** everyone in the room presses it once in each focus round. After too many missed rounds in a row, 3 unless changed, the bot removes them from the channel. They get a warning one round before, and can rejoin straight away. Late joiners are safe until the next round.
- **Focus time** counts focus rounds only, not breaks.

## What it stores

- Member IDs, display names, voice channel IDs, and when each camera, screen or voice session started and ended
- Which channels are focus rooms, and when each round ran
- Texting warnings and penalties: who, in which channel, when and how many points
- How many focus rounds in a row each person has missed

It never sees or stores video or audio. It's told when someone posts in a channel it can see, but it never reads, logs or stores what they wrote.

## Create the bot in Discord

1. Open the [Developer Portal](https://discord.com/developers/applications) and create an application called **Gujjar Bot**.
2. On the **Bot** page, choose **Reset Token** and copy the token. Treat it like a password: it goes in `.env` and nowhere else.
3. Leave all three privileged intents off. The bot doesn't need them.
4. On the **OAuth2** page, under the URL generator, tick the scopes `bot` and `applications.commands`, then the permissions **View Channels**, **Send Messages**, **Embed Links**, **Attach Files**, **Connect** and **Move Members**.
5. Open the generated link and add the bot to your server.

The bot sees only the voice channels it can view, so give it access to any private study channel. It needs **Attach Files** for the leaderboard images and **Move Members** to remove people who miss too many focus rounds. Without them it sends text boards and only warns. It never joins voice itself.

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
