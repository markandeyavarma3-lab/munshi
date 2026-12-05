"""Settings from settings.json next to the project (all optional). Copy settings.example.json to start."""
from __future__ import annotations

import json
from pathlib import Path

projectRoot = Path(__file__).resolve().parent.parent

defaults = {
    "tallyHost": "localhost",
    "tallyPort": 9000,
    "company": "",              # exact company name in Tally; empty = the company open in Tally
    "ageingBasis": "billDate",  # or "dueDate" (uses each customer's credit days)
    "shopName": "Waterbase Technologies, Eluru",
    "shopPhone": "",
    "messageTemplate": "",      # empty = whatsapp.defaultTemplate
    "webHost": "127.0.0.1",     # "0.0.0.0" to let other office PCs open the page
    "webPort": 8650,
    "pin": "",                  # if set, the page asks for this PIN
    "dataFolder": "data",
    # GST check
    "homeState": "Andhra Pradesh",  # the shop's GST state: same state = CGST + SGST
    "hsnDigits": 6,                 # 6 if last year's turnover was above Rs 5 crore, else 4
    "eInvoice": True,               # shop must make e-Invoices (IRN) for B2B sales
    "eWayBillLimit": 50000,         # Andhra Pradesh limit, within and outside the state
}


def load(path=None) -> dict:
    settings = dict(defaults)
    file = Path(path) if path else projectRoot / "settings.json"
    if file.exists():
        try:
            loaded = json.loads(file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise SystemExit(f"{file.name} is not valid JSON: {error}")
        unknown = set(loaded) - set(defaults)
        if unknown:
            raise SystemExit(f"{file.name} has unknown keys: {', '.join(sorted(unknown))}")
        settings.update(loaded)
    if settings["ageingBasis"] not in ("billDate", "dueDate"):
        raise SystemExit("settings.json: ageingBasis must be billDate or dueDate")
    if settings["hsnDigits"] not in (4, 6, 8):
        raise SystemExit("settings.json: hsnDigits must be 4, 6 or 8")
    return settings
