"""Remember who was reminded and when (a small SQLite file), so staff do not message someone twice a day."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Union


class ReminderLog:
    def __init__(self, path: Union[str, Path] = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS reminders (customer TEXT NOT NULL, sentAt TEXT NOT NULL, "
                            "amount REAL NOT NULL, staff TEXT NOT NULL DEFAULT '')")
            self.db.execute("CREATE INDEX IF NOT EXISTS byCustomer ON reminders (customer, sentAt)")

    def record(self, customer: str, amount: float, staff: str = "", when: datetime = None) -> str:
        sentAt = (when or datetime.now()).isoformat(timespec="seconds")
        with self.lock, self.db:
            self.db.execute("INSERT INTO reminders VALUES (?, ?, ?, ?)", (customer, sentAt, float(amount), staff))
        return sentAt

    def lastSent(self) -> dict:
        """customer name -> last reminder time (ISO text)."""
        with self.lock:
            rows = self.db.execute("SELECT customer, MAX(sentAt) FROM reminders GROUP BY customer").fetchall()
        return {name: sentAt for name, sentAt in rows}

    def history(self, customer: str) -> list:
        with self.lock:
            rows = self.db.execute("SELECT sentAt, amount, staff FROM reminders WHERE customer = ? ORDER BY sentAt DESC",
                                   (customer,)).fetchall()
        return [{"sentAt": s, "amount": a, "staff": st} for s, a, st in rows]
