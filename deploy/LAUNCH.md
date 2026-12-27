# Launch guide

Work through this in order. Steps marked **Ask** change an AWS account, so whoever is helping must get the owner's yes at that moment.

## 1. Create the bot and try it privately

- [ ] Create Gujjar Bot in the Discord Developer Portal, following the [README](../README.md). Upload its avatar and banner there.
- [ ] Add it to a private test server and run it on your own computer.
- [ ] Test with a real camera and screen share. Check `/credibility-points` after each:
  - [ ] camera only
  - [ ] screen only
  - [ ] both at once, which should count once
  - [ ] voice only, which should earn nothing
  - [ ] a channel excluded with `/credibility-channels`
  - [ ] stopping and restarting the bot while your camera is on

Stop the copy on your computer before you start the server. Two copies with one token would record separate histories.

## 2. Prepare AWS

- [ ] Turn on MFA for the root login, create a limited login, and use that one from here on.
- [ ] **Ask:** create a Lightsail server with Ubuntu 24.04 in Mumbai (`ap-south-1`), plan `micro_3_1` (1 GB, $7 a month). In its firewall, allow SSH only.
- [ ] **Ask:** create a budget alert, and set a reminder a few weeks before any AWS credits run out.

## 3. Install

- [ ] In Lightsail, open the server's browser terminal and run:

  ```
  git clone https://github.com/adeelmalikdev/gujjar-bot.git
  cd gujjar-bot
  sudo bash deploy/install.sh
  ```

- [ ] Paste the token when it asks. Never send the token in a chat.

## 4. Go live

- [ ] Tell members what is recorded: IDs, display names, voice channels and session times, never video.
- [ ] Add the bot to the study server, then exclude the channels that aren't for studying with `/credibility-channels`. All-time points start from this day.

## Update to v2

Version 2 adds focus rooms, texting penalties, the Present button and image leaderboards. **Ask** before step 1 and step 5, because they change the running bot and the study server.

1. [ ] Merge the pull request, then run the update command below on the server. It backs up the points first.
2. [ ] In the private test server, open the bot's role and switch on **Attach Files**, **Connect** and **Move Members**.
3. [ ] Set up two focus rooms there with short, different times, such as 2 minutes of focus and 1 of break. With two accounts, check that:
   - [ ] joining an empty room starts focus, and joining late doesn't change the timer
   - [ ] the first message in focus warns, the second costs points, and one in a break is free
   - [ ] someone who never presses Present is warned after 2 rounds and removed after 3
   - [ ] each room keeps its own times and penalty
   - [ ] both leaderboards show as images with every button, including a name in Urdu
   - [ ] restarting the bot during a round (`sudo systemctl restart gujjarbot`) keeps the timer, and points stay the same
4. [ ] Tell members about penalties, the Present button and what's recorded.
5. [ ] In the study server, switch on the same permissions and set up the rooms with `/focus-room`.

## Looking after it

| To | Run on the server |
|---|---|
| See the log | `sudo journalctl -u gujjarbot -f` |
| Update the bot by hand | `cd ~/gujjar-bot && git pull && sudo bash deploy/install.sh` |
| See the automatic updates | `sudo journalctl -u gujjarbot-update` |
| Turn automatic updates off | `sudo systemctl disable --now gujjarbot-update.timer` |
| Change the token | `sudo rm /opt/gujjarbot/.env`, then run `install.sh` again |
| See the backups | `sudo ls /var/lib/gujjarbot/backups` |

The points live in `/var/lib/gujjarbot/credibility.db`. A copy is made every day and the newest 7 are kept, on the same server.

To go back to a backup:

```
sudo systemctl stop gujjarbot
sudo -u gujjarbot cp /var/lib/gujjarbot/backups/credibility-YYYY-MM-DD.db /var/lib/gujjarbot/credibility.db
sudo systemctl start gujjarbot
```

## Automatic updates

After `install.sh` has run once with this feature in it, the server checks the `main` branch on GitHub every minute and installs anything new. **Merging to `main` changes the running bot, in every Discord server it's in.** Try risky changes with a separate test bot first.

- The bot is offline for a few seconds during an update. Changes to documents or tests alone don't restart it.
- If the new version crashes in its first half minute, the server goes back to the version before it and waits for the next merge. It can't notice a bug that doesn't crash the bot.
- If the install fails before the bot is touched, such as when a download fails, it tries again after an hour.
- Running `install.sh` by hand turns automatic updates back on.

The server fetches the public code itself, so GitHub holds no key to it and no port is opened. But code on `main` runs on the server with full rights, so protect the GitHub account with two-factor login and be careful who can push to `main`.
