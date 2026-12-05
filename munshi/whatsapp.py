"""Make a WhatsApp "click to chat" link with the reminder already typed.

The link opens WhatsApp (app or web) with the message filled in; a person still presses Send.
Free, no WhatsApp Business API, nothing is sent automatically.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional
from urllib.parse import quote

defaultTemplate = ("Namaste {name} garu, {amount} is pending with {shop} since {date}. "
                   "Please pay at your earliest convenience. For details call {shopPhone}. Thank you.")


def rupees(amount: float) -> str:
    """Indian grouping: 1234567.5 -> ₹12,34,567.50 (paise only when not zero)."""
    paise = round(abs(amount) * 100)
    negative = amount < 0 and paise > 0  # -0.004 is "₹0", not "-₹0"
    whole, fraction = divmod(paise, 100)
    text = str(whole)
    if len(text) > 3:
        head, tail = text[:-3], text[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        text = ",".join(groups) + "," + tail
    result = "₹" + text + (f".{fraction:02d}" if fraction else "")
    return "-" + result if negative else result


def niceDate(value: Optional[date]) -> str:
    return value.strftime("%d %b %Y") if value else ""


def message(template: str, name: str, amount: float, sinceDate: Optional[date], shop: str, shopPhone: str, days: int = 0) -> str:
    values = {"name": name, "amount": rupees(amount), "date": niceDate(sinceDate), "shop": shop,
              "shopPhone": shopPhone, "days": str(days)}
    if not shopPhone:  # drop the sentence that mentions the phone instead of sending "call ."
        template = " ".join(s for s in re.split(r"(?<=[.!?])\s+", template) if "{shopPhone}" not in s)
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(f"Message template has an unknown or broken placeholder: {error}") from error


def link(mobile: str, text: str) -> str:
    """mobile: 10 digit Indian number (already cleaned)."""
    if len(mobile) != 10 or not mobile.isdigit():
        raise ValueError("need a 10 digit mobile number")
    return f"https://wa.me/91{mobile}?text={quote(text)}"
