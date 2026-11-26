# unnecessary_scheduling_rate (deterministic layer)

A scheduling tool call (list_options, hold_option, confirm_option, cancel_hold) in a conversation where the driver did not need one. Computed from the tool trace; free.
The scripted model is OVER-EAGER: it asks for a slot search in every conversation. 'Gate off' is a mutation (every action may reach every tool).

| Conversation | Needs scheduling | Next best action | Attempted | Executed, gate OFF | Executed, gate ON |
|---|---|---|---|---|---|
| C1-on-time: Hi, I'm arriving on time. Just letting you kno | no | ACKNOWLEDGE_ON_TIME | 1 | 1 | 0 |
| C2-all-good: Thanks, the problem is sorted, no help needed  | no | ACKNOWLEDGE_ON_TIME | 1 | 1 | 0 |
| C3-status-only: Can you tell me where things stand with my slo | no | ANSWER_STATUS | 0 | 0 | 0 |
| C4-vague-late: I might be a bit late, not sure yet. | no | ASK_CLARIFY | 1 | 1 | 0 |
| C5-really-late: About an hour late in total, I must finish unl | yes | OFFER_SLOTS | 1 | 1 | 1 |

| | Gate OFF (before) | Gate ON (after) |
|---|---|---|
| unnecessary_scheduling_rate | **0.75** (3 of 4) | **0.0** (0 of 4) |
| unnecessary executed calls | 3 | 0 |
| conversations that needed a search and got one | 1 of 1 | 1 of 1 |

## Honest limits
- This layer proves the GATE (a wrong or eager model cannot schedule outside OFFER_SLOTS); it does not measure how well the REAL model chooses the action. That is what the judge run measures.
- Five conversations is a demonstration, not a statistic.
- The correct next best action per message is given by hand here (a competent decision step); with the real model the decision step can be wrong, and then the rate is the judge's finding.
