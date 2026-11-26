## 6b. One hand-off per shipment and reason

The same driver reports the same problem again (same conversation, then a NEW conversation after the old one was handed over), and a different problem (safety) comes in.

| reason           | open hand-offs for SHP1015 | hand-off id    | severity |
|------------------|----------------------------|----------------|----------|
| NO_FEASIBLE_SLOT | 1                          | EXC-3d18fd03fa | HIGH     |
| SAFETY           | 1                          | EXC-6f55979b87 | CRITICAL |

The no-slot case was reported 3 times (twice in one conversation, once in a new one): still ONE open hand-off, refreshed 2 time(s) with the newest summary; the safety report is a NEW reason, so it is a second case with its own CRITICAL severity. The first summary is kept in the record.

