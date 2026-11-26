-- Fleet map (positions). The supplied data has NO GPS: positions here are SIMULATED (scripts/simulate_positions.py, a seeded deterministic simulator) or shared by the driver
-- (POST /driver/position). Idempotent (CREATE ... IF NOT EXISTS), applied at every start on the WORK copy only: the supplied database file is never touched.
-- Only the latest N points per driver are kept (config SETUHAUL_POSITIONS_KEEP), pruned on write.
CREATE TABLE IF NOT EXISTS driver_positions (
    position_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    driver_id    TEXT NOT NULL REFERENCES drivers(driver_id),
    lat          REAL NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lon          REAL NOT NULL CHECK (lon BETWEEN -180 AND 180),
    recorded_at  TEXT NOT NULL,
    source       TEXT NOT NULL CHECK (source IN ('SIMULATED','DRIVER_SHARED'))
);
CREATE INDEX IF NOT EXISTS ix_positions_driver_time ON driver_positions(driver_id, recorded_at);
