"""Revised-ETA rule (decision 3). Pure functions, no database, no clock. There is NO live GPS: an ETA is the plan, or what the
driver / warehouse / ops says. Repair time is NOT arrival delay, so it is never silently turned into an ETA.

  stated arrival time      -> that time (never earlier than now)                 confidence MEDIUM (LOW if approximate)
  total delay of N minutes -> max(PLAN ETA, now) + N minutes. The base is the plan, not the driver's last figure, so a repeat or a
                              correction REPLACES the earlier estimate and delays never stack. If the plan time is already in the past
                              (the truck is late against it) the delay counts from NOW: 'about 90 minutes' at 15:46 means about 17:16,
                              never 15:46 (the bug found when the first rule was plan + N with a floor of now)   confidence MEDIUM (LOW if approximate)
  repair time only         -> NO ETA: ask whether it is the total delay or extra driving follows
  nothing usable           -> NO ETA: ask

Source-trust order when sources conflict (highest wins; a lower source never silently overwrites a higher one):
  OPERATIONS_OVERRIDE > WAREHOUSE_ESTIMATE (gate check-in / yard) > DRIVER_DECLARED > ORIGINAL_PLAN
Reason: ops and the warehouse see the yard and the dock; a driver only knows their own truck; the plan is oldest."""
import re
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
    mismatch: bool = False        # a FRESH position disagrees with the driver's claim by more than the threshold (fleet.py); never decides a slot


def revise_eta(plan_eta: datetime, now: datetime, *, delay_minutes: int | None = None, delay_kind: str | None = None,
               stated_eta: datetime | None = None, approximate: bool = False) -> EtaEstimate:
    conf = "LOW" if approximate else "MEDIUM"
    if stated_eta is not None:
        return EtaEstimate(max(stated_eta, now), conf, f"driver stated arrival {stated_eta.isoformat()}")
    if delay_minutes is not None and delay_kind == "TOTAL_DELAY":
        base = max(plan_eta, now)
        eta = base + timedelta(minutes=delay_minutes)
        label = "plan ETA" if base == plan_eta else "now (the plan time has passed)"
        return EtaEstimate(eta, conf, f"{label} {base.isoformat()} + {delay_minutes} min total delay")
    if delay_minutes is not None and delay_kind == "REPAIR_ONLY":
        return EtaEstimate(None, "LOW", f"{delay_minutes} min repair time only; arrival delay unknown", CLARIFY_REPAIR)
    return EtaEstimate(None, "LOW", "no usable delay or arrival time", CLARIFY_NONE)


def conflicts_with_higher_source(latest_source: str) -> bool:
    """True when the current effective ETA comes from a source we trust MORE than a driver declaration."""
    return TRUST.get(latest_source, 0) > TRUST["DRIVER_DECLARED"]


_NUM = r"(\d+(?:[.,]\d+)?|an?|one|two|three|four|half)"
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4}
_HOURS = re.compile(rf"\b{_NUM}\s*(?:hours?|hrs?|hr|h)\b", re.I)
_MINS = re.compile(r"\b(\d+)\s*(?:minutes?|mins?)\b", re.I)   # no bare "m": "500 m from the gate" is metres


def parse_delay_minutes(text: str) -> int | None:
    """The ONE duration in the driver's own words, in minutes ('90 minutes', '1.5 hours', 'an hour', 'half an hour', '1 hour 30 minutes'), or None when
    there is none or there are several (ambiguous: the model's reading is then used and the assistant should ask). Code reads the number, so
    the model cannot mis-convert '1.5 hours'. Clock times ('7 pm') are not durations."""
    low = (text or "").lower()
    if re.search(r"\bhalf (?:an? )?hour\b|\bhalf-hour\b", low) and not re.search(r"\d", low):
        return 30
    if re.search(r"\b(?:an? |one )hour and (?:a )?half\b", low):
        return 90
    found = []
    hours = [(m.start(), m.group(1)) for m in _HOURS.finditer(low)]
    mins = [m for m in _MINS.finditer(low)]
    for _, raw in hours:
        raw = raw.replace(",", ".")
        if raw == "half":
            return None
        found.append(float(_WORDS.get(raw, raw if raw.replace(".", "").isdigit() else 0)) * 60)
    for m in mins:
        found.append(float(m.group(1)))
    if len(hours) == 1 and len(mins) == 1 and hours[0][0] < mins[0].start():   # '1 hour 30 minutes' is one duration; 'repair 30 minutes ... 2 hours total' is two
        h, m = hours[0], mins[0]
        between = low[h[0]:m.start()]
        if len(between) < 25 and not re.search(r"[.;?!]|repair|total|then|after", between):
            found = [found[0] + found[1]]
    if len(found) != 1 or found[0] <= 0 or found[0] > 1440:
        return None
    return int(round(found[0]))


def _ceil_minute(t: datetime) -> datetime:
    t0 = t.replace(second=0, microsecond=0)
    return t0 if t0 == t else t0 + timedelta(minutes=1)


def apply_position(est: EtaEstimate, pc, now: datetime) -> EtaEstimate:
    """Cross-check a revised ETA against the driver's position (class guidance item 8). `pc` is a fleet.PositionEta or None. Only the ETA, its CONFIDENCE and a MISMATCH flag change; this
    never selects, holds or moves a slot (the scheduler and the capacity layer do not import fleet.py).
      no position                    -> unchanged
      fresh and within tolerance     -> confidence HIGH (stays LOW if the driver said 'around')
      fresh and a mismatch           -> confidence LOW, flag set, and when the position says LATER the ETA is corrected to the position's arrival (never EARLIER: a position is never
                                        a reason to promise an earlier arrival than the driver stated)
      stale                          -> confidence LOW (an old point cannot correct anything); the ETA is unchanged"""
    if pc is None or est.eta is None:
        return est
    if not pc.fresh:
        return EtaEstimate(est.eta, "LOW", est.basis + " | the position is stale, so the claim could not be checked", est.question, False)
    if pc.mismatch:
        corrected = max(est.eta, _ceil_minute(pc.eta_arrival), now) if pc.gap_min > 0 else est.eta     # whole minutes: the stored time has no fraction, so a replay compares equal (idempotency)
        how = "corrected to the position-based arrival" if corrected != est.eta else "kept (the position says earlier, which never moves an ETA earlier)"
        return EtaEstimate(corrected, "LOW", est.basis + f" | MISMATCH: the position is {abs(pc.gap_min)} min {'later' if pc.gap_min > 0 else 'earlier'} than the claim; ETA {how}", est.question, True)
    return EtaEstimate(est.eta, "LOW" if est.confidence == "LOW" else "HIGH", est.basis + " | the position agrees with the claim", est.question, False)
