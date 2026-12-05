"""Turn customers + pending bills into a dues list. Pure Python, no Tally, easy to test.

Amount signs from tally.py: debit is negative. A customer bill we are owed is a debit, so we flip
the sign: positive = customer owes us, negative = advance / credit the customer has with us.

Two ways to count how late a bill is (setting "ageingBasis"):
- "billDate": days since the bill date (works for everyone)
- "dueDate": Tally's own overdue days (bill date + the customer's credit days)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

buckets = [(0, 30, "0-30"), (31, 60, "31-60"), (61, 90, "61-90"), (91, None, "90+")]


def bucketFor(days: int) -> str:
    for low, high, label in buckets:
        if days >= low and (high is None or days <= high):
            return label
    return buckets[0][2]  # negative days (bill dated in the future): treat as current


@dataclass
class Bill:
    number: str
    billDate: Optional[date]
    amount: float  # positive = owed to us
    days: int


@dataclass
class CustomerDue:
    name: str
    mobile: str
    creditDays: int
    bills: list = field(default_factory=list)
    advance: float = 0.0  # credit balances in bills (customer paid ahead / unadjusted receipt)

    @property
    def owed(self) -> float:
        return round(sum(b.amount for b in self.bills), 2)

    @property
    def net(self) -> float:
        return round(self.owed - self.advance, 2)

    @property
    def oldest(self) -> Optional[Bill]:
        return max(self.bills, key=lambda b: b.days) if self.bills else None

    @property
    def days(self) -> int:
        return self.oldest.days if self.oldest else 0

    @property
    def bucket(self) -> str:
        return bucketFor(self.days)

    def toDict(self) -> dict:
        oldest = self.oldest
        return {
            "name": self.name,
            "mobile": self.mobile,
            "creditDays": self.creditDays,
            "owed": self.owed,
            "advance": round(self.advance, 2),
            "net": self.net,
            "days": self.days,
            "bucket": self.bucket,
            "oldestBillDate": oldest.billDate.isoformat() if oldest and oldest.billDate else "",
            "oldestBillNumber": oldest.number if oldest else "",
            "billCount": len(self.bills),
            "bills": [{"number": b.number, "date": b.billDate.isoformat() if b.billDate else "",
                       "amount": round(b.amount, 2), "days": b.days}
                      for b in sorted(self.bills, key=lambda b: -b.days)],
        }


def buildDues(customers: list, bills: list, asOn: date, ageingBasis: str = "billDate") -> list:
    """customers: rows with Name, Mobile, CreditDays; bills: rows with BillDate, Name, ClosingBalance, Parent, OverdueDays.
    Returns CustomerDue list, only customers who owe something, most overdue first, then biggest."""
    if ageingBasis not in ("billDate", "dueDate"):
        raise ValueError("ageingBasis must be billDate or dueDate")
    byName = {}
    for row in customers:
        name = row.get("Name", "").strip()
        if name:
            byName[name] = CustomerDue(name, cleanMobile(row.get("Mobile", "")), int(row.get("CreditDays") or 0))
    for row in bills:
        party = (row.get("Parent") or "").strip()
        if not party:
            continue
        due = byName.get(party)
        if due is None:  # bill for a ledger we did not get as a customer: still show it
            due = byName[party] = CustomerDue(party, "", 0)
        amount = -float(row.get("ClosingBalance") or 0)
        if abs(amount) < 0.005:
            continue
        if amount < 0:
            due.advance += -amount
            continue
        billDate = row.get("BillDate")
        if ageingBasis == "dueDate":
            days = int(row.get("OverdueDays") or 0)
        else:
            days = (asOn - billDate).days if billDate else 0
        days = max(0, days)  # not yet due, or dated in the future: 0 days late, not "-10"
        due.bills.append(Bill(row.get("Name", ""), billDate, amount, days))
    result = [d for d in byName.values() if d.net > 0.005]
    result.sort(key=lambda d: (-d.days, -d.net))
    return result


def summary(dues: list) -> dict:
    totals = {label: 0.0 for _, _, label in buckets}
    for d in dues:
        totals[d.bucket] += d.net
    return {
        "customers": len(dues),
        "total": round(sum(d.net for d in dues), 2),
        "byBucket": {k: round(v, 2) for k, v in totals.items()},
        "missingMobile": sum(1 for d in dues if not d.mobile),
    }


def cleanMobile(raw: str) -> str:
    """Keep a 10 digit Indian mobile, or '' if it does not look like one. Takes the first number if several."""
    digits = ""
    for part in str(raw or "").replace("/", ",").split(","):
        digits = "".join(ch for ch in part if ch.isdigit())
        if digits:
            # landline written with an STD code, e.g. "0866 2421234" or "08812-234567": not a mobile
            if re.match(r"\s*0\d{2,4}[\s-]+\d{6,8}\s*$", part):
                return ""
            break
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in "6789" else ""
