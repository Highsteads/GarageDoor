# Garage Door for Indigo

**One Indigo device that knows where your garage door is, and tells you when it has been left open.**

**Version:** 1.14.0 | **Author:** CliveS & Claude | **Needs:** Indigo 2025.2 or later

**[Read the full guide](https://highsteads.github.io/GarageDoor/)** — setting up, what everything means, and what to do when something goes wrong.

---

## What it does

This plugin gives [Indigo](https://www.indigodomo.com) one device for your garage door. It uses the contact sensors and relay you already have in Indigo, so there is no account, no internet service and nothing else to install.

- **Knows where the door is** — closed, opening, open, closing, stuck part-way or unknown — from a contact sensor at each end of its travel, or from one sensor if that is all your door has (see below). Anything else in Indigo that wants to know can ask this one device.
- **Raises the alarm when the door is left open,** after 15 minutes to start with, and marks it urgent when nobody is home, when it is dark, when the door is stuck or when it has been open for 45 minutes. It repeats until the door is shut.
- **Runs your triggers** when the door opens, closes, starts opening or closing, is left open, is still open, is stuck, or its sensors disagree, so you choose what happens — a notification, a light, anything else. The plugin sends no notifications of its own, so unless a trigger listens for **Left Open** or **Still Open**, a door left open shows only as a warning in the Event Log.
- **Opens, closes and toggles the door** from actions, control pages, schedules and triggers, by pressing the opener's relay for one second. A second press within five seconds is ignored.
- **Can warn before it closes the door.** Name an action group (a sounder or a lamp) and a wait in seconds, and a close from a phone, a script or a trigger runs the group, waits, and only then presses the button, unless the door has changed in the meantime. Off until you set it.
- **Switches the garage light** on when the door opens and it is dark, and off when it closes.
- **Colours a lamp in the house** blue while the door moves and red while it is open, and puts it back as the house had it when the door closes.
- **Keeps a variable up to date for HomeKit,** with on meaning closed to start with, as the HomeKitLink-Siri plugin expects.
- **Starts in Shadow Mode,** watching and reporting but never pressing the relay or switching a light, until you are ready to hand it the controls.

I wrote it because six different scripts and pages in my Indigo system each worked out for themselves whether the garage was open, and they did not all agree on how.

## What it works with

| You need | For |
|---|---|
| **Two contact sensors** on the door, one at the bottom of its travel and one at the top, each with a **contact** state in Indigo. Or **one** contact at the closed end, or **one tilt sensor** on the door | Knowing where the door is |
| **The relay that works your opener,** as an Indigo device | Opening and closing the door |
| A presence sensor, the garage light and a light-level sensor (optional) | The garage light |
| A colour lamp, a second lamp and a reference lamp (optional) | Showing the door in the house |
| Indigo variables that are true when nobody is home and when it is dark (optional) | Making the alarm urgent |

## What has been proven

| Part | Status |
|---|---|
| Two contacts and a relay, the alarm, the light, the lamps, the HomeKit variable | Proven here, on the author's own door |
| One contact at the closed end | Built from the documents, not yet proven |
| One tilt sensor on the door | Built from the documents, not yet proven |
| The pre-close warning (an action group, then a wait) | Built from the documents, not yet proven |

With one sensor the door reads **Closed** from the sensor and **Open** from a travel time you set, so it can tell you it is open but cannot see a door that stops part-way: that reads **Open**, and the left-open alarm is what catches it. The **Position source** state says whether a reading was seen (**sensors** or **sensor**) or worked out (**timer**). If you try one of these, a report on the [issues page](https://github.com/Highsteads/GarageDoor/issues) saying whether it worked is welcome. The plugin logs one line, once a run, asking for that.

## Installing

1. Go to the [Releases page](https://github.com/Highsteads/GarageDoor/releases/latest) and download `GarageDoor.indigoPlugin.zip`
2. Unzip the downloaded file — you will get `GarageDoor.indigoPlugin`
3. Double-click `GarageDoor.indigoPlugin` — Indigo will install it automatically

## Setting it up

1. Leave **Shadow Mode** ticked in **Plugins → Garage Door → Configure** for the first few days, so your present set-up keeps working the door while you watch the plugin follow it.
2. Create a **New Device**, choose **Garage Door**, and pick the bottom and top contact sensors and the door relay. Add the alarm variables, light, lamps and HomeKit variable if you want them.
3. Choose **Plugins → Garage Door → Test Garage Door Setup**, and check nothing in the Event Log says **FAIL**.
4. Open and close the door, and check the device follows it. When you are happy, point your buttons and notifications at the plugin and untick **Shadow Mode**.

The [full guide](https://highsteads.github.io/GarageDoor/) goes through each step, explains every setting, and covers what to do if something does not work.

## What's new

**v1.14.0** — Two new choices. A door can now have **one** sensor instead of two: a contact at the closed end, or a tilt sensor on the door. It reads Closed from the sensor and Open once it has been off the closed end for the travel time you give, and a new **Position source** state says which readings were seen and which were worked out. And a close can now give a warning first: pick an action group (a sounder or a lamp) and a wait, and a remote close runs the group, waits, and presses the button only if the door is still open. The close action comes straight back, so nothing else is held up while it waits. Both are off until you set them, so a door that is working now carries on exactly as before. Both are built from the documents and not yet proven on a real door.

**v1.13.4** — Last travel time no longer counts the time a door sat stuck. A door that jammed and then closed an hour later used to record that hour as its travel time. It now keeps the previous figure, so the number still means one full trip.

**v1.13.3** — A small safety fix to the door's bookkeeping. If the plugin hit a fault part-way through noticing the door open, the Door Opened trigger could run while the door's state still read closed. The state is now saved first, so the two always agree.

**v1.13.2** — A contact sensor with no contact state, or one not heard from for 17 hours, is now reported, and a light-level or presence sensor that is switched off, offline or whose plugin has stopped is warned about instead of quietly keeping the light off. An optional device can now be set back to none. Last travel time only counts a full trip, a fault that repeats is logged once with its detail instead of every second, and the alarm's Event Log line reads as proper sentences. The signal lamp no longer stays blue after an outage that outlived a restart, a start while the door is moving no longer leaves the garage light off, and with the repeat at 0 a stuck door still runs Still Open once. Is open is now labelled Is fully open: use Door state for a door part-way, stuck or unknown.

**v1.13.1** — A sensor dropping out on a door that has not moved no longer counts as the door moving, so there is no false Door Closed when it comes back, the garage light is left alone, and a shut door waits the first alert time before the alarm counts it. A sensor whose own plugin has stopped no longer counts either. Open and Close will not press a door stuck part-way, a door whose sensors' plugin is stopped, or one still waiting to move from a press a few seconds before. A stuck door runs Door Stuck without Still Open as well. Starting the plugin no longer switches off a garage light put on by hand, the door's settings are checked when you save them, and the Event Log says so if the door relay reads on at start (nothing is sent to it).

**v1.13** — Starting the plugin, or Indigo, no longer changes the hall and conservatory lamps. The lamps now change only when the door does. Before, every start set them as if the door had just shut, which could switch them off, and logged two errors if the plugin started before the lamps' own plugin.

**v1.12** — Open and Close no longer press the button again when the door is already heading that way, which used to stop or reverse it. The HomeKit variable now shows the door as open when its position is unknown or it is stuck, instead of carrying on saying closed, and a failed update is tried again. A press now counts for the five-second repeat guard even if releasing the relay fails. A missing or unreadable Away or Dark variable is now reported in the Event Log instead of being quietly taken as false. If a press does not move the door within 15 seconds, the Event Log says so and a new **Did Not Move When Pressed** trigger runs.

**v1.11.1** — Saving the settings now names the mode you just chose, not the one you left. Turning Shadow Mode off also sets the hall and conservatory lamps to suit the door as it is now, instead of waiting for the door to move, and leaves any lamp that is already right alone.

**v1.11** — A contact sensor that is switched off, in error or offline no longer counts, so the door shows Unknown and names the sensor instead of saying closed on a stale reading. Open and Close will not guess while the door is Unknown. A restart carries on the left-open count instead of starting it again, and the garage light is tried again if a command fails.

**v1.10** — The Door state now reads opening or closing while the door travels, so every trigger, script and dashboard knows which way it is going. Two new events fire when it starts opening and when it starts closing.

**v1.9** — The door now says which way it is travelling. A new Direction of travel state reads opening or closing while the door is between its two ends, worked out from the end it was last seen at, and the Event Log says "opening" or "closing" instead of "moving". A page opened part-way through a trip can show the right word at once.

**v1.8** — Pulse length, the repeat-press window and the logging level now do what they say, and the garage light comes on without a light-level sensor, going by your "Dark" variable instead. Test Garage Door Setup now checks the lamps too.

Every version is listed in the [version history](https://highsteads.github.io/GarageDoor/changelog.html).

## Authors & licence

Vibed into existence by **CliveS**, who knew what he wanted, argued until he got it, and tested it on a real house. Typed at inhuman speed by **Claude** (Anthropic), who mostly did as it was told.

© 2026 CliveS · [MIT licence](LICENSE) — copy it, fork it, bend it, break it, fix it, ship it. If it breaks, you get to keep both pieces.
