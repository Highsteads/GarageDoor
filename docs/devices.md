---
title: Your garage door
nav_order: 4
---

# Your garage door

The plugin has one kind of device, **Garage Door**, and each one looks after one door.

The device is not a switch, so it has no on and off, and Indigo's **All Off** and **All Lights On** can never press your garage door by accident. You work the door with the plugin's own actions, described on the [Actions and triggers](actions-and-triggers.md) page.

## Where the door is

The device list shows one of these. With one sensor instead of two, see [One sensor](#one-sensor) below.

| Shown as | What it means |
|---|---|
| **Closed** | The bottom sensor sees the door and the top one does not. |
| **Open** | The top sensor sees the door and the bottom one does not. |
| **Opening** / **Closing** | Neither sensor sees the door, and the plugin knows which end it left. |
| **Moving** | Neither sensor sees the door and the plugin does not know which way it is going (it started part-way through a trip). |
| **Stuck** | Neither sensor has seen the door for longer than the travel timeout, 30 seconds to start with. It stays **Stuck** until a sensor sees the door again. |
| **Unknown** | One of the sensors has no reading, is switched off, is marked as in error or offline by its plugin, belongs to a plugin that has been stopped for three minutes, or both sensors say the door is at their end, which cannot be true. |

Only **Closed** counts as shut. **Unknown** is never taken as closed, so the alarm treats it as a door that may be open, after the first alert time if the door was closed when its sensors dropped out. The garage light is left as it is while the door is Unknown.

## What else it shows

These are the names you see when you build a trigger or a control page.

| Shown as | What it means |
|---|---|
| **Door state** | Closed, Opening, Open, Closing, Moving, Stuck or Unknown, as above. |
| **Position source** | **sensors** when the door has two contacts. **sensor** when it has one and the state is what that sensor sees. **timer** when a one-sensor door is shown as **Open** because it has been off the closed end for the travel time, or as **Closing** or **Moving** because the plugin pressed its button, so it is worked out, not seen. |
| **Direction of travel** | **opening** or **closing** while the door is between its two ends, worked out from the end it was last seen at, and **none** otherwise. A page or trigger that opens mid-trip can use it to say which way the door is going. |
| **Is fully open** | True only when the door is fully open, and false while it is moving, stuck or unknown, so false does not mean shut. Use **Door state** if you need to tell those apart. Shown as **Is open** before 1.13.2. |
| **Minutes open** | How many whole minutes since the door last left the closed position, and 0 when it is closed. If the plugin restarts while the door is open, the count carries on from when the door was opened. |
| **Open since** | The date and time the door last left the closed position, and blank while it is closed. |
| **Last left-open alert** | When the plugin last raised a left-open alert for this opening, and blank while the door is closed or before the first alert. |
| **Alert level** | 0 when all is well, 1 when the door has been left open, and 2 when that has become urgent. The [How it works](how-it-works.md) page explains when each one applies. |
| **Last travel time (s)** | How many seconds the door took on its last full trip, from leaving one end to reaching the other. A start part-way, a door that turned back or a run that went stuck is not counted. A door that gets slower over the months can be a sign the springs need attention. |
| **Sensors healthy** | False when a sensor is switched off, marked as in error or offline by its plugin, or no longer exists, and when both sensors say the door is at their end at once, which usually means a sensor or magnet has come loose. |
| **Sensor problem** | What is wrong, in a sentence that names the sensor, such as "the bottom contact sensor 'Garage Bottom' is offline". Blank when nothing is. |
| **Last opened** | The date and time the door last reached the top, such as `2026-09-27 08:15:04`. |
| **Last closed** | The date and time the door last reached the bottom. |
| **Last operated by** | What last pressed the relay through the plugin. It shows the note you typed into the action, or, if you left the note blank, **action:open**, **action:close**, **action:toggle** or **action:pulse**. It only changes when the relay is really pressed, so not in Shadow Mode. |

Door state also gives you a true-or-false condition for each position, such as whether the door is closed, which makes trigger conditions easy to set up.

## One sensor

A door can have a single sensor instead of two, chosen in the door's **Sensors** setting: one contact at the closed end, or one tilt sensor on the door. Then:

| Shown as | What it means |
|---|---|
| **Closed** | The sensor sees the door at the closed end. |
| **Opening** (or **Moving**, if the plugin did not see the door shut) | The sensor has let go and the door has been off the closed end for less than the travel time you set. |
| **Open** | It has been off the closed end for the travel time or longer. This is worked out from the clock. |
| **Closing** | The plugin pressed the button while the door was shown as open, less than the travel time ago. This is worked out from the press. |
| **Moving** | The plugin pressed the button while the door was travelling, less than the travel time ago, so it may have stopped or turned back. |
| **Unknown** | The sensor has no reading, is off, in error or offline, or its plugin has been stopped for three minutes. |

There is no **Stuck**, because nothing sees the far end. A door that stops part-way reads **Open**, and the left-open alarm raises it after the usual time. A close by hand or from the wall button is not seen until the door reaches the sensor, so the door reads **Open** until it is shut. A close the plugin makes reads **Closing** for the travel time; if the sensor has not seen the door by then it reads **Open** again, the Event Log says so and **Garage Door Did Not Move When Pressed** runs. **Position source** says **timer** whenever the state is worked out this way. After a sensor outage the door takes the sensor's word at once, **Closed** or **Open**. One-sensor doors are built from the documents and are not yet proven on a real door.

## More than one door

Each door needs its own device, with its own two sensors and relay. Every trigger lets you choose one door or any door.
