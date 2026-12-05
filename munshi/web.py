"""The dues page, served on the office network with Python's built in web server.

    GET  /               the page
    GET  /api/dues       dues list as JSON (?refresh=1 to read Tally again)
    GET  /gst            the GST check page
    GET  /api/gst        GST check for ?from=yyyy-mm-dd&to=yyyy-mm-dd (default: last month)
    POST /api/reminded   {"name": ..., "amount": ...} after staff press the WhatsApp button

Optional PIN (settings "pin"): every /api call must carry header Munshipin.
"""
from __future__ import annotations

import hmac
import json
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

from . import whatsapp
from .dues import buildDues, summary
from .gst import buildInvoices, checkInvoices, report, sortFindings
from .reminders import ReminderLog
from .tally import TallyError

pagePath = Path(__file__).with_name("page.html")
gstPagePath = Path(__file__).with_name("gst.html")


def lastMonth(today: date) -> tuple:
    """GSTR-1 is filed for the month just gone: (first day, last day) of it."""
    end = today.replace(day=1) - timedelta(days=1)
    return end.replace(day=1), end


class GstService:
    """Runs the GST check for a period. Results are kept 5 minutes (a month is a big read); Check again reads at once."""

    def __init__(self, client, settings: dict, demo: bool = False, today: Callable[[], date] = date.today,
                 cacheSeconds: float = 300):
        self.client = client
        self.settings = settings
        self.demo = demo
        self.today = today
        self.cacheSeconds = cacheSeconds
        self.cache = {}  # (from, to) -> (time read, result)
        self.lock = threading.Lock()

    def check(self, fromDate: Optional[date] = None, toDate: Optional[date] = None, refresh: bool = False) -> dict:
        if not fromDate or not toDate:
            fromDate, toDate = lastMonth(self.today())
        if fromDate > toDate:
            raise ValueError("from date is after to date")
        if (toDate - fromDate).days > 92:
            raise ValueError("pick at most three months at a time")
        key = (fromDate, toDate)
        with self.lock:
            stale = key not in self.cache or time.monotonic() - self.cache[key][0] > self.cacheSeconds
            if refresh or stale:
                data = self.client.salesInvoices(fromDate, toDate)
                invoices = buildInvoices(data)
                findings = sortFindings(checkInvoices(invoices, self.settings, data["parties"]))
                self.cache[key] = (time.monotonic(), {
                    "from": fromDate.isoformat(), "to": toDate.isoformat(), "demo": self.demo,
                    "shopName": self.settings["shopName"], "report": report(invoices, findings),
                    "findings": [f.toDict() for f in findings]})
            return self.cache[key][1]


class DuesService:
    """Reads Tally (through any client with customers() and billsReceivable()), caches for a minute."""

    def __init__(self, client, settings: dict, log: ReminderLog, demo: bool = False,
                 today: Callable[[], date] = date.today, cacheSeconds: float = 60):
        self.client = client
        self.settings = settings
        self.log = log
        self.demo = demo
        self.today = today
        self.cacheSeconds = cacheSeconds
        self.cached = None
        self.cachedAt = 0.0
        self.lock = threading.Lock()

    def dues(self, refresh: bool = False) -> dict:
        with self.lock:
            if refresh or self.cached is None or time.monotonic() - self.cachedAt > self.cacheSeconds:
                asOn = self.today()
                customers = self.client.customers()
                bills = self.client.billsReceivable(asOn)
                self.cached = (asOn, buildDues(customers, bills, asOn, self.settings["ageingBasis"]))
                self.cachedAt = time.monotonic()
            asOn, dues = self.cached
        lastSent = self.log.lastSent()
        template = self.settings["messageTemplate"] or whatsapp.defaultTemplate
        rows = []
        for due in dues:
            item = due.toDict()
            oldest = due.oldest
            text = whatsapp.message(template, due.name.split(" (")[0], due.net, oldest.billDate if oldest else None,
                                    self.settings["shopName"], self.settings["shopPhone"], due.days)
            item["message"] = text
            if due.mobile and self.demo:
                item["whatsapp"] = "https://wa.me/?text=" + whatsapp.quote(text)  # demo numbers are fake: no number, pick a chat yourself
            elif due.mobile:
                item["whatsapp"] = whatsapp.link(due.mobile, text)
            else:
                item["whatsapp"] = ""
            item["lastReminded"] = lastSent.get(due.name, "")
            rows.append(item)
        return {"asOn": asOn.isoformat(), "basis": self.settings["ageingBasis"], "demo": self.demo,
                "shopName": self.settings["shopName"], "summary": summary(dues), "customers": rows}


def makeHandler(service: DuesService, pin: str = "", gstService: Optional[GstService] = None):
    page = pagePath.read_bytes()
    gstPage = gstPagePath.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        server_version = "Munshi"  # attribute name fixed by http.server

        def log_message(self, *args):  # method name fixed by http.server; keep the console quiet
            pass

        def sendJson(self, status: int, payload) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def pinOk(self) -> bool:
            if not pin:
                return True
            return hmac.compare_digest(self.headers.get("Munshipin", ""), pin)

        def sendPage(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # method name fixed by http.server
            path, _, query = self.path.partition("?")
            if path == "/":
                return self.sendPage(page)
            if path == "/gst":
                return self.sendPage(gstPage)
            if path == "/api/gst":
                if not self.pinOk():
                    return self.sendJson(401, {"error": "PIN needed", "pinRequired": True})
                if gstService is None:
                    return self.sendJson(404, {"error": "GST check is not switched on"})
                params = dict(part.partition("=")[::2] for part in query.split("&") if part)
                try:
                    fromDate = date.fromisoformat(params["from"]) if params.get("from") else None
                    toDate = date.fromisoformat(params["to"]) if params.get("to") else None
                    return self.sendJson(200, gstService.check(fromDate, toDate, refresh=params.get("refresh") == "1"))
                except ValueError as error:
                    return self.sendJson(400, {"error": str(error)})
                except TallyError as error:
                    return self.sendJson(503, {"error": str(error)})
            if path == "/api/dues":
                if not self.pinOk():
                    return self.sendJson(401, {"error": "PIN needed", "pinRequired": True})
                try:
                    return self.sendJson(200, service.dues(refresh="refresh=1" in query))
                except TallyError as error:
                    return self.sendJson(503, {"error": str(error)})
            self.sendJson(404, {"error": "not found"})

        def do_POST(self):  # method name fixed by http.server
            if self.path != "/api/reminded":
                return self.sendJson(404, {"error": "not found"})
            if not self.pinOk():
                return self.sendJson(401, {"error": "PIN needed", "pinRequired": True})
            try:
                length = max(0, min(int(self.headers.get("Content-Length", "0")), 10000))  # negative would hang read()
                data = json.loads(self.rfile.read(length) or b"{}")
                name = str(data["name"])[:200]
                amount = float(data.get("amount", 0))
            except (ValueError, KeyError, TypeError):
                return self.sendJson(400, {"error": "need name and amount"})
            sentAt = service.log.record(name, amount, str(data.get("staff", ""))[:50])
            self.sendJson(200, {"ok": True, "sentAt": sentAt})

    return Handler


def serve(service: DuesService, host: str, port: int, pin: str = "", ready: Optional[Callable] = None,
          gstService: Optional[GstService] = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), makeHandler(service, pin, gstService))
    if ready:
        ready(server)
    return server
