# Recipes

Messages you can send Pocket Agent that set up something useful. Copy the **Send** text into your Telegram chat
with the bot. Change the times, apps and words to fit your phone.

Each recipe lists what it creates, what it costs, and the phone it was tested on. **Have one that works for
you?** Add it with a PR, or post it in [issue #3](https://github.com/zacky-dzacky/pocket-agent/issues/3).

**What things cost:**
- **Forward triggers are free.** When a notification matches, agentd sends it to you directly, with no
  Claude run.
- **Schedules and `agent` triggers cost one Claude Code run each time they fire.** A recipe that fires
  often adds up: 14 runs a day at $0.20 is about $2.80 a day. Your daily budget (`/budget`, default $5)
  stops runs once it's reached.
- `/status` shows today's spend. `/jobs` lists everything you've created, with ids.

**Status key:**
- ✅ tested: the prompt was sent as written and did what's described
- ⏳ untested: please try it and report back

---

## 1. Morning phone digest

**Send:**
> Every weekday at 7:00, send me a short phone digest: battery level and whether it's charging, my next
> alarm, and a one-line summary of the notifications I got overnight (group them by app, skip anything
> from Termux).

- **Creates:** schedule `0 7 * * 1-5`
- **Uses:** `termux-battery-status`, `settings get system next_alarm_formatted`, `recent_notifications`. All
  of these run without asking.
- **Cost per run:** _to measure_ · **Tested:** ⏳

## 2. Tell me when a ride or delivery driver is close

**Send:**
> When my ride app notifies me that the driver is arriving or has arrived, forward it to me.

- **Creates:** a forward trigger on the ride app's package, with `text_re` like `arriv|nearby|tiba|sampai`.
  The agent looks up the package with `recent_notifications`, so have one notification from that app on
  screen when you ask.
- **Cost:** free (forward) · **Tested:** ⏳
- **Tip:** set `cooldown_min` to 5 so status updates don't ping you over and over.

## 3. Parcel tracking without opening five apps

**Send:**
> Forward me every notification from my shopping and courier apps that says a parcel was shipped, is out for
> delivery or was delivered.

- **Creates:** one forward trigger per app, with `text_re` like
  `shipped|out for delivery|delivered|dikirim|diantar|terkirim`
- **Cost:** free · **Tested:** ⏳

## 4. Forward messages from one person, but never codes

**Send:**
> When I get a WhatsApp message from Mom, forward it to me here, unless it contains a code, OTP or password.

- **Creates:** a forward trigger on `com.whatsapp`, with `title_re` `^Mom$` and
  `text_re` `(?s)^(?!.*\b(otp|code|kode|password|pin)\b)`. This regex matches only when none of those words
  appear.
- **Cost:** free · **Tested:** ⏳
- **Why:** this is handy when the phone is at home and you're on your laptop. Telegram is a cloud
  service, so keep one-time codes out of it.

## 5. Low battery reminder

**Send:**
> Every hour from 9:00 to 22:00, check the battery. If it's below 20% and not charging, tell me. Otherwise
> reply SILENT.

- **Creates:** schedule `0 9-22 * * *`. Replying `SILENT` means nothing is sent when all is fine.
- **Cost per run:** _to measure_. That's 14 runs a day, so check `/status` after the first day.
  **Tested:** ⏳
- Android's own low-battery notification comes from System UI, which Pocket Agent ignores on purpose. That's
  why this recipe is a schedule and not a trigger.

## 6. Find my phone (at home)

**Send:**
> I can't find my phone. Turn the media volume to max and say "I'm here" out loud three times.

- **Creates:** nothing. It's a one-off task.
- **Uses:** `termux-volume` and `termux-tts-speak`. They aren't on the auto-allowed list, so you'll get
  Approve/Deny buttons, or you can turn on `/auto on`.
- **Cost:** one run · **Tested:** ⏳

## 7. What's on my screen?

**Send:**
> Take a screenshot and send it to me.

- **Creates:** nothing.
- **Uses:** `adb exec-out screencap`, then `send_photo`. Both run without asking.
- **Cost:** one run · **Tested:** ⏳
- If a blocked app (bank, wallet) is open, the agent refuses. That's on purpose.

## 8. Evening "what did I miss"

**Send:**
> Every day at 21:00, summarise today's notifications that I haven't opened, most important first, in at
> most five lines. Don't quote message text, just who and what about.

- **Creates:** schedule `0 21 * * *`
- **Cost per run:** _to measure_ · **Tested:** ⏳

## 9. Weekday weather

**Send:**
> Every weekday at 6:30, tell me today's weather for my city (rain chance, high and low) in one line.

- **Creates:** schedule `30 6 * * 1-5`. It uses web search, which runs without asking.
- **Cost per run:** _to measure_ · **Tested:** ⏳
- The first time, tell it your city, or it will ask.

---

## Writing your own

- **Repeating:** "every weekday at 7", "every hour from 9 to 22", "every Monday at 8". The agent turns these
  into a 5-field cron in local time.
- **One-shot:** "remind me tomorrow at 9 to …"
- **Only tell me if…:** end with "otherwise reply SILENT".
- **When X notifies me:** say *forward* for free delivery, or describe what to do with it for an `agent`
  trigger. Phone actions in a trigger run always ask you first.
- **Pause everything:** `/pause`, then `/resume`. Delete one with "remove automation `<id>`".
- **Off limits:** banking, payment and wallet apps are blocked, and recipes can't use them. Taps on
  Pay / Book / Checkout / Top up always ask, even in a schedule.

## Contributing a recipe

Add a section with these fields:

```
## N. Title
**Send:**
> exact message
- **Creates:** schedule `cron` / trigger (package, regex, action) / nothing
- **Cost per run:** $x.xx from /status (or free)
- **Tested:** ✅ Android NN, phone model, date
```
