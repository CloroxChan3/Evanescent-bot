"""Small persistent state store; no tokens or message bodies in logs."""
import json
import sqlite3
import time
from pathlib import Path


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.path.chmod(0o600)
        self.db.execute("CREATE TABLE IF NOT EXISTS entries (kind TEXT, owner TEXT, name TEXT, value TEXT, PRIMARY KEY(kind, owner, name))")
        self.db.commit()

    def put(self, kind, owner, name, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO entries VALUES (?,?,?,?)",
                            (kind, str(owner), str(name), json.dumps(value)))

    def get(self, kind, owner, name, default=None):
        row = self.db.execute("SELECT value FROM entries WHERE kind=? AND owner=? AND name=?",
                              (kind, str(owner), str(name))).fetchone()
        return json.loads(row[0]) if row else default

    def items(self, kind, owner):
        return [(name, json.loads(value)) for name, value in self.db.execute(
            "SELECT name,value FROM entries WHERE kind=? AND owner=? ORDER BY name",
            (kind, str(owner)))]

    def delete(self, kind, owner, name):
        with self.db:
            self.db.execute("DELETE FROM entries WHERE kind=? AND owner=? AND name=?",
                            (kind, str(owner), str(name)))

    def close(self):
        self.db.close()
