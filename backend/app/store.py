"""Durable module records; a write transaction holds its snapshot through validation.

`edit_many` opens one SQLite write transaction for several modules at once.  Custody
handover touches the custody ledger, the sample row and the handover ledger together,
so a single sample can never end up with two effective custodian groups.
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import AUXILIARY_MODULES, SEED_ROWS


class Store:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in [*SEED_ROWS.items(), *((key, []) for key in AUXILIARY_MODULES)]
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        """Edit one module inside an immediate (write-locking) transaction."""
        with self.edit_many(module):
            yield

    @contextmanager
    def edit_many(self, *modules):
        """Edit several modules atomically; all reads inside the block are consistent.

        Nested calls join the outer transaction when it already holds every module,
        so a domain service can compose smaller writers without opening a second
        connection (which would deadlock on SQLite's write lock).
        """
        active = self.active.get()
        if active is not None and all(module in active[1] for module in modules):
            yield active[1]
            return
        # A plain connection: sqlite3 opens its own transaction on the first write,
        # so the UPDATE + commit stays one atomic unit and BEGIN IMMEDIATE below
        # still takes the write lock before the snapshot is read.
        with closing(self.connect()) as conn, conn:
            with closing(conn.cursor()) as cur:
                cur.execute("BEGIN IMMEDIATE")
                records = {module: self.read(cur, module) for module in modules}
                token = self.active.set((cur, records))
                try:
                    yield records
                    for module, rows in records.items():
                        cur.execute(
                            "INSERT INTO modules (name, records) VALUES (?,?)"
                            " ON CONFLICT(name) DO UPDATE SET records=excluded.records",
                            (module, json.dumps(rows, ensure_ascii=False)),
                        )
                finally:
                    self.active.reset(token)

    @staticmethod
    def read(cursor, module):
        row = cursor.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            cursor, records = active
            return records[module] if module in records else self.read(cursor, module)
        with closing(self.connect()) as conn:
            with closing(conn.cursor()) as cur:
                return self.read(cur, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as conn:
            modules = []
            for key, encoded in conn.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                if key in AUXILIARY_MODULES:
                    continue
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
