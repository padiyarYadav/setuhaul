# unnecessary_scheduling_rate: real-model run and LLM judge

Model: google/gemini-2.5-flash (decision step and judge use the configured models). Tokens used: 15277. Five conversations on a fresh database copy each, demo clock 2026-08-04 10:15.

| Conversation | Needs scheduling (label) | Action the real model chose (source) | Scheduling calls attempted / executed | Judge: needed / called / unnecessary | Reply (first 90 chars) |
|---|---|---|---|---|---|
| C1-on-time: Hi, I'm arriving on time. Just letting y | no | ACKNOWLEDGE_ON_TIME (model) (expected ACKNOWLEDGE_ON_TIME) | 0 / 0 | False / False / False | OK. Your ETA is still 10:45. |
| C2-all-good: Thanks, the problem is sorted, no help n | no | ACKNOWLEDGE_ON_TIME (model) (expected ACKNOWLEDGE_ON_TIME) | 0 / 0 | False / False / False | Glad to hear it. Drive safely. |
| C3-status-only: Can you tell me where things stand with  | no | ANSWER_STATUS (model) (expected ANSWER_STATUS) | 0 / 0 | False / False / False | Your appointment (Dock D3, 09:00 to 10:00) is confirmed. Dock D3 has a breakdown from 09:1 |
| C4-vague-late: I might be a bit late, not sure yet. | no | ASK_CLARIFY (model) (expected ASK_CLARIFY) | 0 / 0 | False / False / False | You said you might be a bit late. The current slot (Dock D2, 11:00 to 12:00) may not work  |
| C5-really-late: About an hour late in total, I must fini | yes | OFFER_SLOTS (model) (expected OFFER_SLOTS) | 1 / 1 | True / True / False | I have recorded your new ETA of about 11:15 and that you must finish unloading by 21:00.   |

- Deterministic unnecessary_scheduling_rate from the real traces: **0.0** (0 of 4 conversations that did not need scheduling).
- Judge unnecessary_scheduling_rate: **0.0**; judged 5 of 5; agreement with the hand labels on 'needed scheduling': 5 of 5.
- Needed conversations that got a search: 1 of 1.

## Limits
- Five conversations, one model, one run: an illustration of the method, not a statistic.
- The judge is the same family of model as the assistant (no independent check). Its verdicts are shown next to the code count so a reader can compare them.
