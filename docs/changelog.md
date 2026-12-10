---
title: Version history
nav_order: 10
---

# Version history

The newest version is at the top.

## 1.14.0 — 10 December 2026

Two new choices, both off until you set them, so a door that works now carries on as it did. Neither has been proven on a real door yet: the house this was written in has two contacts and no sounder.

- **A door can have one sensor.** A new **Sensors** setting on the door offers **Two contacts** (as before), **One contact, at the closed end** and **One tilt sensor on the door**. With one sensor the sensor says when the door is closed. When it lets go the door reads **Opening** (the plugin knows it was shut), and once it has been off the closed end for the new **seconds to run from closed to fully open** (20 to start with, 5 to 300) it reads **Open**. That is worked out from the clock, not seen. The door shows **Closed**, **Opening**/**Moving**, **Open** and **Unknown**, never **Stuck**: a door that stops part-way reads **Open**, and the left-open alarm catches it. **Last travel time** is not written, because the only figure available would be your own setting.
- **A tilt sensor** is read from its **contact** state (made means closed) or, if it has none, its **tilt** or **tilted** state, where true means the door has swung away from upright. A tilt angle that is not a plain true or false is not a reading and leaves the door **Unknown**.
- **Position source** is a new state on the door: **sensors** for two contacts, **sensor** when one sensor is what is being read, and **timer** when a one-sensor door is shown as open because of the clock.
- **A press on a one-sensor door starts its travel time.** Nothing sees a one-sensor door leave its open end, so when the plugin presses the button for a door shown as open, the door reads **Closing** for the travel time you set, and **Position source** says **timer**. A second **Close** in that time does nothing, where it would otherwise press again and stop or reverse a door on its way down. When the sensor sees the door it reads **Closed**. If the travel time ends first, the door goes back to **Open**, the Event Log says the door has not reached its closed end, and **Garage Door Did Not Move When Pressed** runs; **Door Opened** does not. A press on a door that is already travelling leaves it as **Moving** until the travel time is up, and **Open** and **Close** do not press it again meanwhile. **Toggle** and **Pulse Relay** still press whenever you use them. The press is remembered across a restart of the plugin, so a **Close** just after one, with the door still on its way down, does not press again; the memory ends with the travel time. If the sensor is not answering when the travel time ends, the door waits for it: back and still not closed is **Did Not Move When Pressed**, back and closed is **Door Closed**.
- **After a sensor outage a one-sensor door takes the sensor's word at once:** **Closed** if the sensor sees the door and **Open** if it does not, with no **Opening** or **Closing** spell in between. **Door Opened** or **Door Closed** runs only if the door is at a different end from before the outage, as with two contacts.
- **A pre-close warning.** Two new settings on the door, **Run this action group before closing** and **Then wait (seconds, 0 to 60)**. When **Close Garage Door** (or **Toggle Garage Door** on an open door) is used, the plugin runs the group, waits, looks at the door again, and presses the button only if the door is still open: if somebody shut it, or it is closing, opening or stuck, or its sensors have gone, it does not press, because a press on a moving door stops or reverses it. If the action group cannot be run, the door is not closed and the Event Log says why. **Open Garage Door** and **Pulse Relay** are never delayed. In Shadow Mode nothing runs and nothing waits. The action comes back at once and the plugin presses the button itself when the wait is up, so a script that calls Close is not kept waiting, and other doors and their sensors are not held up meanwhile. During the wait a second Close does nothing, and **Open Garage Door**, saving the door's settings or stopping the plugin cancels the close, with a line in the Event Log. A close the plugin cannot press within 15 seconds of the wait ending is dropped, not pressed late. A door seen shut or moving at any point during the wait is not pressed, even if it is open again by the end. A **Close** while the door is opening is refused, not saved for later. The wait keeps its length if the Mac's clock is changed.
- **Test Garage Door Setup** checks a tilt sensor's states and the pre-close action group, and leaves out the top contact on a one-sensor door.
- The plugin logs one line, once a run, when a door uses either new choice, asking for a report on whether it worked.

## 1.13.4 — 7 December 2026

One fix to the travel time.

- **Last travel time leaves out a stuck spell.** A door that jammed and then closed an hour later used to record that whole hour as its last travel time. A run that passed through **Stuck** now leaves the figure as it was, so it still means one full trip from one end to the other.

## 1.13.3 — 7 December 2026

A small follow-up to the full review.

- **A trigger never runs for a state that was not saved.** If the plugin hit a fault part-way through noticing the door open, **Door Opened** could run while **Door state** still said closed. The door's state is now saved first, so the two always agree.

## 1.13.2 — 7 December 2026

The second round of fixes from the full review, most of them about sensors that cannot be trusted and things that went unsaid.

- **A contact sensor of the wrong kind is reported.** If a sensor picked as a contact has no **contact** state, such as one with only an on/off state, the door shows **Unknown**, **Sensor problem** says why, and your **Garage Door Sensor Fault** triggers run. Before, the door just sat at Unknown with healthy sensors and nothing in the Event Log.
- **A contact not heard from for a long time is reported.** If a contact sensor's **lastSeen** state (Zigbee2MQTT Bridge keeps one) is older than the new **Report a contact not heard from for (hours)** setting, 17 to start with, the plugin logs a warning, **Sensors healthy** goes false and the Sensor Fault triggers run. The door's position still comes from the sensors, because a door that has not moved sends nothing. A sensor with no lastSeen state is never reported, and 0 turns the check off.
- **The light-level and presence sensors are checked too.** If either is switched off in Indigo, in error, offline, missing the state the plugin reads, or belongs to a plugin that has been stopped for three minutes, the Event Log says so once, and the garage light is left as it is while the door is open, rather than going by a reading that may be out of date. **Test Garage Door Setup** now checks their states.
- **An optional device can be cleared.** Indigo drops a **- none -** choice with an empty value from a list, so once you had picked a light or lamp you could not go back to none. The choice now carries a value Indigo keeps. The same goes for **- any door -** on the triggers.
- **Last travel time is a full trip.** It is now only written when the plugin saw the door leave one end and reach the other, not after a start part-way or a door that turned back.
- **A fault that repeats is logged once, in full.** If the plugin's once-a-second check kept failing, it logged one short error line every second. It now logs the first one with the detail needed to find the cause, stays quiet while it repeats, and says when it works again.
- **The alarm's Event Log line reads properly,** for example "Garage door has been open for 1 hour and 5 minutes. Nobody is home." Before, it said "1 minutes", never went past minutes and had no full stop.
- **The door's states are written together,** so a trigger on **Door state** never sees **Is open** or **Open since** half updated.
- **Is open** is now labelled **Is fully open**. It was always false for a door part-way, stuck or unknown. Use **Door state** for those.
- **The signal lamp is put right after an outage that outlived a restart.** If the plugin or the door device restarted while the sensors were gone, the lamp stayed blue until the door next moved. It now goes to what the door's end calls for once the sensors are back, and so does a lamp still blue when the plugin starts with the door at an end. Only the signal lamp is touched.
- **A start while the door is moving no longer leaves the garage light off.** After dark the light now comes on as it should when the door reaches the top.
- **With "Repeat the alert every" at 0, a stuck door still runs Still Open once,** alongside Door Stuck, as before 1.13.1. With a repeat set, Still Open waits for the first repeat.

## 1.13.1 — 7 December 2026

Fixes from a full review of the plugin, mostly about sensors that drop out and presses that could send the door the wrong way.

- **A sensor dropping out is not the door moving.** If the contact sensors lost touch and came back with the door at the same end, the plugin used to run your **Garage Door Closed** or **Opened** triggers, write a new **Last closed** or **Last opened** time and reset the lamps, for a door nobody had touched. It now says in the Event Log that the door is as it was and leaves it there. The signal lamp, blue while the position was unknown, goes to what the door's end calls for (red for open, and for closed whatever the reference lamp says), and the second lamp is left alone.
- **The garage light stays as it is while the door is Unknown.** Before, a sensor dropping out after dark switched it on for as long as the sensors were gone.
- **A shut door whose sensors drop out gets the first alert time before the alarm counts it.** Before, with nobody home, the urgent **Still Open** trigger ran on the first second of a sensor outage, on a door that had not moved. After the first alert time an Unknown door still raises the alarm, because nobody can see it is shut.
- **A sensor whose own plugin has stopped no longer counts.** A stopped plugin marks nothing wrong and leaves its sensors on their last readings, so the door went on showing its last position as fact. After three minutes stopped (long enough for a plugin restart to pass unnoticed) the door shows **Unknown** and **Sensor problem** says why. **Open** and **Close** refuse straight away while that plugin is stopped. **Toggle** still presses the button.
- **Open and Close do not press a door stuck part-way.** A press then could send it either way, so they now refuse and point you at **Toggle**.
- **Open and Close do not press twice for one request.** If a press made less than 15 seconds earlier has not yet moved the door, a second Open or Close does nothing. Before, only the five-second repeat window stood in the way, so a retry six seconds later could press again and stop the door part-way.
- **A stuck door runs one trigger, not two.** **Garage Door Stuck Part-Way** used to be joined by **Still Open (urgent)** in the same second. Still Open now waits for the next repeat if the door stays stuck, and the alarm's Event Log line says which way a moving door was going.
- **Starting the plugin leaves the garage light alone.** Every start, and every save of the door's settings, used to switch off a garage light somebody had put on by hand with the door shut. The light now follows the door again the next time it moves. Turning Shadow Mode off leaves a light that is already right alone.
- **The repeat-press window holds through a device restart,** and a start can no longer be mistaken for the door moving if the plugin's once-a-second check gets there first.
- **A press cut short by the plugin stopping says so,** instead of an odd "first release failed" line. If the door relay reads on as the plugin starts, the Event Log says so. Nothing is sent to it, because a press nobody asked for is the one thing the plugin must never do.
- **The door's settings are checked when you save them.** The door relay cannot also be a sensor, the garage light or a lamp, the two contacts must be different sensors, the travel timeout must be at least 5 seconds, the first alert at least 1 minute, and the escalation no sooner than the first alert. Each problem is named on its own box.

## 1.13 — 3 December 2026

- **Starting the plugin leaves the lamps alone.** When the plugin started, or Indigo did, it set the hall and conservatory lamps as if the door had just shut. With the reference lamp off, that switched both lamps off every time, and if the plugin started before the plugin that runs the lamps, the Event Log showed two "device plugin ... not running" errors. The lamps now change only when the door does.

## 1.12 — 1 November 2026

Seven fixes to how the plugin operates the door and reports it.

- **Open and Close will not press twice.** If the door is already opening, **Open** does nothing, and if it is already closing, **Close** does nothing. Before, a second Open sent more than 5 seconds after the first (HomeKit retrying, or two triggers) pressed the button again, and on a one-button opener that stops or reverses the door. If the door is moving and the plugin has not seen which way (it started while the door was part-way), Open and Close do nothing either. **Toggle** still presses the button.
- **HomeKit no longer shows Closed when the plugin cannot see the door.** When the door's position is unknown, for example because a sensor has gone offline, or the door is stuck part-way, the HomeKit variable now says open. Before, it kept its last value, so a door that was closed when its sensors dropped went on showing Closed in the Home app. If updating the variable fails, it is tried again once a minute.
- **A failed release no longer lets the button be pressed twice.** If the relay switched on but the command to switch it off failed, the press was not counted, so a second command straight after pressed again and reversed the door. The press now counts as soon as the relay switches on, the plugin tries the release a second time, and if that fails too the Event Log says the relay may still be on.
- **A missing Away or Dark variable is reported.** If the variable named in **"Away" variable name** or **"Dark" variable name** does not exist, or holds something other than true or false, the Event Log now says so once, when the plugin starts or the door is set up. Before, the plugin quietly took it as false, so a renamed Away variable meant the alarm never went urgent for an empty house. Leave the box blank if you do not use it.
- **A door change is handled once.** The plugin checks the door every second and also whenever a sensor reports. Before, if the two happened at the same moment, both could see the same change and run its triggers twice. They now take turns.
- **Two smaller fixes.** **Travel time** no longer records how long a sensor was offline as if it were the door travelling, and a door seen part-way when its sensors come back is no longer called stuck straight away. If the plugin cannot write one of the door's states, the Event Log now says so once, instead of only in the debug log.
- **A press that does not move the door is noticed.** After pressing the button for a fully open or fully closed door, the plugin checks that the door has left that end within 15 seconds. If not, it logs a warning and runs the new **Garage Door Did Not Move When Pressed** trigger. Before, every press was reported as done whether or not the door moved.

## 1.11.1 — 5 October 2026

Two small fixes to what happens when you change Shadow Mode.

- **The Event Log names the mode you just chose.** When you saved the settings, the line "now in ..." could name the mode you had just left. It now reads your new choice.
- **Turning Shadow Mode off sets the lamps straight away.** The hall and conservatory lamps used to wait until the door next moved. They are now set to suit the door as it is, the same way the garage light is. A lamp that is already showing the right thing is left alone, and nothing is sent while Shadow Mode is on.

## 1.11 — 5 October 2026

The door no longer says closed on the word of a sensor that has stopped working.

- **A sensor its plugin has lost no longer counts.** If either contact sensor is switched off in Indigo, marked as in error or offline by its plugin, or deleted, the door shows **Unknown**, **Sensors healthy** goes false, and the new **Sensor problem** state names the sensor. The plugin logs a warning and runs your **Garage Door Sensor Fault** triggers. Before, Zigbee2MQTT Bridge marked a lost sensor offline and kept its last reading, so the door could stay **Closed** with healthy sensors while the garage was off the network.
- **Open and Close do nothing while the door shows Unknown**, because a press then might do the opposite of what you asked. **Toggle** still presses the button.
- **A restart no longer starts the left-open count again.** The plugin saves when the door was opened (the new **Open since** state) and carries on from there, without sending an alert again that it had already sent. If the plugin was stopped for more than half an hour it goes by when the bottom sensor last changed instead.
- **The garage light is tried again if a command fails**, once a minute, and turning **Shadow Mode** off now switches it to where it should be straight away. Before, a failed command was never repeated, and the light did nothing after Shadow Mode went off until the door next moved.

## 1.10 — 3 October 2026

The door's own state now says which way it is travelling.

- **Door state** reads **Closed, Opening, Open, Closing, Stuck or Unknown**. It reads **Moving** only when the plugin started while the door was already part-way and has not yet seen which end it left.
- Two new events, **Garage Door Started Opening** and **Garage Door Started Closing**, fire as the door leaves an end. **Garage Door Started Moving** still fires on every departure.
- The **Direction of travel** state stays as it was.
- A trigger or script that tested Door state for "moving" should now test for opening or closing as well.

## 1.9 — 3 October 2026

The door now says which way it is travelling.

- **Direction of travel** is a new state on the device. It reads **opening** or **closing** while the door is between its two ends, and **none** the rest of the time. The plugin works it out from the end the door was last seen at: a door last seen closed is opening, and one last seen open is closing.
- The Event Log now says "Garage door is opening" or "Garage door is closing" instead of "moving".
- If the plugin starts while the door is already part-way along, it has not seen the door settle, so it says **none** until the door reaches an end.

## 1.8 — 27 September 2026

Several settings did nothing, and now they do what they say.

- **Pulse length (ms)** now sets how long each press lasts. Before, every press lasted one second whatever the box said. Anything over ten seconds is cut to ten.
- **Ignore repeat operations within (s)** now sets how soon a second press is ignored. Before, it was always five seconds, and 0 now lets every press through.
- **Logging level** now decides how much reaches the Event Log. Before, it made no difference.
- **Dark below (lux)** takes a figure such as 12.5. Before, anything with a decimal point was quietly read as 30.
- The note on **Pulse Relay (diagnostic)** now shows in **Last operated by**, and the note on **Re-read Door State** goes into its Event Log line. Both used to be thrown away.
- **The garage light now comes on without a light-level sensor.** With **Only light it when it is dark** ticked, which it is to start with, and no sensor to say how dark it was, the light went off every time the door closed and never came on. Now the plugin goes by your "Dark" variable instead, and if it cannot read one, the light comes on whenever the door opens.
- **Test Garage Door Setup** now checks the signal lamp, the second lamp and the reference lamp, as well as everything it checked before.

## 1.7 — 11 September 2026

The plugin carries a note of where its code lives on GitHub, the same way other Indigo plugins do. Nothing else changed.

## 1.6 — 31 August 2026

**Closing the door no longer switches the house lamps off when the reference lamp cannot be read.** When the door closes, the lamps are meant to go back to how the house had them, judged by the reference lamp you pick. In my house that lamp had been taken out of the room in August, and a reference lamp that could not be read was being treated as one that was off, so every close turned both lamps out. Now a reference lamp that cannot be read leaves both lamps exactly as they are, and the Event Log says once each time the plugin starts which device it cannot find. With no reference lamp picked at all, a closed door still switches both lamps off.

## 1.5 — 2 August 2026

Fixes "Action has not been completely configured" on the door actions. Indigo only counts an action as set up once you have clicked OK in its box, and 1.2 had taken the box away, so the actions failed every time they ran. The box is back, with an optional note and nothing you have to fill in.

## 1.4 — 2 August 2026

The garage light follows the door and the light level. **Only light it if somebody is actually in there** is still there, but it is off to start with, because a light that waits until it is sure somebody is in the garage leaves you standing in the dark.

## 1.3 — 2 August 2026

The garage light is checked every second, not only when the door moves, so walking into the garage a minute after opening the door turns the light on.

## 1.2 — 2 August 2026

The door actions are listed under **Garage Door** in the action list, rather than under Indigo's own **Device Actions** next to Turn On, Turn Off and Toggle, where they were easy to confuse with the relay's own.

## 1.1 — 2 August 2026

The plugin can look after the house lamps that show what the door is doing — blue while it moves, red while it is open, and back to matching a reference lamp when it closes. Every part is optional and every colour is a setting. Leave the lamps blank and none of it happens.

## 1.0 — 2 August 2026

First release. The door's position from two sensors, an open-door alarm that becomes urgent when nobody is home or it is dark, seven triggers, open, close and toggle actions, an optional garage light and a HomeKit variable. It starts in Shadow Mode.
