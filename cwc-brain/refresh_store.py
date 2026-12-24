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
    def __init__(self, detail="unavailable"):
        super().__init__("oauth_storage_unavailable")
        self.detail=detail

def _safe_reason(exc):
    msg=str(exc).lower()
    for needles, code in [(("password authentication failed","authentication failed","invalid password"),"authentication"), (("certificate verify failed","certificate verification failed","unable to get local issuer"),"tls_ca_chain"), (("root certificate file","sslrootcert"),"tls_ca_file"), (("does not match host name","does not match hostname"),"tls_hostname"), (("certificate","sslmode","ssl error"),"tls"), (("timeout","timed out"),"timeout"), (("could not translate host","name or service not known","dns"),"dns"), (("connection refused","network is unreachable"),"network"), (("invalid connection option","invalid dsn","invalid uri"),"dsn_format"), (("permission denied",),"permission")]:
        if any(n in msg for n in needles): return code
    if isinstance(exc, ImportError): return "driver_missing"
    state=getattr(exc,"sqlstate",None)
    if isinstance(state,str) and len(state)==5 and state.isalnum(): return "sqlstate_"+state
    return "database_error"

def _backend():
    dsn = os.environ.get("CWC_OAUTH_DATABASE_URL", "")
    if dsn:
        return "postgres", dsn
    if os.environ.get("CWC_OAUTH_DURABLE") == "1":
        raise RefreshUnavailable("missing_dsn")
    return "sqlite", os.environ.get("CWC_BRAIN_DB", "brain.sqlite3")

def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

@contextmanager
def _transaction():
    backend, source = _backend()
    try:
        if backend == "postgres":
            import psycopg
            import ssl
            # libpq binaries do not always resolve sslrootcert=system the same
            # way as the host. Use the actual OS CA bundle and verify the host.
            ca = ssl.get_default_verify_paths().cafile
            if not ca or not os.path.isfile(ca):
                import certifi
                ca = certifi.where()
            with psycopg.connect(source, connect_timeout=12, sslmode="verify-full",
                                 sslrootcert=ca) as db:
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
    except Exception as exc:
        # Only an allowlisted diagnostic category, never the exception or DSN.
        raise RefreshUnavailable(_safe_reason(exc)) from None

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
    except RefreshUnavailable as exc:
        return {"oauth_refresh_storage": "unavailable", "oauth_refresh_ready": False, "oauth_refresh_error": exc.detail}
