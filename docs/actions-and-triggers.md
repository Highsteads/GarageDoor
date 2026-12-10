---
title: Actions and triggers
nav_order: 6
---

# Actions and triggers

## Working the door

The plugin's actions are listed under **Garage Door** when you add an action to an action group, a schedule, a trigger or a control page button. Each one asks you to pick the door, and has one optional box, a note that shows on the door device as **Last operated by** — such as "Hall button" or "Dashboard", so you can see later what opened it. On **Re-read Door State**, which never presses the relay, the note goes into the Event Log line instead. Click **OK** to save the action, even if you leave the note blank.

| Action | What it does |
|---|---|
| **Open Garage Door** | Presses the relay, unless the door is already open, in which case it writes "already open, nothing to do" to the Event Log and does nothing. It also does nothing while the door shows **Unknown**, because a press then might close a door that is really open, while it is already **Opening**, because a second press would stop or reverse it, while it shows **Moving** with no direction, while it is **Stuck** part-way, because a press could send it either way, while the plugin that owns a sensor is stopped, or while a press made less than 15 seconds ago has not yet moved the door. Open also cancels a close that is waiting out its [pre-close warning](settings.md#the-pre-close-warning). |
| **Close Garage Door** | Presses the relay, unless the door is already closed, in which case it does nothing. Like Open, it does nothing while the door shows **Unknown**, while it is already **Closing**, while it shows **Moving** with no direction or **Stuck**, while the plugin that owns a sensor is stopped, or while an earlier press has not yet moved the door. **Toggle** still presses the button if you mean to. If the door has a [pre-close warning](settings.md#the-pre-close-warning), it runs the action group and comes back at once. The plugin presses the button when the wait is up, if the door is still open. A second Close during the wait does nothing. |
| **Toggle Garage Door** | Presses the relay, whatever the door is doing. This suits a wall button. When the door is open and has a pre-close warning, the press is a close, so it gets the warning and the wait too, and does nothing if a close is already waiting. |
| **Pulse Relay (diagnostic)** | Presses the relay, whatever the door is doing, with no warning and no wait, for testing. **Last operated by** shows your note, or **action:pulse** if you left it blank. |
| **Re-read Door State** | Reads both sensors again and writes where the door is to the Event Log, with your note on the end if you typed one. It does not press the relay. |

The opener decides which way the door goes, so a press while the door is part-way does whatever your opener does with a press at that point.

Every press follows the same rules:

- **In Shadow Mode nothing is pressed.** The Event Log says the press would have happened, and how to turn Shadow Mode off.
- **A second press within five seconds is ignored,** with a warning in the Event Log, so a double tap on a button does not open the door and then close it again. That holds even if the door device is restarting at the time.
- **The relay is switched on for one second, then off.** If anything goes wrong in between, the plugin still tries to switch the relay off, so it is never left on.
- **If no relay is picked** in the door's settings, the Event Log says so and nothing happens.
- After a press, the Event Log says the relay was pulsed and why, and **Last operated by** shows the note.

## Triggers

To use one, create a new trigger, set its type to **Garage Door**, choose the event, and choose a door in **Which door**, or leave it on **- any door -**. Then add whatever you want to happen.

| Trigger | Runs when |
|---|---|
| **Garage Door Opened** | The door reaches the fully open position. |
| **Garage Door Closed** | The door reaches the fully closed position. |
| **Garage Door Started Moving** | The door leaves either end and neither sensor sees it. |
| **Garage Door Started Opening** | The door leaves the closed end. |
| **Garage Door Started Closing** | The door leaves the open end. |
| **Garage Door Left Open** | The plugin raises a level 1 alert — the door has been open for the first alert time — and again at each repeat. |
| **Garage Door Still Open (urgent)** | The plugin raises a level 2, urgent, alert, and again at each repeat. |
| **Garage Door Stuck Part-Way** | The door has been between the two ends for longer than the travel timeout. The alarm goes urgent at the same moment, but this trigger is the one that says so: **Garage Door Still Open (urgent)** waits for the next repeat if the door stays stuck. With **Repeat the alert every** at 0 there is no next repeat, so Still Open runs once alongside this one. |
| **Garage Door Did Not Move When Pressed** | The plugin pressed the button for a door that was fully open or fully closed, and 15 seconds later the door was still there. Check the opener's power, the relay and its wiring. On a one-sensor door it also runs when the button was pressed for an open door and the sensor has not seen the door arrive by the end of the travel time: the door may not have moved, or it stopped or came back up. |
| **Garage Door Sensor Fault** | Both sensors say the door is at their end, which cannot be true, or a sensor has been switched off, marked as in error or offline by its plugin, deleted, has no **contact** state, belongs to a plugin that has been stopped for three minutes, or has not been heard from for longer than **Report a contact not heard from for (hours)**. **Sensor problem** on the device says which. |

The [How it works](how-it-works.md) page explains when each alert is raised and at which level.

These triggers run in Shadow Mode as well, but not when the plugin starts up, because nothing has happened then.

For example, you could have **Garage Door Left Open** send a quiet notification to your phone, and **Garage Door Still Open (urgent)** send one that makes a noise. If you have a trigger on **Still Open (urgent)**, give it a companion on **Garage Door Stuck Part-Way**, because a stuck door runs Stuck first and Still Open only at the next repeat. The plugin sends nothing of its own, so without triggers like these a door left open shows only as a warning in the Event Log.

## Conditions and control pages

Every trigger, schedule and action group condition can also test the door device's states, such as **Door state** being Closed or **Minutes open** being more than 30. The [Your garage door](devices.md) page lists them all.
