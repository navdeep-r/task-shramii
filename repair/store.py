import os
import re
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pymongo import MongoClient
from pymongo.errors import PyMongoError

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ["09:00–11:00", "11:00–13:00", "14:00–16:00", "16:00–18:00"]


class Store:
    def __init__(self, campaign):
        if not re.fullmatch(r"repair_[a-z0-9_]{1,40}", campaign):
            raise ValueError(
                "Campaign must start with repair_ and use lowercase letters, numbers or underscores."
            )
        self.name = campaign
        self.dsn = os.getenv(
            "REPAIR_PG", "postgresql://repair:repair@127.0.0.1:55432/postgres"
        )
        self.client = MongoClient(
            os.getenv("REPAIR_MONGO", "mongodb://127.0.0.1:57017"),
            serverSelectionTimeoutMS=1000,
        )
        self.docs = self.client[campaign].call_runs

    def connect(self, **kwargs):
        return psycopg.connect(
            self.dsn,
            options=f"-c search_path={self.name} -c timezone=Asia/Kolkata",
            **kwargs,
        )

    @contextmanager
    def tx(self):
        with self.connect(row_factory=dict_row) as db:
            yield db

    def seed(self):
        with self.tx() as db:
            db.execute(f"CREATE SCHEMA {self.name}")
            db.execute((ROOT / "data/schema.sql").read_text())
            for i in range(1, 15):
                db.execute(
                    "INSERT INTO customers(id,name) VALUES(%s,%s)",
                    (i, f"Mock customer {i:02}"),
                )
                db.execute(
                    "INSERT INTO visits VALUES(%s,%s,%s)",
                    (i, i, "booked" if i <= 10 else "waiting"),
                )
            for i, name in enumerate(["Asha", "Ravi", "Imran"], 1):
                db.execute("INSERT INTO technicians VALUES(%s,%s)", (i, name))
                for j, window in enumerate(WINDOWS, 1):
                    slot = (i - 1) * 4 + j
                    db.execute(
                        "INSERT INTO slots VALUES(%s,%s,CURRENT_DATE+1,%s)",
                        (slot, i, window),
                    )
                    if slot <= 10:
                        db.execute(
                            "INSERT INTO reservations(visit_id,slot_id) VALUES(%s,%s)",
                            (slot, slot),
                        )
            for pos, windows in enumerate(
                [[WINDOWS[1]], [WINDOWS[2]], [WINDOWS[3]], WINDOWS], 1
            ):
                db.execute(
                    "INSERT INTO waitlist(visit_id,position,windows) VALUES(%s,%s,%s)",
                    (10 + pos, pos, windows),
                )

    def rows(self, query, args=()):
        with self.tx() as db:
            return db.execute(query, args).fetchall()

    def current(self, visit):
        rows = self.rows(
            "SELECT time_window FROM final_schedule WHERE visit=%s", (visit,)
        )
        return rows[0]["time_window"] if rows else None

    def permitted(self, visit):
        return self.rows(
            "SELECT c.contact_allowed FROM customers c JOIN visits v ON c.id=v.customer_id WHERE v.id=%s",
            (visit,),
        )[0]["contact_allowed"]

    def available(self):
        return [
            r["time_window"]
            for r in self.rows(
                "SELECT DISTINCT time_window FROM slots s WHERE NOT EXISTS(SELECT FROM reservations r WHERE r.slot_id=s.id AND active) ORDER BY time_window"
            )
        ]

    def record(self, state):
        with self.tx() as db:
            db.execute(
                "INSERT INTO call_responses(event_id,visit_id,attempt,raw) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (state["eid"], state["visit"], state["attempt"], state["raw"]),
            )

    def apply(self, state, action, reason, message, phase):
        visit, eid, attempt = state["visit"], state["eid"], state["attempt"]
        with self.tx() as db:
            event = db.execute(
                "SELECT outcome FROM call_responses WHERE event_id=%s FOR UPDATE",
                (eid,),
            ).fetchone()
            if event["outcome"]:
                return event["outcome"]
            db.execute("SELECT id FROM visits WHERE id=%s FOR UPDATE", (visit,))
            if action in ("move", "allocate"):
                # Lock the candidate inventory row. The unique index also arbitrates races.
                slot = db.execute(
                    """SELECT s.id FROM slots s WHERE s.time_window=%s
                    AND (%s::int IS NULL OR s.id=%s)
                    AND NOT EXISTS(SELECT FROM reservations r WHERE r.slot_id=s.id AND active)
                    ORDER BY s.id LIMIT 1 FOR UPDATE OF s SKIP LOCKED""",
                    (state["fields"]["window"], state.get("offer"), state.get("offer")),
                ).fetchone()
                try:
                    with db.transaction():
                        if slot:
                            db.execute(
                                "UPDATE reservations SET active=false WHERE visit_id=%s AND active",
                                (visit,),
                            )
                            db.execute(
                                "INSERT INTO reservations(visit_id,slot_id) VALUES(%s,%s)",
                                (visit, slot["id"]),
                            )
                except psycopg.errors.UniqueViolation:
                    slot = None
                if not slot:
                    action, phase = "full", "details"
                    reason = "The requested window has no available technician."
                    message = "That window filled up. Available windows: " + (
                        ", ".join(self.available())
                        or "none; we can request human help."
                    )
                    if state.get("offer"):
                        action, phase, message = (
                            "decline",
                            "done",
                            "That offer is no longer available.",
                        )
            if action == "cancel":
                db.execute(
                    "UPDATE reservations SET active=false WHERE visit_id=%s AND active",
                    (visit,),
                )
            if action in ("allocate", "decline"):
                db.execute(
                    "UPDATE waitlist SET state=%s WHERE visit_id=%s",
                    ("booked" if action == "allocate" else "passed", visit),
                )
            if action == "opt_out":
                db.execute(
                    "UPDATE customers SET contact_allowed=false WHERE id=(SELECT customer_id FROM visits WHERE id=%s)",
                    (visit,),
                )
            if phase == "review":
                db.execute(
                    "INSERT INTO handoffs VALUES(%s,%s,%s,%s,NULL)",
                    (eid, visit, reason, "urgent" if action == "urgent" else "normal"),
                )
            status = {
                "allocate": "confirmed",
                "move": "confirmed",
                "confirm": "confirmed",
                "cancel": "cancelled",
                "no_answer": "unconfirmed",
            }.get(action)
            if phase == "review":
                status = "review"
            if status:
                db.execute("UPDATE visits SET status=%s WHERE id=%s", (status, visit))
            out = {
                "action": action,
                "reason": reason,
                "message": message,
                "phase": phase,
            }
            db.execute(
                "UPDATE call_responses SET outcome=%s WHERE event_id=%s",
                (Jsonb(out), eid),
            )
            row = db.execute(
                "SELECT document FROM audit_outbox WHERE attempt=%s FOR UPDATE",
                (attempt,),
            ).fetchone()
            doc = (
                row["document"]
                if row
                else {
                    "_id": attempt,
                    "visit": visit,
                    "turns": [],
                    "extractions": [],
                    "decisions": [],
                    "handoffs": [],
                }
            )
            doc["turns"].append(
                {
                    "event": eid,
                    "prompt": state.get("pending", ""),
                    "input": state["raw"],
                    "reply": message,
                }
            )
            if state.get("extraction"):
                doc["extractions"].append(state["extraction"])
            doc["decisions"].append(
                {
                    "event": eid,
                    "action": action,
                    "reason": reason,
                    "evidence": state.get("evidence", []),
                }
            )
            if phase == "review":
                doc["handoffs"].append(
                    {
                        "event": eid,
                        "reason": reason,
                        "priority": "urgent" if action == "urgent" else "normal",
                    }
                )
            db.execute(
                """INSERT INTO audit_outbox(attempt,document) VALUES(%s,%s) ON CONFLICT(attempt)
                DO UPDATE SET document=excluded.document, revision=audit_outbox.revision+1,delivered=false""",
                (attempt, Jsonb(doc)),
            )
        self.flush()
        return out

    def flush(self):
        with self.tx() as db:
            for row in db.execute(
                "SELECT * FROM audit_outbox WHERE NOT delivered FOR UPDATE SKIP LOCKED"
            ).fetchall():
                try:
                    self.docs.replace_one(
                        {"_id": row["attempt"]}, row["document"], upsert=True
                    )
                except PyMongoError:
                    return False
                db.execute(
                    "UPDATE audit_outbox SET delivered=true WHERE attempt=%s",
                    (row["attempt"],),
                )
        return True
