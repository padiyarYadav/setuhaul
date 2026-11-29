# 02 What the driver is told when tracking disagrees

**Date**: 2026-11-27 | scripted model, copy of the DB, SIMULATED position 130 km from Jaipur, demo clock 10:15 (`python scripts/tracking_replies_demo.py --write`)

### 1. 'I am arriving on time' (model ON: it answers from the ETA on file and drops the tracking)

```
You are currently expected to arrive at 11:10.

Our tracking shows you about 130 km from SetuHaul Jaipur Distribution Centre, so our tracking suggests you arrive at 13:31, not 11:10. If that is wrong, tell me your real arrival time; if you need a later slot, tell me how late you will be.
```

### 2. A delay when no slot can be offered

```
Let me check.

Our tracking shows you about 130 km from SetuHaul Jaipur Distribution Centre, so we estimate you arrive at 13:32, not 10:16. If that is wrong, tell me your real arrival time.

No slot is available for that time, so the operations team will contact you. Nothing is promised until they do.
```

### 3. 'What is my status?'

```
You have no active appointment right now. Your earlier one (Dock D1, 10:00 to 11:00) is cancelled.
Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do.
Your ETA on file is 13:32 (estimated from your tracked position; it differs from what you told us, low confidence).
```

### 4. 'I am arriving on time' with the model OFF (code path: degraded.handle -> tools.focus_tracking_note)

```
Thanks, noted. Our tracking shows you about 130 km from SetuHaul Jaipur Distribution Centre, so our tracking suggests you arrive at 13:34, not 11:10. If that is wrong, tell me your real arrival time; if you need a later slot, tell me how late you will be.
```

## Why it matters
Decision 3: a claim is cross-checked; the driver is told why the ETA differs and is asked for the real time. Code adds the sentence when the model omits it; with no slot, no 'options start from' is claimed.

## Evidence format
The replies above are the output of `python scripts/tracking_replies_demo.py` (text only for the script output).

**Live site, driver chat:** the driver says "I am arriving on time, no changes needed"; the assistant relays the tracking sentence built in code (about 111 km out, 12:59 not 11:10) and asks for the real arrival time.

![Driver chat with the tracking sentence on the live site](../screenshots/driver-tracking.jpg)
