# Messages when something goes wrong

A dashboard only helps while you look at it. So when something breaks, a message is sent to Telegram. For now it goes to a
stand-in on this machine, which shows what your phone would show.

1. [Try it on this machine](#1-try-it-on-this-machine)
2. [What you hear about](#2-what-you-hear-about)
3. [How it works](#3-how-it-works)
4. [Get them on your phone](#4-get-them-on-your-phone), when you are ready

## 1. Try it on this machine

```sh
make stack-up
make metrics-up      # also starts what sends the messages
make message-test
```

Open <http://localhost:8081>. Within seconds, the test message appears, and a minute or two later "Solved".

Now a real problem. Stop both API containers:

```sh
docker stop $(docker compose -f deploy/compose.yaml ps -q api)
```

After about a minute and a half:

```text
🔴 The API is down: no container answers.
Run: make stack-up. If you stopped it on purpose, also run: make metrics-down
```

Bring it back with `make stack-up`, and wait for "Solved".

## 2. What you hear about

| Alert | Means | Phone |
| --- | --- | --- |
| `ServiceIsDown` | No API container answers for a minute | Rings |
| `…BudgetBurnsFast` | Many requests fail, or are slow, right now | Rings |
| `…BudgetBurnsSlowly` | The same, but slower | Silent |
| `BackupIsLate` | No new backup for an hour longer than planned | Silent |
| `BackupCopyNotSent` | The first backup of a day has no [copy elsewhere](offsite-backups.md) after an hour | Silent |
| `BackupsAreNotWatched` | The program that checks the backups is gone | Silent |
| `ClicksAreNotStored`, `ClickQueueGrows` | Visits are not being counted | Silent |

Each message says what is wrong and what to do. **If you cannot do anything about it, it should not be a message.** An
alarm that is ignored ten times is also ignored the eleventh time.

- **Ringing or silent:** a silent message waits in Telegram until you look. Nobody has to get up for a late backup.
- **Not again and again:** ringing ones repeat every hour while the problem lasts, silent ones once a day.
- **One message for one problem:** the slow alert keeps quiet while the fast one about the same thing is firing.
- **Not too soon:** backups get ten minutes of patience, because a laptop that just woke up needs to catch up first.

## 3. How it works

```text
backup-watch ─┐
API, worker ──┴─>  Prometheus  ──>  Alertmanager  ──>  Telegram
   numbers          is it bad?        who, how often?     (or the stand-in)
```

| Part | Where |
| --- | --- |
| What is bad, and the text | `observability/rules.yaml` |
| Who hears it, and how often | `observability/alertmanager.yaml` |
| The age of the backups | `deploy/backup_metrics.py` |
| The stand-in | `observability/telegram_stand_in.py` |

**The backups are checked by a separate program.** A backup that has stopped cannot report that it has stopped. The general
idea: watch for the thing that *should* happen, and not only for errors.

**The stand-in is strict.** It refuses what Telegram refuses, such as a token in the wrong form, a message that is too long,
or broken formatting. A stand-in that accepts everything would hide mistakes until the real one finds them.

To add an alert, put it in `rules.yaml` with a `severity` of `now` or `today`, a `summary` and an `action`. Add a case to
`rules.test.yaml`, and run `make slo-test`. Then `docker compose -f observability/compose.yaml restart prometheus`.

## 4. Get them on your phone

**We have not tried this part with the real Telegram yet**, so `make message-test` at the end is what proves it.

1. In Telegram, open a chat with **@BotFather** and send `/newbot`. Choose a name, and a username that ends in `bot`. It
   answers with a token, like `123456789:AAF…`. Whoever has it can write as your bot, so keep it secret.
2. Open a chat with your new bot and send it any message. Bots cannot write to you first.
3. Create the settings, readable only by you, and put the token after `TELEGRAM_BOT_TOKEN=`:

   ```sh
   install -m 600 observability/.env.example observability/.env
   nano observability/.env
   ```

4. Ask Telegram who wrote to the bot. This reads the token from the file, so it does not end up in your shell's history:

   ```sh
   (. observability/.env; curl -s "$TELEGRAM_API_URL/bot$TELEGRAM_BOT_TOKEN/getUpdates")
   ```

   Look for `"chat":{"id":123456789`, and put that number after `TELEGRAM_CHAT_ID=`. An empty `"result":[]` means that the
   bot has no message yet: repeat step 2.

5. Start it, and try:

   ```sh
   make metrics-up
   make message-test
   ```

If it is refused, `make message-log` says why: `Unauthorized` is a wrong token, and `chat not found` a wrong number.

**To go back to the stand-in,** delete `observability/.env` and run `make metrics-up`.

**What Telegram gets to see:** only the texts in `rules.yaml` with their numbers, and never anything about visitors, links or
users. Git ignores `observability/.env`.

## Not solved yet

- **If this machine is off or offline, nobody sends anything.** Silence then looks like "all is well". The usual answer is a
  service elsewhere that expects a sign of life every few minutes, and warns when it stops.
- **The proxy is not checked.** We ask the API directly, so a broken proxy is not noticed.
- **It needs `make metrics-up`.** Without it, no messages.
