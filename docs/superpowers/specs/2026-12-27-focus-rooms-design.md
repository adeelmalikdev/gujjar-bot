# Gujjar Bot v2: focus rooms, penalties, presence checks and image leaderboards

Status: waiting for approval. Nothing here is built yet.

Lines marked **(proposed)** are our calls, not something the owner asked for. Everything else in Goals and Rules came from the owner.

## Why

Points should mean focused study, not just a camera being on. Today someone can keep a camera on and chat all session without losing anything. This is our reading of the request, so correct it if it's wrong.

## Goals

1. Turn any voice channel into a pomodoro room, set up channel by channel with its own focus time, break time, penalty and presence limit.
2. Start the timer by itself when the first person joins.
3. Take credibility points from people who text in the room's chat during focus.
4. Ask people to mark themselves present in each focus round. Warn those who don't, then remove them from the voice channel.
5. Rank members by time spent in focus rooms, with or without a camera.
6. Show both leaderboards as images, in the style of LionBot's, for today, this week, this month and all time.

## Not in this version

- LionBot's coins, shop, ranks, to-do lists, reminders, booked sessions, private rooms and moderation. The owner wants LionBot's features in v2. We propose planning each one after this works, with LionBot staying in the server until then. **(proposed)**
- Penalties for texting in other channels. **(proposed)**
- A command to forgive a penalty. **(proposed)**
- Sounds, or the bot joining voice. **(proposed)**

It would be a failure if the bot ever read or stored what people write, if someone lost points outside focus time, or if existing points history was lost.

## Rules

### Rooms

An admin sets up each voice channel separately with `/focus-room`:

| Setting | Allowed | Default |
|---|---|---|
| Focus minutes | 1 to 180 | none, must be given |
| Break minutes | 1 to 60 | none, must be given |
| Penalty per message | 0 to 1 point, in steps of 0.1 | 0.1 |

- The presence limit is how many focus rounds in a row someone can miss before they're removed. It can be 2 to 10, or 0 to turn the check off, and starts at 3. **(proposed; 3 and "0 is off" match LionBot)**
- A penalty of 0 turns penalties and texting warnings off for that room. **(proposed)**
- Setting a room again changes it. New times apply from the next round, and a new penalty applies at once. **(proposed)**
- Removing a room stops its timer. Focus time and penalties already recorded stay. **(proposed)**
- Stage channels and the AFK channel can't be focus rooms. **(proposed)**

### Timer

- The first person to join an empty room starts a focus round at that moment. Bots don't count as people.
- Focus and break alternate until the room is empty. Late joiners join the round in progress. **(proposed)**
- The timer stops when the room has been empty for 60 seconds, so a dropped connection doesn't restart everyone's round. The next person to join after that starts a new focus round. **(proposed)**
- Setting up a room that already has people in it starts focus at once. **(proposed)**
- At each change the bot posts in the room's own chat, mentions the people in the room, and shows when the round ends as a Discord countdown. It deletes its previous round message, so the chat stays short. **(proposed)**

```
Focus until 5:25 PM (in 25 minutes). @Ayesha @Bilal
No texting: each message costs 0.1 points after one warning.
[ Present ]
```

### Presence check

