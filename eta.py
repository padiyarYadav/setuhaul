"""Revised-ETA rule (decision 3). Pure functions, no database, no clock. There is NO live GPS: an ETA is the plan, or what the
driver / warehouse / ops says. Repair time is NOT arrival delay, so it is never silently turned into an ETA.

  stated arrival time      -> that time (never earlier than now)                 confidence MEDIUM (LOW if approximate)
  total delay of N minutes -> the PLAN ETA + N minutes ("N minutes late" is against the schedule), never earlier
                              than now; a repeat or a correction REPLACES the earlier figure, delays never stack   confidence MEDIUM (LOW if approximate)
  repair time only         -> NO ETA: ask whether it is the total delay or extra driving follows
  nothing usable           -> NO ETA: ask

Source-trust order when sources conflict (highest wins; a lower source never silently overwrites a higher one):
  OPERATIONS_OVERRIDE > WAREHOUSE_ESTIMATE (gate check-in / yard) > DRIVER_DECLARED > ORIGINAL_PLAN
Reason: ops and the warehouse see the yard and the dock; a driver only knows their own truck; the plan is oldest."""
from dataclasses import dataclass
from datetime import datetime, timedelta

TRUST = {"ORIGINAL_PLAN": 1, "DRIVER_DECLARED": 2, "WAREHOUSE_ESTIMATE": 3, "OPERATIONS_OVERRIDE": 4}
CLARIFY_REPAIR = "Is the repair time the total delay to your arrival, or will you need extra driving time after it is fixed?"
CLARIFY_NONE = "About how many minutes late will you be in total, or what time do you expect to reach the gate?"


@dataclass(frozen=True)
class EtaEstimate:
    eta: datetime | None
    confidence: str            # LOW | MEDIUM
    basis: str                 # human-readable, for the hand-off record and the eval trace
    question: str | None = None   # set when no ETA can be given yet


def revise_eta(plan_eta: datetime, now: datetime, *, delay_minutes: int | None = None, delay_kind: str | None = None,
               stated_eta: datetime | None = None, approximate: bool = False) -> EtaEstimate:
    conf = "LOW" if approximate else "MEDIUM"
    if stated_eta is not None:
        return EtaEstimate(max(stated_eta, now), conf, f"driver stated arrival {stated_eta.isoformat()}")
    if delay_minutes is not None and delay_kind == "TOTAL_DELAY":
        eta = max(plan_eta + timedelta(minutes=delay_minutes), now)
        return EtaEstimate(eta, conf, f"plan ETA {plan_eta.isoformat()} + {delay_minutes} min total delay")
    if delay_minutes is not None and delay_kind == "REPAIR_ONLY":
        return EtaEstimate(None, "LOW", f"{delay_minutes} min repair time only; arrival delay unknown", CLARIFY_REPAIR)
    return EtaEstimate(None, "LOW", "no usable delay or arrival time", CLARIFY_NONE)


def conflicts_with_higher_source(latest_source: str) -> bool:
    """True when the current effective ETA comes from a source we trust MORE than a driver declaration."""
    return TRUST.get(latest_source, 0) > TRUST["DRIVER_DECLARED"]
