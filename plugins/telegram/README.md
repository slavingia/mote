# Telegram

Talk to your mote from Telegram. Each chat is one session, and the agent keeps the session between messages.

## Set up

1. Make a bot with [@BotFather](https://t.me/BotFather) and keep its token.
2. Find your Telegram user ID (write to [@userinfobot](https://t.me/userinfobot)).
3. Load the plugin:

   ```
   cp plugins/telegram/telegram.py ~/.mote/plugins/telegram.py
   ```

   and in `~/.mote/config.json`:

   ```json
   "plugins": ["telegram"]
   ```

4. Put the two secrets in `~/.mote/plugins/telegram.env`:

   ```
   TELEGRAM_BOT_TOKEN=123456:ABC...
   TELEGRAM_ALLOWED_USERS=11111111,22222222
   ```

5. Run it, and keep it running (launchd, systemd, a terminal): `mote telegram`

## What it does

- A message from a user in `TELEGRAM_ALLOWED_USERS` is a prompt. Everybody else gets no answer. The agent has a shell
  and asks no permission, so the plugin does not start without this list.
- Each message that the agent writes in a turn arrives as it is finished, not only the last one.
- A message that you send while a turn runs goes to that turn. `/stop` ends the turn. `/new` starts a new session.
- A photo goes to the model. Any other file is saved in `plugins/telegram-files/` of the home, and the agent gets its path.
- In a group, the agent gets only the messages that name the bot or answer it, with the name of the writer before the text.
- An answer to an earlier message carries the text of that message and its writer, also when a script or a calendar
  event sent it.
- `mote telegram send <chat> <text>` writes to a chat without being asked, for a calendar event or a script. `-` in
  place of the text reads it from stdin.
- The plugin keeps its place and the session of each chat in `plugins/telegram.json`.

Only one program can read the messages of a bot. If another one polls with the same token, Telegram answers
HTTP 409 and the plugin tries again until the other one stops.
