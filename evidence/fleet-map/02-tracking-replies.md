# 02 What the driver is told when tracking disagrees

**Date**: 2026-11-27 | scripted model, copy of the DB, SIMULATED position 130 km from Jaipur, demo clock 10:15 (`python scripts/tracking_replies_demo.py --write`)

### 1. 'I am arriving on time' (the model forgot to mention the tracking)

```
Thanks, noted.

Our tracking shows you about 130 km from SetuHaul Jaipur Distribution Centre, so we estimate you arrive at 13:31, not 10:15. I will plan slots from 13:31. If that is wrong, tell me your real arrival time.
```

### 2. A delay when no slot can be offered

```
Let me check.

Our tracking shows you about 130 km from SetuHaul Jaipur Distribution Centre, so we estimate you arrive at 13:32, not 10:16. I will plan slots from 13:32. If that is wrong, tell me your real arrival time.

Our tracking gives 13:32 as your arrival and no slot is available for that time, so the operations team will contact you. Nothing is promised until they do.
```

### 3. 'What is my status?'

```
You have no active appointment right now. Your earlier one (Dock D1, 10:00 to 11:00) is cancelled.
Your case is with the operations team (no safe slot was available for you). A person will follow up. No slot is promised until they do.
Your ETA on file is 13:32 (estimated from your tracked position; it differs from what you told us, low confidence).
```

## Why it matters
Decision 3: a claim is cross-checked; the driver is told why the ETA differs and is asked for the real time. Code adds the sentence when the model omits it; with no slot, no 'options start from' is claimed.

## Screenshot checklist
- [ ] screenshot: the driver chat with the tracking sentence -> evidence/fleet-map/04-driver-tracking.png
