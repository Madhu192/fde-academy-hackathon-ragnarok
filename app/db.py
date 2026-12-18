"""Read-only access to the claims database. The assistant never changes it (brief rule 4).

The file is opened with mode=ro and immutable=1, and every free-form query must be a single SELECT.
"""
import os
import re
import sqlite3

from . import config


class DB:
    def __init__(self, data_dir=None):
        path = os.path.abspath(os.path.join(data_dir or config.DATA_DIR, "database", "lanesure_claims.db"))
        self.conn = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA query_only = ON")

    def all(self, sql, args=()):
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        r = self.conn.execute(sql, args).fetchone()
        return dict(r) if r else None

    def safe_select(self, sql, limit=200):
        """Run a model-drafted query only if it is one read-only SELECT."""
        s = sql.strip().rstrip(";")
        if ";" in s or not re.match(r"(?is)^\s*(select|with)\b", s):
            raise ValueError("only a single SELECT is allowed")
        if re.search(r"(?i)\b(insert|update|delete|drop|alter|create|attach|detach|pragma|replace|vacuum|reindex)\b", s):
            raise ValueError("write or admin keyword in query")
        return [dict(r) for r in self.conn.execute(s).fetchmany(limit)]

    def schema(self):
        rows = self.conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall()
        return "\n".join(r["sql"] for r in rows)

    # helpers -------------------------------------------------------------
    def claim(self, claim_no):
        return self.one("SELECT * FROM claims WHERE claim_no=?", (claim_no,))

    def owner_of_claim(self, claim_no):
        r = self.one("SELECT p.customer_id FROM claims c JOIN policies p USING(policy_no) WHERE c.claim_no=?", (claim_no,))
        return r["customer_id"] if r else None

    def owner_of_policy(self, policy_no):
        r = self.one("SELECT customer_id FROM policies WHERE policy_no=?", (policy_no,))
        return r["customer_id"] if r else None

    def customer(self, cid):
        return self.one("SELECT * FROM customers WHERE customer_id=?", (cid,))

    def open_claims(self, cid):
        return self.all("""SELECT c.claim_no, c.status, c.loss_date FROM claims c JOIN policies p USING(policy_no)
                           WHERE p.customer_id=? AND c.status NOT IN ('settled','rejected') ORDER BY c.intimation_date""", (cid,))
