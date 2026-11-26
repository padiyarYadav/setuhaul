"""Fleet map and position-based ETA. PLAIN CODE: haversine, speed, buffers; no model, no paid API, no routing service. The supplied data has no GPS, so positions are SIMULATED or
shared by the driver. What a position may do: (1) show the vehicle to operations, (2) give a position-based ETA that CROSS-CHECKS the driver's claim and feeds the revised-ETA rule
(eta.py) as a confidence and a mismatch flag (and the corrected ETA when the position is fresh and disagrees). What it may NOT do: choose, hold, book or move a slot: the scheduler
and capacity layer never import this module (a test pins that). Straight-line distance understates a road route: the default speed (40 km/h) is an average, not a measurement.

  eta by position (arrival at the gate) = now + distance / average speed;  ETA by position (shown) = that + gate entry + loading/unloading buffer
  declared ETA (shown) = max(declared, now) + the same gate entry and buffer, so the two are compared like for like
  confidence: HIGH = fresh position and within tolerance; LOW = stale position, or a mismatch above the threshold (default 20 minutes)"""
from __future__ import annotations

import math
import random
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

import config
import db
import redact
import scheduler as sc
import trips

# Approximate public city and facility coordinates (the supplied data has none): SIMULATION inputs, labelled SIMULATED on every screen.
FACILITIES = {"FAC-JAI-01": (26.9124, 75.7873), "FAC-GGN-01": (28.4595, 77.0266)}
CITIES = {"Noida": (28.5355, 77.3910), "Ahmedabad": (23.0225, 72.5714), "Ajmer": (26.4499, 74.6399), "Bhiwadi": (28.2100, 76.8600), "Dausa": (26.8940, 76.5600),
          "Delhi": (28.6139, 77.2090), "Ghaziabad": (28.6692, 77.4538), "Jhunjhunu": (28.1250, 75.3980), "Jodhpur": (26.2389, 73.0243), "Kota": (25.2138, 75.8648),
          "Ludhiana": (30.9010, 75.8573), "Manesar": (28.3540, 76.9366), "Mumbai": (19.0760, 72.8777), "Neemrana": (27.9880, 76.3880), "Udaipur": (24.5854, 73.7125)}
EARTH_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def log_round(x: float) -> float:
    """Positions in logs and traces are rounded to 2 decimals (about 1 km): never an exact position."""
    return round(x, 2)


@dataclass(frozen=True)
class PositionEta:
    distance_km: float
    eta_arrival: datetime           # at the gate: now + distance / average speed
    eta_position: datetime          # shown: arrival + gate entry + buffer
    eta_declared: datetime          # shown: max(declared, now) + the same gate entry and buffer
    gap_min: int                    # position minus declared, minutes (positive: the position says LATER)
    fresh: bool
    mismatch: bool
    confidence: str                 # HIGH | LOW


