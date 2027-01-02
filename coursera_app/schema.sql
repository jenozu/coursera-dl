CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT NOT NULL,
    title       TEXT,
    types_json  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'crawling', 'downloading', 'done',
                                  'done_with_errors', 'failed', 'cancelled', 'interrupted')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    started_at  TEXT,
    finished_at TEXT,
    error_code  TEXT,
    error_msg   TEXT,
    -- chosen files as a JSON list of items.url_hash values; NULL means every file of the types
    items_json  TEXT
);

-- No URL column: signed addresses are never stored. url_hash is a secret-free identifier.
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id      INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    url_hash    TEXT NOT NULL,
    rel_path    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'downloading', 'done', 'skipped',
                                  'failed', 'cancelled', 'interrupted')),
    bytes_done  INTEGER NOT NULL DEFAULT 0,
    bytes_total INTEGER,
    attempts    INTEGER NOT NULL DEFAULT 0,
    error_code  TEXT,
    UNIQUE (job_id, rel_path)
);

CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL DEFAULT (datetime('now')),
    level   TEXT NOT NULL,
    job_id  INTEGER,
    message TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_items_job ON items(job_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
-- Backstop for "one running job per course"; the single worker is the first line.
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_running_slug ON jobs(slug)
    WHERE status IN ('crawling', 'downloading');