[LionBot's guide](https://www.lionbot.org/guides/pomodoro-bot-discord) describes its version like this: each focus message has a Present button that members press to show they're active, and someone who misses too many cycles is removed from voice. The default is 3 missed cycles, and 0 turns removal off. The guide doesn't describe the warning, how misses reset, or what happens on rejoining, so those rules below are ours. We copy the behaviour, not LionBot's code.

- Every focus message has a **Present** button. People in the room can press it at any time during the round, and only they can see the reply. Pressing it isn't texting, so it's free.
- Everyone in the room has to press it once per focus round, even with a camera on. Breaks don't need it. **(proposed)**
- A round counts as missed only if the person was in the room for all of it and didn't press. Late joiners are safe until the next round. **(proposed)**
- Pressing Present clears the person's missed rounds. So does being removed, or the room's timer stopping. Leaving and coming back doesn't. **(proposed)**
- The person gets a warning when one more miss would remove them. With a limit of 3, they're warned after the second missed round and removed at the end of the third. The warning mentions them in the room's chat when the break starts, and the next focus message repeats it. **(proposed)**
- A removed person can rejoin straight away and keeps their points and focus time. **(proposed)**
- If the bot was offline for any part of a round, nobody is marked as missing it. Missed rounds are saved, so a restart doesn't clear them. **(proposed)**

### Texting warnings and penalties

- The first message during focus gets a warning. After that, every message costs the room's penalty. It adds up until the person has zero points.
- Each person gets one warning a day in each room. The day starts at midnight Pakistan time. **(proposed)**
- Every message costs the same amount. The cost of one message doesn't grow. **(proposed)**
- "Zero" means all-time points. A person who has fewer points left than the penalty loses only what's left. At zero, nothing more is taken and nothing is owed later. **(proposed)**
- Anyone who posts in the room's chat during focus is included, even if they aren't in voice. Otherwise leaving voice to text would be free. Admins are included too. **(proposed)**
- Messages from bots, webhooks and Discord itself don't count. Neither do reactions, edits, button presses or slash commands. Deleting a message doesn't undo its penalty. **(proposed)**
- What decides is the time Discord gives the message, compared with the round it fell in. A message sent during a break is always free. **(proposed)**
- The warning stays in the chat. A penalty notice says what was lost and what's left, and disappears after 30 seconds. Each person has at most one notice showing, updated if they keep texting. **(proposed)**

### Points

- Earning doesn't change: 1 point per hour with camera or screen share on, including during breaks and in rooms without a timer. **(proposed for breaks)**
- A period shows points earned in it minus penalties given in it, never below 0. All time works the same way. The ranking uses this result. **(proposed)**
- A penalty stays if its channel stops being a focus room. **(proposed)**
- A room excluded from credibility points gives no warnings or penalties. Excluding a room later hides its past penalties along with its past points, and counting it again brings both back. **(proposed)**
- If an admin excludes a different channel where someone earned most of their points, their penalties can outweigh what's left. They show 0 until new study time makes up the difference. This is the one exception to "nothing is owed". **(proposed)**

Example: Zainab earns 4.9 points this week and sends 9 messages during focus on one day in one room. The first is a warning and the other 8 cost 0.8, so the board shows 4.1.

### Focus time

- Focus time is time spent in a focus room while a focus round is running. Camera and screen share don't matter.
- Breaks don't count. **(proposed)**
- Rooms excluded from credibility points still count for focus time. **(proposed)**
- It starts from the day a room is set up. Time in a channel before then isn't added. **(proposed)**

## Commands

| Command | Who | What it does |
|---|---|---|
| `/focus-room` | Manage Server | Set up a room, remove one, or list them. Takes the action, channel, focus minutes, break minutes, penalty and presence limit |
| `/focus-time` | Everyone | The focus time leaderboard as an image, with buttons for today, this week, this month and all time |
| `/focus-time member` | Everyone | One person's focus time for all four periods, as text |
| `/credibility-points` | Everyone | As now with the same four buttons, but as an image and with penalties taken off |
| `/credibility-points member` | Everyone | As now, as text, with a penalties column |
| `/credibility-channels` | Manage Server | No change |

## Leaderboard images

The look follows the two mockups sent with this design: dark aubergine background, stripes in the corner, a podium for the top three, then ranks 4 to 10.

- The bottom band shows the person who ran the command, whatever their rank. If they have nothing yet, it says so.
- The credibility board shows points, and penalties for ranks 4 to 10. Camera and screen hours move to the member view to keep the image readable.
- It uses Discord profile photos. If one can't be loaded, it shows the first letter of the name on a brand colour.
- Names are cut to fit. Urdu names must join up and read right to left. An emoji that can't be drawn is left out.
- With fewer than three people, only the filled podium places show. With nobody, the bot sends the short text it sends today.
- If the image can't be made or sent, the bot sends the text board it uses today. That includes when it lacks permission to attach files.

## Reliability

- **Restarts:** a running timer is saved. If the bot returns within 5 minutes and someone is still in the room, the timer carries on as if it had never stopped. Otherwise it starts a new focus round. **(proposed)**
- **Time the bot didn't see:** it never adds focus time, as with points today.
- **Messages the bot didn't see:** they never cost points. If Discord delivers one late, the time it was sent decides.
- **A lost message or a failed notice:** the penalty still stands, and the timer keeps going.
- **Existing data:** the database only gains new tables. Current points history is kept, and a backup is made before the update.

## Discord access

- The bot also needs to be told when messages are posted. This isn't one of Discord's three restricted settings, and those stay off. Discord then leaves out the text of ordinary messages. It does include the text when a message mentions the bot or replies to it, so the bot must never log or store message text.
- It needs two more permissions, which an admin can switch on in the bot's role. **Attach Files** is for the images, and until it's on the text board is used. **Move Members** is for removing people from voice, and until it's on the bot only warns.
- In each focus room it needs View Channel, Connect and Send Messages. `/focus-room` checks these and says what's missing. The bot never joins voice.

## Privacy

New things stored: which channels are focus rooms, when rounds ran, and for each warning, penalty or missed round the member, channel, time and amount. Members should be told before this is switched on, and the README lists it.

## Ways to build it

| Approach | For | Against |
|---|---|---|
| **Add to Gujjar Bot** (chosen for this plan) | One bot, one server, the same monthly cost. The timer and the points are in one place, and it already tracks who is in voice | Every update restarts the bot for a few seconds |
| A second pomodoro bot | The leaderboard keeps running if the timer breaks | Two bots to add and update, sharing one set of points |
| Our own copy of LionBot | Its other features sooner | Its makers don't support self-hosting, it's a much bigger system, and penalties would still need building |

The owner hasn't confirmed this choice yet. Approving this design confirms it.

For images, we draw them in Python with Pillow. It runs inside the bot, and its current release can shape Urdu text. Rendering a web page in a browser was the alternative, but that needs too much memory for a 1 GB server.

## Notes for the builder

- Keep the current shape: one process, one SQLite file, small modules, and time passed in as an argument so rules are tested without Discord.
- Store penalties in seconds of study (0.1 points is 360 seconds). Points are already exact seconds, so nothing rounds.
- Store each focus round with its room, start and end, and move the end forward with the existing one-minute save. Focus time is then the overlap between those rounds and the voice time already recorded for that channel.
- Draw images away from the main loop and answer the command first, because Discord waits only 3 seconds.
- Bundle the two brand fonts, Lalezar and Hanken Grotesk, and one Urdu font, with their licences.
- Left to the builder: table layout, module names, image size, photo caching and exact wording.

## Done when

1. Two rooms with different times and penalties run side by side without affecting each other.
2. Joining an empty room starts focus, and a late joiner doesn't change the timer.
3. The first message in focus warns, the next costs 0.1, and a message in a break costs nothing.
4. A person with 0.05 points left goes to 0 and stays there however much they text.
5. An hour in a room set to 25 and 5 gives 50 minutes of focus time, with no camera.
6. Both boards match the mockups, with an Urdu name and a missing profile photo.
7. Restarting the bot mid-round keeps the timer, and existing points don't change.
8. With a limit of 3, someone who never presses Present is warned after the second round and removed at the end of the third. Someone who presses it in the second round isn't.
9. All of it is tried in the private test server with real accounts before the study server.
