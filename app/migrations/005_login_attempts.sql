CREATE TABLE login_attempts (
    email        TEXT NOT NULL,
    ip           TEXT NOT NULL,
    attempted_at TEXT NOT NULL
);

CREATE INDEX login_attempts_by_source ON login_attempts (email, ip, attempted_at);
