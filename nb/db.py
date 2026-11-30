"""SQLite schema and connection. One file: data/network.db"""
from __future__ import annotations

import sqlite3

from .asks import ASKS_SCHEMA
from .config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    canonical_name TEXT UNIQUE NOT NULL,
    raw_names TEXT NOT NULL DEFAULT '[]',
    parent TEXT,
    industry TEXT,
    sub_industry TEXT,
    is_healthcare INTEGER NOT NULL DEFAULT 0,
    is_ai INTEGER NOT NULL DEFAULT 0,
    is_big_tech INTEGER NOT NULL DEFAULT 0,
    size_bucket TEXT,
    source TEXT,
    enriched_at TEXT
);

CREATE TABLE IF NOT EXISTS company_aliases (
    raw_key TEXT PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id)
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    url TEXT UNIQUE NOT NULL,
    first TEXT, last TEXT, full_name TEXT,
    email TEXT,
    company_raw TEXT, position_raw TEXT,
    connected_on DATE,
    company_id INTEGER REFERENCES companies(id),
    function TEXT,
    seniority TEXT,
    seniority_rank INTEGER,
    is_recruiter INTEGER NOT NULL DEFAULT 0,
    is_hiring_manager_likely INTEGER NOT NULL DEFAULT 0,
    is_colleague INTEGER NOT NULL DEFAULT 0,
    shared_background TEXT,
    title_source TEXT,
    last_seen_export DATE
);

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    title TEXT,
    is_group INTEGER NOT NULL DEFAULT 0,
    participant_urls TEXT NOT NULL DEFAULT '[]',
    msg_count INTEGER, first_at TEXT, last_at TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    person_id INTEGER REFERENCES people(id),
    direction TEXT CHECK (direction IN ('IN','OUT')),
    sent_at TEXT,
    content TEXT,
    folder TEXT,
    is_group INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_messages_person ON messages(person_id, sent_at);

CREATE TABLE IF NOT EXISTS interactions (
    person_id INTEGER PRIMARY KEY REFERENCES people(id),
    msg_total INTEGER NOT NULL DEFAULT 0,
    msg_out INTEGER NOT NULL DEFAULT 0,
    msg_in INTEGER NOT NULL DEFAULT 0,
    two_way INTEGER NOT NULL DEFAULT 0,
    first_msg_at TEXT, last_msg_at TEXT,
    last_msg_direction TEXT,
    first_msg_direction TEXT,
    threads INTEGER NOT NULL DEFAULT 0,
    group_threads INTEGER NOT NULL DEFAULT 0,
    they_initiated INTEGER NOT NULL DEFAULT 0,
    invite_direction TEXT,
    invite_note TEXT,
    invite_at TEXT,
    endorsed_me INTEGER NOT NULL DEFAULT 0,
    endorsement_skills TEXT
);

CREATE TABLE IF NOT EXISTS snapshots (
    url TEXT NOT NULL,
    export_date DATE NOT NULL,
    company_raw TEXT, position_raw TEXT,
    PRIMARY KEY (url, export_date)
);

CREATE TABLE IF NOT EXISTS exports (
    export_date DATE PRIMARY KEY,
    path TEXT, ingested_at TEXT, connections INTEGER
);

CREATE TABLE IF NOT EXISTS job_targets (
    id INTEGER PRIMARY KEY,
    source TEXT, saved_at TEXT, company_raw TEXT, company_id INTEGER,
    title TEXT, url TEXT
);

CREATE TABLE IF NOT EXISTS comment_hints (
    id INTEGER PRIMARY KEY,
    commented_at TEXT, link TEXT, message TEXT, guessed_name TEXT, person_ids TEXT
);

CREATE TABLE IF NOT EXISTS company_cache (
    raw_key TEXT PRIMARY KEY, raw_name TEXT, data TEXT NOT NULL, source TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS title_cache (
    raw_key TEXT PRIMARY KEY, raw_title TEXT, data TEXT NOT NULL, source TEXT, created_at TEXT
);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE VIRTUAL TABLE IF NOT EXISTS people_fts USING fts5(
    full_name, company, position, tags, tokenize = 'porter unicode61'
);
"""


def connect(path=None) -> sqlite3.Connection:
    path = path or DB_PATH
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    con.execute(ASKS_SCHEMA.replace("CREATE TABLE asks", "CREATE TABLE IF NOT EXISTS asks"))
    _migrate(con)
    return con


def _migrate(con: sqlite3.Connection) -> None:
    """Add columns introduced after a database was first created."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(interactions)")}
    if "first_msg_direction" not in cols:
        con.execute("ALTER TABLE interactions ADD COLUMN first_msg_direction TEXT")


def get_meta(con: sqlite3.Connection, key: str, default=None):
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(con: sqlite3.Connection, key: str, value) -> None:
    con.execute("INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)))
