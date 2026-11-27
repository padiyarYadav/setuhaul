-- Staff logins (warehouse, ops, admin) created from the admin Data screen. Idempotent; applied at every start on the WORK copy only.
-- Only a salted scrypt hash is stored, never a password. The permanent break-glass admin is ADMIN_PASSWORD (environment), NOT a row here.
-- scripts/reset_demo.py copies these rows across a reset, so staff do not have to be recreated before every rehearsal.
CREATE TABLE IF NOT EXISTS staff_users (
    username       TEXT PRIMARY KEY CHECK (length(username) BETWEEN 1 AND 40),
    role           TEXT NOT NULL CHECK (role IN ('warehouse','ops','admin')),
    password_salt  TEXT NOT NULL,
    password_hash  TEXT NOT NULL,
    active         INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
    created_by     TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    last_login_at  TEXT
);
