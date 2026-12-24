"""Single-use OAuth refresh grants; durable PostgreSQL in production.

Raw refresh tokens never enter the database. Only digests, client IDs, expiry.
No OpenAI calls, no fallback to ephemeral storage when durability is required.
"""
import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager

TTL = 30 * 86400

class RefreshUnavailable(RuntimeError):
    pass

def _backend():
    dsn = os.environ.get("CWC_OAUTH_DATABASE_URL", "")
    if dsn:
        return "postgres", dsn
    if os.environ.get("CWC_OAUTH_DURABLE") == "1":
        raise RefreshUnavailable("oauth_storage_unavailable")
    return "sqlite", os.environ.get("CWC_BRAIN_DB", "brain.sqlite3")

def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

@contextmanager
def _transaction():
    backend, source = _backend()
    try:
        if backend == "postgres":
            import psycopg
            with psycopg.connect(source, connect_timeout=12, sslmode="verify-full",
                                 sslrootcert="system") as db:
                db.execute("""CREATE TABLE IF NOT EXISTS public.cwc_oauth_refresh
                    (token_hash text PRIMARY KEY, client_id text NOT NULL,
                    expires double precision NOT NULL)""")
                yield db, "public.cwc_oauth_refresh", "%s"
        else:
            db = sqlite3.connect(source, timeout=15)
            try:
                with db:
                    db.execute("""CREATE TABLE IF NOT EXISTS oauth_refresh
                        (token_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, expires REAL NOT NULL)""")
                    db.execute("BEGIN IMMEDIATE")
                    yield db, "oauth_refresh", "?"
            finally:
                db.close()
    except Exception:
        # Never copy driver errors/DSNs into logs or API responses.
        raise RefreshUnavailable("oauth_storage_unavailable") from None

def issue_refresh(client_id):
    token = secrets.token_urlsafe(48)
    now = time.time()
    with _transaction() as (db, table, p):
        db.execute(f"DELETE FROM {table} WHERE expires <= {p}", (now,))
        db.execute(f"INSERT INTO {table} (token_hash,client_id,expires) VALUES ({p},{p},{p})",
                   (_digest(token), client_id, now + TTL))
    return token

def rotate_refresh(old_token, client_id):
    if not old_token or len(old_token) > 512:
        return None
    token = secrets.token_urlsafe(48)
    now = time.time()
    with _transaction() as (db, table, p):
        # PostgreSQL locks the matching row; DELETE RETURNING permits exactly
        # one concurrent caller to consume the old token. Insert is atomic.
        cursor = db.execute(f"DELETE FROM {table} WHERE token_hash={p} AND client_id={p} AND expires>{p} RETURNING token_hash",
                            (_digest(old_token), client_id, now))
        if cursor.fetchone() is None:
            return None
        db.execute(f"INSERT INTO {table} (token_hash,client_id,expires) VALUES ({p},{p},{p})",
                   (_digest(token), client_id, now + TTL))
        db.execute(f"DELETE FROM {table} WHERE expires<={p}", (now,))
    return token

def storage_status():
    try:
        backend, _ = _backend()
        with _transaction() as (db, table, _):
            db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
        return {"oauth_refresh_storage": backend, "oauth_refresh_ready": True}
    except RefreshUnavailable:
        return {"oauth_refresh_storage": "unavailable", "oauth_refresh_ready": False}
