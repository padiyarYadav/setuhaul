-- Minimal schema addition (work copy only; the supplied DB is never edited).
-- Why a new table and not a new appointments status: appointments.appointment_status has a CHECK
-- that cannot be altered in SQLite without a table rebuild, and the supplied schema stays intact.
-- A hold is a short-lived reservation (TTL, one driver) that is NOT a confirmed booking.
-- Timestamps are ISO-8601 text with +05:30, like the rest of the DB. `now` is always passed in by code.
CREATE TABLE IF NOT EXISTS slot_holds (
    hold_id          TEXT PRIMARY KEY,
    slot_id          TEXT NOT NULL REFERENCES appointment_slots(slot_id),
    shipment_id      TEXT NOT NULL REFERENCES shipments(shipment_id),
    driver_id        TEXT NOT NULL REFERENCES drivers(driver_id),
    hold_status      TEXT NOT NULL DEFAULT 'HELD'
        CHECK (hold_status IN ('HELD','CONFIRMED','RELEASED','EXPIRED')),
    idempotency_key  TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    hold_expires_at  TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    appointment_id   TEXT REFERENCES appointments(appointment_id),
    CHECK (hold_expires_at > created_at),
    CHECK (hold_status <> 'CONFIRMED' OR appointment_id IS NOT NULL)
);
-- One live hold per slot (the compare-and-swap that stops two drivers holding the same slot).
CREATE UNIQUE INDEX IF NOT EXISTS ux_active_hold_per_slot
    ON slot_holds(slot_id) WHERE hold_status = 'HELD';
-- One live hold per shipment (a new hold replaces the previous one; code releases the old one first).
CREATE UNIQUE INDEX IF NOT EXISTS ux_active_hold_per_shipment
    ON slot_holds(shipment_id) WHERE hold_status = 'HELD';
-- Replay of the same request with the same key can never create a second hold.
-- Scoped per driver so one driver's key can never collide with, or replay, another driver's hold.
CREATE UNIQUE INDEX IF NOT EXISTS ux_hold_idempotency_key
    ON slot_holds(driver_id, idempotency_key);
-- A confirmed hold maps to exactly one appointment.
CREATE UNIQUE INDEX IF NOT EXISTS ux_hold_appointment
    ON slot_holds(appointment_id) WHERE appointment_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_slot_holds_expiry
    ON slot_holds(hold_status, hold_expires_at);
