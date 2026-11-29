# SetuHaul late-truck assistant: one-page readout for the head of operations and the warehouse planner

## What it does
When a driver messages that the truck is late or broken down, the assistant asks only what the system cannot look up (how late in total, and the latest time the driver can finish unloading). It checks the real dock schedule and offers up to three later slots by number, with dock and time. If the driver picks one, the slot is kept for that driver for 10 minutes (5 in a rush of delays). Only after the driver says yes in a following message does the request go to the warehouse, and it is final only when the warehouse confirms. A driver who already has a booking keeps it until the new one is confirmed, so a change never makes a second booking.

## How competing requests are decided
A program, not the chat assistant, decides who gets a slot. When two drivers want the same slot at the same moment, exactly one gets it and the other is told straight away and shown fresh options. We fired 480 simultaneous requests in 60 races for one slot: 60 winners, 0 double bookings, 0 server errors.
Waiting trucks are ranked by a score: urgency (critical 300, high 200, normal 100, low 0), a perishable load counts as at least high, plus a little for perishable cargo, a lost appointment, and a truck's next trip. A higher-ranked truck that is already waiting gets first call on the slot it needs; others see the next slots and are told why. Nothing is taken from anyone who already holds or has a booking.
**The trade-off, from our replan test on the supplied morning:** the five high-priority trucks wait 125 minutes on average instead of 161, but the average for all trucks goes up from 159 to 170 minutes, because lower-priority trucks pay for it. One high-priority truck waits 60 minutes longer. Please confirm you accept that, and the weights, which are demonstration values, not tuned.

## What a person still decides
- **No safe slot exists** (for example a refrigerated truck when the only cold dock goes into maintenance): the assistant invents nothing and opens a case with the driver, shipment, new arrival time and where it came from, priority, load type, the driver's deadline, options tried and a suggested next step. Nobody has to ask the driver again.
- Safety problems (the driver is told to call 112), penalty or compensation questions, a driver asking for a person, an unclear shipment, or a different arrival time already on file from your team.
- The warehouse confirms or rejects every request. A request nobody answers for 30 minutes is released so the slot is free again.
- **Your data has problems.** A confirmed booking on a dock that is broken or too weak for the load is flagged and a replacement is proposed for approval; it is never changed on its own.

## Limits and risks
- Arrival times come from the plan or the driver's words. There is no GPS, so a wrong estimate gives a wrong offer.
- It was tested with scripted drivers and a small real-model check (5 and 10 conversations, one model). The numbers above show how it behaves, not real traffic. Not tested at full scale (about 300 loads a day).
- Driver names and street addresses are not hidden before text goes to the language model; phone numbers, emails, ID and vehicle numbers are.
- Emails to operations are queued but not sent, there is no SMS or call, and the login code is shown on screen. Staff logins are a simple username and password, not a managed login service.
- One small server with one database file, so nothing here proves it works across several servers. If the language model is down, status questions, safety reports and holds are still answered from the records, and anything else is passed to a person.
- The numbers to confirm: hold 10 minutes (5 in a spike), warehouse reply 30 minutes, gate-to-dock time 15 minutes at Jaipur and 10 at Gurugram (measured on only two trucks).
