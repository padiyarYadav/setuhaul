# Failure 4 (ours): the first fix for failure 3 backfired, and our checks did not notice
- **Date/time:** 2026-11-20 (snapshot clock 2026-08-04 10:15 IST)
- **What we did:** Round 1 of fixes added a strict validator: reject any `declare_eta` with both a stated time and a delay. Re-ran the whole ladder. Artifact: `ladder-run-2/`.
- **What happened:** The harness reported 2 candidate failures out of 10 cases, but reading the transcripts showed many bad conversations: the model kept passing both arguments, the validator refused, and the model told drivers *"I cannot use both the stated ETA and the delay minutes"* (tool language leaked to a driver) and asked them to repeat facts they had given. L3, L4 and L5 never reached options. The checks said 'fine'.
- **Why it matters:** A passing metric is not a good conversation. Rejecting the model's call was the wrong response; making code decide which value is real was right (failure 3 fix).
- **Fix or guardrail:** Replaced the validator with the grounding rule. Added three checks that would have caught this: `RE_ASKED_KNOWN_FACT` (asks for a delay the driver already gave), `LEAKED_TOOL_TALK`, and expectations that a conversation must reach options or a hold (`NO_OPTIONS_OFFERED`, `NO_HOLD_MADE`).
- **Re-test result:** Run 3 with the stronger checks flagged 20 candidate failures across 5 cases (root cause in failure 5). Run 5 (final, all 10 cases): 0.
- **Slide use:** Failure story #4: 'Our first guardrail made things worse. Only reading transcripts showed it. We then made the checks measure the conversation, not just the rules.'
- **Screenshot checklist:**
  - [ ] screenshot: LangSmith trace: run-2 L4 reply containing 'I cannot use both the stated ETA and the delay minutes' -> evidence/03-failures/04-trace-before.png
