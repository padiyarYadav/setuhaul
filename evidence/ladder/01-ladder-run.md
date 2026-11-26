# Escalation ladder (class guidance item 4), scripted run, free

Fresh database copy, demo time 2026-08-04T10:15:00+05:30. Code decides every step; the wording of the model is scripted.

## 1. At most 2 clarifying follow-ups, then a person

| driver says | assistant | case |
|---|---|---|
| I might be late | How late will you be in total? | open |
| not sure | What time can you reach the gate? | open |
| dunno | I have asked twice and I still do not have what I need to find you a safe slot, so I have ... | [CLARIFICATION_LIMIT] [driver- |

## 2a. Option timeout ladder, normal (10 minutes): nudge once, message again, then a ticket and a queued email

| time | event | ladder did | notice to the driver |
|---|---|---|---|
| 10:15 | options offered to DRV012, then silence |  |  |
| 10:20 | ops sweep | nothing |  |
| 10:21 | ops sweep | nothing |  |
| 10:26 | ops sweep | DRV012 NUDGE | Your options for SHP1012 timed out. Do you still need a slot? Reply an... |
| 10:31 | ops sweep | nothing |  |
| 10:36 | ops sweep | DRV012 MESSAGE_AGAIN | I have not heard from you. If I get no answer soon, your case will go ... |
| 10:46 | ops sweep | DRV012 TICKET_AND_EMAIL | I could not reach you, so I have passed your case to the operations te... |
| 11:00 | ops sweep | nothing |  |

Hand-off after the third step: EXC002 ([DRIVER_NO_RESPONSE] [driver-repor); queued emails to operations: 1.

## 2b. Option timeout ladder, SPIKE (5 minutes): nudge once, message again, then a ticket and a queued email

| time | event | ladder did | notice to the driver |
|---|---|---|---|
| 10:15 | options offered to DRV012, then silence |  |  |
| 10:20 | ops sweep | DRV012 NUDGE | Your options for SHP1012 timed out. Do you still need a slot? Reply an... |
| 10:21 | ops sweep | nothing |  |
| 10:26 | ops sweep | DRV012 MESSAGE_AGAIN | I have not heard from you. If I get no answer soon, your case will go ... |
| 10:31 | ops sweep | DRV012 TICKET_AND_EMAIL | I could not reach you, so I have passed your case to the operations te... |
| 10:36 | ops sweep | nothing |  |
| 10:46 | ops sweep | nothing |  |
| 11:00 | ops sweep | nothing |  |

Hand-off after the third step: EXC002 ([DRIVER_NO_RESPONSE] [driver-repor); queued emails to operations: 1.

## 3. It stops when the driver answers, and never repeats a step (tests/test_ladder_timeouts.py)

Trigger: the ops screen button **Run escalation ladder** (`POST /ops/ladder`), or `python scripts/ladder.py --db ...`. There is no background timer: in production a scheduler would call the same function.
