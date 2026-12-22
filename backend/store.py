"""Local persistence for verified trip drafts and confirmed snapshots."""

import hashlib
import hmac
import json
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


class Conflict(Exception):
    pass


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plans (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    trip_id TEXT NOT NULL, revision INTEGER NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY(trip_id,revision)
                );
                CREATE TABLE IF NOT EXISTS confirmations (
                    trip_id TEXT NOT NULL, revision INTEGER NOT NULL, preferred_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    PRIMARY KEY(trip_id,revision,preferred_id)
                );
                CREATE TABLE IF NOT EXISTS provenance (
                    trip_id TEXT PRIMARY KEY, body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS local_settings (
                    name TEXT PRIMARY KEY, value BLOB NOT NULL
                );
                INSERT OR IGNORE INTO revisions
                    SELECT id,revision,body FROM drafts;
            """)
            db.execute(
                "INSERT OR IGNORE INTO local_settings VALUES (?,?)",
                ("extraction_receipt_key", secrets.token_bytes(32)),
            )
            self._receipt_key = db.execute(
                "SELECT value FROM local_settings WHERE name=?",
                ("extraction_receipt_key",),
            ).fetchone()[0]

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, body, provenance=None):
        identity = uuid4().hex
        with self.connect() as db:
            db.execute(
                "INSERT INTO drafts VALUES (?, 1, ?)", (identity, json.dumps(body))
            )
            db.execute(
                "INSERT INTO revisions VALUES (?,1,?)", (identity, json.dumps(body))
            )
            if provenance is not None:
                db.execute(
                    "INSERT INTO provenance VALUES (?,?)",
                    (identity, json.dumps(provenance)),
                )
        return identity, 1

    def sign_extraction(self, metadata):
        source = {name: value for name, value in metadata.items() if name != "receipt"}
        encoded = json.dumps(
            source,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        # Domain separation permits explicit receipt version changes later.
        digest = hmac.new(
            self._receipt_key, b"travelrescue/extraction/v1\0" + encoded, hashlib.sha256
        ).hexdigest()
        return {**source, "receipt": digest}

    def authentic_extraction(self, metadata):
        receipt = metadata.get("receipt")
        if (
            not isinstance(receipt, str)
            or len(receipt) != 64
            or any(c not in "0123456789abcdef" for c in receipt)
        ):
            return False
        try:
            expected = self.sign_extraction(metadata)["receipt"]
        except (ValueError, TypeError, UnicodeError):
            return False
        return hmac.compare_digest(expected, receipt)

    def read(self, identity):
        with self.connect() as db:
            row = db.execute(
                "SELECT revision,body FROM drafts WHERE id=?", (identity,)
            ).fetchone()
        if row is None:
            raise KeyError(identity)
        return row[0], json.loads(row[1])

    def update(self, identity, revision, body):
        with self.connect() as db:
            cursor = db.execute(
                "UPDATE drafts SET revision=revision+1, body=? WHERE id=? AND revision=?",
                (json.dumps(body), identity, revision),
            )
            if cursor.rowcount != 1:
                raise Conflict("This trip has changed. Reload the current revision.")
            db.execute(
                "INSERT INTO revisions VALUES (?,?,?)",
                (identity, revision + 1, json.dumps(body)),
            )
        return revision + 1

    def confirm(self, identity, revision, snapshot):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT revision FROM drafts WHERE id=?", (identity,)
            ).fetchone()
            if not row or row[0] != revision:
                raise Conflict("This trip has changed. Review the updated plan.")
            selection = snapshot["selected"]["id"]
            existing = db.execute(
                "SELECT plans.body FROM confirmations JOIN plans ON plans.id=confirmations.plan_id "
                "WHERE trip_id=? AND revision=? AND preferred_id=?",
                (identity, revision, selection),
            ).fetchone()
            if existing:
                return json.loads(existing[0])
            history = self._history(db, identity, revision)
            source = db.execute(
                "SELECT body FROM provenance WHERE trip_id=?", (identity,)
            ).fetchone()
            extracted = json.loads(source[0]) if source else None
            if extracted is not None:
                source_provenance = (
                    "server-issued extraction receipt"
                    if self.authentic_extraction(extracted)
                    else "client-provided extraction snapshot"
                )
            else:
                source_provenance = "verified trip data supplied by traveller"
            plan_id = uuid4().hex
            snapshot = {
                **snapshot,
                "plan_id": plan_id,
                "revision_history": history,
                "original_request": history[0]["request"],
                "source_extraction": (
                    {k: v for k, v in extracted.items() if k != "receipt"}
                    if extracted is not None
                    else None
                ),
                "source_provenance": source_provenance,
                "history_complete": history[0]["revision"] == 1,
            }
            db.execute(
                "INSERT INTO plans VALUES (?,?)", (plan_id, json.dumps(snapshot))
            )
            db.execute(
                "INSERT INTO confirmations VALUES (?,?,?,?)",
                (identity, revision, selection, plan_id),
            )
        return snapshot

    @staticmethod
    def _history(db, identity, revision):
        rows = db.execute(
            "SELECT revision,body FROM revisions WHERE trip_id=? AND revision<=? ORDER BY revision",
            (identity, revision),
        ).fetchall()
        return [{"revision": rev, "request": json.loads(raw)} for rev, raw in rows]

    def history(self, identity, revision):
        with self.connect() as db:
            return self._history(db, identity, revision)

    def export(self, identity):
        with self.connect() as db:
            row = db.execute(
                "SELECT body FROM plans WHERE id=?", (identity,)
            ).fetchone()
        if row is None:
            raise KeyError(identity)
        return json.loads(row[0])

    def list_plans(self):
        with self.connect() as db:
            rows = db.execute(
                "SELECT id,body FROM plans ORDER BY rowid DESC"
            ).fetchall()
        summaries = []
        for identity, raw in rows:
            plan = json.loads(raw)
            selected = plan["selected"]
            summaries.append(
                {
                    "plan_id": identity,
                    "case_id": plan["request"]["case"]["case_id"],
                    "saved_at": plan["saved_at"],
                    "revision": plan["revision"],
                    "selected": {
                        "id": selected["id"],
                        "mode": selected.get("mode", "Original coach"),
                        "cash_inr": selected["cash_inr"],
                    },
                }
            )
        return summaries
