# Facility ownership, before and after (class guidance item 5)

Same driver (SHP1012, 60 minutes late), same first option, fresh database each time, 2026-08-04T10:15:00+05:30. Code only, no model.

## BEFORE / default: THIRD_PARTY (confirmation request with tentative times, 30-minute timeout, dummy email reply)

| step | result | appointment | request emails |
|---|---|---|---|
| driver confirms | CONFIRMED_PENDING | PENDING_CONFIRMATION (ref None) | 1 |
| email to the facility lists | 3 tentative times | 1: Dock D2 12:00-13:00; 2: Dock D1 13:00-14:00; 3: Dock D2 13:00-14:00 |  |
| dummy email reply: accept time 2 | CONFIRMED | CONFIRMED (ref EMAIL-REPLY-2) |  |

## AFTER: the same facility flagged OWN (`SETUHAUL_FACILITY_OWNERSHIP=FAC-JAI-01=OWN`): booked directly

| step | result | appointment | request emails |
|---|---|---|---|
| driver confirms | CONFIRMED | CONFIRMED (ref OWN-DIRECT) | 0 |

Timeout: `SETUHAUL_PENDING_TTL_MIN` (default 30). A request nobody answers lapses by that rule and the driver is told; tests/test_ownership.py covers 10 vs 30 minutes.

Limits: the facility's reply is a dummy (POST /warehouse/requests/{id}/reply or scripts/email_reply.py), not an inbound email; times offered are proposals, never holds.