def unload_minutes(conn: sqlite3.Connection, shipment_id: str) -> int:
    r = conn.execute("SELECT expected_unload_min FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    return int(r[0]) if r and r[0] else config.unload_buffer_min()


def facility_coords(conn: sqlite3.Connection, facility_id: str) -> tuple[float, float] | None:
    return FACILITIES.get(facility_id)


def latest_position(conn: sqlite3.Connection, driver_id: str, now: datetime) -> sqlite3.Row | None:
    """The driver's newest point that is not in the future of the demo clock."""
    return conn.execute("SELECT * FROM driver_positions WHERE driver_id=? AND recorded_at<=? ORDER BY recorded_at DESC, position_id DESC LIMIT 1", (driver_id, db.iso(now))).fetchone()


def compute(pos: sqlite3.Row, facility: tuple[float, float], declared_eta: datetime, now: datetime, unload_min: int) -> PositionEta:
    dist = haversine_km(pos["lat"], pos["lon"], facility[0], facility[1])
    arrival = now + timedelta(hours=dist / config.avg_speed_kmh())
    buf = timedelta(minutes=config.gate_entry_min() + unload_min)
    shown_pos = arrival + buf
    shown_decl = max(declared_eta, now) + buf
    gap = int(round((shown_pos - shown_decl).total_seconds() / 60))
    fresh = (now - sc._dt(pos["recorded_at"])) <= timedelta(minutes=config.position_fresh_min())
    mismatch = fresh and abs(gap) > config.eta_mismatch_min()
    return PositionEta(round(dist, 1), arrival, shown_pos, shown_decl, gap, fresh, mismatch, "HIGH" if (fresh and not mismatch) else "LOW")


def position_check(conn: sqlite3.Connection, driver_id: str, shipment_id: str, declared_eta: datetime, now: datetime) -> PositionEta | None:
    """For the revised-ETA rule: the cross-check of a declared ETA against the driver's latest position, or None when there is no position or no known facility."""
    pos = latest_position(conn, driver_id, now)
    sh = conn.execute("SELECT destination_facility_id FROM shipments WHERE shipment_id=?", (shipment_id,)).fetchone()
    fac = facility_coords(conn, sh["destination_facility_id"]) if sh else None
    if pos is None or fac is None:
        return None
    return compute(pos, fac, declared_eta, now, unload_minutes(conn, shipment_id))


# ---- writing positions ---------------------------------------------------------------------------------------------------------------------------
class Rejected(ValueError):
    """A shared position that is refused; `.code` is a short reason for the driver."""
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _prune(conn: sqlite3.Connection, driver_id: str) -> None:
    conn.execute("DELETE FROM driver_positions WHERE driver_id=? AND position_id NOT IN (SELECT position_id FROM driver_positions WHERE driver_id=? ORDER BY recorded_at DESC, position_id DESC LIMIT ?)",
                 (driver_id, driver_id, config.positions_keep()))


def store(conn: sqlite3.Connection, driver_id: str, lat: float, lon: float, recorded_at: datetime, source: str) -> None:
    """Insert one point and prune to the latest N, in one transaction."""
    with db.immediate(conn):
        _insert_tx(conn, driver_id, lat, lon, recorded_at, source)


def _insert_tx(conn, driver_id, lat, lon, recorded_at, source) -> None:
    conn.execute("INSERT INTO driver_positions(driver_id,lat,lon,recorded_at,source) VALUES (?,?,?,?,?)", (driver_id, lat, lon, db.iso(recorded_at), source))
    _prune(conn, driver_id)


def submit_shared(conn: sqlite3.Connection, driver_id: str, lat: float, lon: float, recorded_at: datetime, now: datetime) -> None:
    """Validate against the previous point and insert in ONE transaction, so two parallel posts cannot both pass the speed-jump check against the same previous point."""
    with db.immediate(conn):
        validate_shared(conn, driver_id, lat, lon, recorded_at, now)
        _insert_tx(conn, driver_id, lat, lon, recorded_at, "DRIVER_SHARED")


def validate_shared(conn: sqlite3.Connection, driver_id: str, lat: float, lon: float, recorded_at: datetime, now: datetime) -> None:
    """Raises Rejected. Order: range, finite, stale or future, speed jump against the driver's previous point."""
    if not (isinstance(lat, (int, float)) and isinstance(lon, (int, float))) or not (math.isfinite(lat) and math.isfinite(lon)):
        raise Rejected("NOT_A_NUMBER")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise Rejected("OUT_OF_RANGE")
    if recorded_at.tzinfo is None:
        raise Rejected("NO_TIMEZONE")
    if now - recorded_at > timedelta(minutes=config.position_max_age_min()):
        raise Rejected("STALE")
    if recorded_at - now > timedelta(minutes=1):
        raise Rejected("IN_THE_FUTURE")
    prev = conn.execute("SELECT lat, lon, recorded_at FROM driver_positions WHERE driver_id=? ORDER BY recorded_at DESC, position_id DESC LIMIT 1", (driver_id,)).fetchone()
    if prev is not None:
        dt_h = (recorded_at - sc._dt(prev["recorded_at"])).total_seconds() / 3600
        dist = haversine_km(prev["lat"], prev["lon"], lat, lon)
        if dt_h < 0:
            raise Rejected("OLDER_THAN_LAST")               # earlier than the newest stored point: refused
        if dt_h == 0:
            if dist > 0.1:
                raise Rejected("OLDER_THAN_LAST")           # the same instant somewhere else: refused
        elif dt_h > 0 and dist / dt_h > config.max_speed_jump_kmh():
            raise Rejected("SPEED_JUMP")


# ---- the simulator (deterministic) -----------------------------------------------------------------------------------------------------------------
def _route_point(origin: tuple[float, float], dest: tuple[float, float], progress: float) -> tuple[float, float]:
    return origin[0] + (dest[0] - origin[0]) * progress, origin[1] + (dest[1] - origin[1]) * progress


def tracked_shipments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """One trip per driver: the earliest-departing active trip (IN_TRANSIT, WAITING, IN_DOCK by default, config)."""
    st = config.active_trip_statuses()
    rows = conn.execute(f"SELECT s.*, d.phone, v.vehicle_id AS veh FROM shipments s JOIN drivers d ON d.driver_id=s.driver_id LEFT JOIN vehicles v ON v.vehicle_id=s.vehicle_id "
                        f"WHERE s.current_status IN ({','.join('?' * len(st))}) AND d.driver_status='ACTIVE' ORDER BY s.driver_id, s.planned_departure_ts, s.shipment_id", st).fetchall()
    seen, out = set(), []
    for r in rows:
        if r["driver_id"] not in seen:
            seen.add(r["driver_id"])
            out.append(r)
    return out


def simulated_point(sh: sqlite3.Row, declared_eta: datetime, now: datetime, seed: int) -> tuple[float, float] | None:
    """Where a driver is on the demo clock (SIMULATED, deterministic for a given seed, driver and time): on the straight line from the origin city to the facility, at the point from which
    the average speed would take them to the facility at `declared ETA + a seeded error`. The error is small for about 70% of drivers (within 10 minutes), BEHIND by 35 to 120 minutes for
    about 20% and AHEAD by 30 to 90 for about 10%, so the map shows a believable mix of on-time, late and mismatched vehicles. A driver whose status is WAITING or IN_DOCK is at the facility
    (a few hundred metres off, seeded). Straight lines understate roads: this is a demonstration of the calculation, not of routing."""
    fac = FACILITIES.get(sh["destination_facility_id"])
    if fac is None:
        return None
    rnd = random.Random(f"{seed}:{sh['driver_id']}")
    kind, jitter = rnd.random(), (rnd.uniform(-0.004, 0.004), rnd.uniform(-0.004, 0.004))
    err_min = rnd.uniform(-10, 10) if kind < 0.7 else (rnd.uniform(35, 120) if kind < 0.9 else -rnd.uniform(30, 90))
    if sh["current_status"] in ("WAITING", "IN_DOCK"):
        return fac[0] + jitter[0], fac[1] + jitter[1]
    origin = CITIES.get(sh["origin_city"])
    if origin is None:   # an origin we have no coordinates for: a seeded point about 120 to 200 km from the facility
        ang = rnd.random() * 2 * math.pi
        km = 120 + rnd.random() * 80
        origin = (fac[0] + (km / 111.0) * math.cos(ang), fac[1] + (km / 111.0) * math.sin(ang))
    total = haversine_km(origin[0], origin[1], fac[0], fac[1])
    eta_sim = max(now, declared_eta + timedelta(minutes=err_min))
    remaining = min(total, (eta_sim - now).total_seconds() / 3600 * config.avg_speed_kmh())
    progress = 1.0 - (remaining / total if total > 0 else 0.0)
    lat, lon = _route_point(origin, fac, progress)
    return lat + jitter[0] * (1 - progress), lon + jitter[1] * (1 - progress)


def simulate(conn: sqlite3.Connection, now: datetime, seed: int = 7) -> int:
    """Write one SIMULATED point per tracked driver at the demo clock. Idempotent per instant: the same (driver, time) is not written twice. Returns the number written."""
    n = 0
    for sh in tracked_shipments(conn):
        last = latest_position(conn, sh["driver_id"], now)
        if last is not None and last["source"] == "DRIVER_SHARED" and (now - sc._dt(last["recorded_at"])) <= timedelta(minutes=config.position_fresh_min()):
            continue                      # a real shared position wins while it is fresh
        pt = simulated_point(sh, sc.effective_eta(conn, sh["shipment_id"])[0], now, seed)
        if pt is None:
            continue
        if conn.execute("SELECT 1 FROM driver_positions WHERE driver_id=? AND recorded_at=? AND source='SIMULATED'", (sh["driver_id"], db.iso(now))).fetchone():
            continue
        store(conn, sh["driver_id"], pt[0], pt[1], now, "SIMULATED")
        n += 1
    return n


def ensure_driver_position(conn: sqlite3.Connection, driver_id: str, now: datetime, seed: int = 7) -> bool:
    """Demo only (config SETUHAUL_SIMULATE_POSITIONS): make sure ONE driver has a fresh SIMULATED point when their conversation needs it, so the cross-check does not depend on
    someone having opened the ops map in the last 10 minutes. A fresh point (simulated or shared) is left alone. Safe inside a transaction."""
    if not config.simulate_positions():
        return False
    last = latest_position(conn, driver_id, now)
    if last is not None and (now - sc._dt(last["recorded_at"])) <= timedelta(minutes=config.position_fresh_min()):
        return False
    for sh in tracked_shipments(conn):
        if sh["driver_id"] != driver_id:
            continue
        pt = simulated_point(sh, sc.effective_eta(conn, sh["shipment_id"])[0], now, seed)
        if pt is None or conn.execute("SELECT 1 FROM driver_positions WHERE driver_id=? AND recorded_at=?", (driver_id, db.iso(now))).fetchone():
            return False
        if conn.in_transaction:
            _insert_tx(conn, driver_id, pt[0], pt[1], now, "SIMULATED")
        else:
            store(conn, driver_id, pt[0], pt[1], now, "SIMULATED")
        return True
    return False


def ensure_simulated(conn: sqlite3.Connection, now: datetime, max_age_s: int = 30) -> int:
    """Called when the ops map is opened: a new simulated point only when the newest simulated point is older than `max_age_s` seconds of the demo clock."""
    newest = conn.execute("SELECT max(recorded_at) FROM driver_positions WHERE source='SIMULATED'").fetchone()[0]
    if newest is not None and (now - sc._dt(newest)).total_seconds() < max_age_s:
        return 0
    return simulate(conn, now)


# ---- the ops view ------------------------------------------------------------------------------------------------------------------------------------
def _facility_name(conn: sqlite3.Connection, fid: str) -> str:
    r = conn.execute("SELECT facility_name FROM facilities WHERE facility_id=?", (fid,)).fetchone()
    return r[0] if r else fid


def snapshot(conn: sqlite3.Connection, now: datetime) -> dict:
    """What the ops map shows. ONLY drivers with a trip in progress. Phones are masked; there is no free text and no model anywhere in this function."""
    rows = []
    for sh in tracked_shipments(conn):
        fac_id = sh["destination_facility_id"]
        fac = facility_coords(conn, fac_id)
        declared = sc.effective_eta(conn, sh["shipment_id"])
        pos = latest_position(conn, sh["driver_id"], now)
        nxt = conn.execute("SELECT o.shipment_id, o.destination_facility_id FROM shipments o WHERE o.vehicle_id=? AND o.shipment_id<>? AND o.current_status IN ('ASSIGNED','WAITING') "
                           "AND o.actual_departure_ts IS NULL AND o.planned_departure_ts > ? ORDER BY o.planned_departure_ts LIMIT 1", (sh["vehicle_id"], sh["shipment_id"], sh["planned_departure_ts"])).fetchone()
        appt = conn.execute("SELECT s.slot_start_ts FROM appointments a JOIN appointment_slots s ON s.slot_id=a.slot_id WHERE a.shipment_id=? AND a.is_current=1 "
                            "AND a.appointment_status IN ('PENDING_CONFIRMATION','CONFIRMED')", (sh["shipment_id"],)).fetchone()
        row = {"shipment_id": sh["shipment_id"], "driver_id": sh["driver_id"], "driver_phone": redact.mask_phone(sh["phone"]), "status": sh["current_status"], "facility_id": fac_id,
               "facility_name": _facility_name(conn, fac_id), "next_shipment": (f"{nxt['shipment_id']} ({_facility_name(conn, nxt['destination_facility_id'])})" if nxt else None),
               "eta_declared_source": declared[1], "has_position": pos is not None, "position": None, "distance_km": None, "eta_position": None, "eta_declared": None, "arrival_position": None, "arrival_declared": None, "gap_min": None,
               "confidence": None, "mismatch": False, "stale": False, "late": False, "source": None, "recorded_at": None,
               "buffers": {"gate_entry_min": config.gate_entry_min(), "unload_min": unload_minutes(conn, sh["shipment_id"])}, "speed_kmh": config.avg_speed_kmh()}
        if pos is not None and fac is not None:
            pe = compute(pos, fac, declared[0], now, unload_minutes(conn, sh["shipment_id"]))
            row.update({"position": {"lat": round(pos["lat"], 4), "lon": round(pos["lon"], 4)}, "distance_km": pe.distance_km, "eta_position": pe.eta_position.isoformat(),
                        "eta_declared": pe.eta_declared.isoformat(), "arrival_position": pe.eta_arrival.isoformat(), "arrival_declared": max(declared[0], now).isoformat(), "gap_min": pe.gap_min, "confidence": pe.confidence, "mismatch": pe.mismatch, "stale": not pe.fresh,
                        "source": pos["source"], "recorded_at": pos["recorded_at"]})
            if appt:
                row["late"] = (pe.eta_arrival + timedelta(minutes=sc.GATE_TO_DOCK_MIN.get(fac_id[4:7], 15))) > sc._dt(appt["slot_start_ts"]) if pe.fresh else False
        elif appt:
            row["late"] = (max(declared[0], now) + timedelta(minutes=sc.GATE_TO_DOCK_MIN.get(fac_id[4:7], 15))) > sc._dt(appt["slot_start_ts"])
        rows.append(row)
    facilities = [{"facility_id": k, "name": _facility_name(conn, k), "lat": v[0], "lon": v[1]} for k, v in FACILITIES.items()]
    tracked = len(rows)
    with_pos = [r for r in rows if r["has_position"]]
    # the three groups are EXCLUSIVE and add up to `tracked`: a mismatch is counted as a mismatch only (it may also be late), then late, else on time
    stats = {"tracked": tracked, "on_time": sum(1 for r in rows if not r["late"] and not r["mismatch"]), "late": sum(1 for r in rows if r["late"] and not r["mismatch"]), "mismatch": sum(1 for r in rows if r["mismatch"]),
             "without_position": tracked - len(with_pos)}
    return {"now": now.isoformat(), "simulated": any(r["source"] == "SIMULATED" for r in rows), "stats": stats, "facilities": facilities, "drivers": rows,
            "assumptions": {"avg_speed_kmh": config.avg_speed_kmh(), "gate_entry_min": config.gate_entry_min(), "mismatch_min": config.eta_mismatch_min(), "fresh_min": config.position_fresh_min()}}
