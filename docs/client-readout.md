# SetuHaul driver delay assistant: readout for the head of operations and the warehouse planner

## What it does
When a driver messages that they are late or broken down, the assistant asks only what it cannot look up (how late, and the latest time they can finish unloading), checks the real dock schedule, and offers up to three later slots by number, with dock and time.
If the driver picks one, the slot is held for 5 minutes, and only after the driver says yes in a following message does a request go to the warehouse. **The booking is not confirmed until the warehouse confirms it**, and the assistant says so.
If the driver already has a booking, they keep it until the warehouse confirms the new one: a change never creates a second booking.

## What it never does
It never decides who gets a slot: a program checks the rules and the database commits each slot once, so two drivers cannot be promised the same dock time (tested with 10 simultaneous requests on one database: zero double bookings).
It never invents a slot or a time, never confirms a booking itself, enforces in code, on every step, that a driver only sees their own shipments (tested), and if it tells a driver that a person will follow up, the system makes sure a hand-off to your team has actually been written.

## When it hands over to your team (with everything written down)
- No safe slot exists: a hand-off with the driver, shipment, new ETA and where it came from, priority, load type, the driver's deadline, the options tried and a suggested next step. Nobody has to ask the driver again.
- Operations or the warehouse have put a different ETA on file than the driver gives: the assistant will not overwrite it and is instructed to hand the case to you.
- The driver asks for a person, reports a safety problem, or disputes a penalty (the assistant is asked to hand these over; the safety case was tested with a real model: the driver is told to call 112 and your team gets a critical hand-off; penalty disputes are not yet tested).

## The rules it applies (please confirm these numbers)
A held slot lasts 5 minutes. Priority order: critical, high (perishable loads count as high), then normal, then low; a truck whose booking is broken ranks above an equal one; ties go to whoever asks first. A warehouse request is meant to lapse after 30 minutes without an answer (there is no background timer: it is released when the next driver message arrives, and the driver is not told). Walking from the gate to the dock is taken as 15 minutes at Jaipur and 10 at Gurugram (we only had two samples). A start at 21:00 is allowed, later needs approval.
A reefer load goes only to the reefer dock; a load over 25,000 kg goes only to the heavy dock; a load above a dock's weight limit is not offered that dock. An unload longer than a 60-minute slot may use the next free slot on the same dock.

## What we tested
We ran ten scripted driver conversations, from an easy question to 'no slot exists', with a real language model, and read every transcript. The first run flagged six of the ten conversations; reading them showed four distinct problems (for example, the assistant said it would escalate and did not). We fixed them in the program, not by asking the model to behave,
and the last full run flagged nothing (a final small fix was re-checked on the two affected conversations). All of this is recorded in the evidence folder.

## Limits and open risks (please read)
- **Priority works at the moment slots are offered, not by taking slots away.** A critical, high-priority or perishable truck that is waiting gets first call on the earliest slot it is waiting for (up to five waiting trucks can each have one slot kept for them): other drivers are shown the next ones instead, and told why. A truck counts as waiting only while its driver is actively messaging, for at most 30 minutes at a time. Trucks with a broken current appointment rank above equal-priority trucks. Nothing is reserved for anyone, a hold or booking already made is never taken back, and a truck that has not yet written cannot be protected. **Please confirm two numbers:** perishable loads count as high priority, a truck counts as 'waiting' while its driver keeps messaging (a pause over 15 minutes ends it), and for at most 30 minutes at a time.
- **The warehouse side is an API, not a screen.** Your warehouse can list, confirm or reject requests and the driver is told; there is no screen yet. Operations can list hand-offs (most severe first, with the driver's phone and the full record) and close them with a note the driver receives.
- **Your data has problems we did not clean** and the assistant can only be as good as it: a confirmed booking sits on dock D3 although D3 broke down; a reefer load has no usable slot after maintenance; the Gurugram night-shift contact has no email and one escalation email failed.
- **Logins are demo-grade.** Drivers log in with their phone number and a time-limited code (there is no SMS yet), and the warehouse and operations use shared secrets. The AWS plan replaces this with Cognito.
- **Not yet deployed.** The plan is Amazon Bedrock and AgentCore on AWS. Competing drivers must share one database, which needs a design decision before deployment.
- **Tested lightly:** one model, drivers who are polite and cooperative, English with a little Hindi. Names in free text are not removed from monitoring traces.
- **Scale:** designed for about 300 loads and about 25 driver messages a day, 20 to 35 in a disruption spike; not load-tested.
