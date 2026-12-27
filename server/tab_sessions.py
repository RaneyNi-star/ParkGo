"""Revocable, expiring server sessions for independently authenticated browser tabs."""
import hashlib
import secrets
import sqlite3
import time
from pathlib import Path


class TabSessionStore:
    def __init__(self, path):
        self.path = Path(path)

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE IF NOT EXISTS tab_session ("
                     "token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, "
                     "portal TEXT NOT NULL, expires_at REAL NOT NULL)")
        return conn

    @staticmethod
    def token_hash(token):
        return hashlib.sha256(token.encode('utf-8')).hexdigest()

    def issue(self, user_id, portal, expires_at=None):
        token = secrets.token_urlsafe(32)
        expires_at = expires_at if expires_at is not None else time.time() + 8 * 3600
        conn = self.connect()
        try:
            with conn:
                conn.execute("DELETE FROM tab_session WHERE expires_at <= ?", (time.time(),))
                conn.execute("INSERT INTO tab_session VALUES (?, ?, ?, ?)",
                             (self.token_hash(token), user_id, portal, expires_at))
        finally:
            conn.close()
        return token, expires_at

    def lookup(self, token, portal):
        if not token or len(token) > 128:
            return None
        conn = self.connect()
        try:
            row = conn.execute("SELECT user_id, portal, expires_at FROM tab_session "
                               "WHERE token_hash=? AND portal=? AND expires_at>?",
                               (self.token_hash(token), portal, time.time())).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def revoke(self, token):
        if not token:
            return
        conn = self.connect()
        try:
            with conn:
                conn.execute("DELETE FROM tab_session WHERE token_hash=?", (self.token_hash(token),))
        finally:
            conn.close()
