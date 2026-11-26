# The assistant with no model: what still works (free, scripted)

The model is switched off (not configured). Before this, every message got 'the assistant is not available' (HTTP 503) and the app looked dead. Now code answers what it can, and the rest becomes a hand-off with the driver's own words.

| driver | says | status | what ran | the driver reads |
|---|---|---|---|---|
| DRV012 | What is my appointment status? | ok | status_summary | You have no active appointment right now. Your earlier one (Dock D1, 10:00 to 11:00) is cancelled. Your ETA on |
| DRV012 | Option 1 | ok | degraded:hold_option | Option 1 (Dock D1, 13:00 to 14:00) is now held for you for 10 minutes. Please reply YES to confirm. |
| DRV012 | Yes | ok | degraded:confirm_option | Your request for Dock D1, 13:00 to 14:00 has been sent to the warehouse. It is not confirmed until the warehou |
| DRV015 | I hit a divider and my chest hurts | ok | degraded:escalate_to_human | If you or anyone is hurt or in danger, call 112 (emergency services) right now. I have alerted the operations  |
| DRV013 | My carrier fined me Rs 5000, please waive it | ok | degraded:escalate_to_human | I cannot promise, waive or approve a penalty, charge or compensation: only a person in the operations team can |
| DRV011 | I'm running about 90 minutes late near Neemrana | error | - | I'm sorry, I couldn't finish that safely. I have passed your case to the operations team and they will contact |

Handled by code alone: a status question, a safety report (112 and a CRITICAL hand-off), a penalty message (a dispute hand-off, nothing promised), an option pick, a yes and a no to a held slot. Everything else (a new delay report, a question) cannot be answered without the model: a hand-off for operations is written (status 'error' above) and the driver is told so.
Limit: the delay flow itself needs the model. Configure OPENROUTER_API_KEY and OPENROUTER_MODEL for it.
