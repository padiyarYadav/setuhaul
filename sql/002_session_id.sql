-- One conversation per (session, trip): the login session id is stored on the thread. Nullable, so the supplied history and threads made without a
-- session keep working. The ALTER is not idempotent in SQLite: db.apply_migrations ignores 'duplicate column name' per statement, so this file is safe to re-run
-- (it runs at every start, so a fresh deploy or an old volume both end up with the column). Work copy only: the supplied database file is never touched.
ALTER TABLE chat_threads ADD COLUMN session_id TEXT;
CREATE INDEX IF NOT EXISTS ix_threads_driver_session_trip ON chat_threads(driver_id, session_id, shipment_id);
