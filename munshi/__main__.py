"""Command line. Run from the project folder:

    python3 -m munshi dues --demo      print the dues list from the fake shop
    python3 -m munshi web --demo       open the dues page with the fake shop
    python3 -m munshi check            test the connection to Tally (settings.json)
    python3 -m munshi gstcheck --demo  GST check of last month's sales (add --from/--to yyyy-mm-dd)
    python3 -m munshi dues             dues from real Tally
    python3 -m munshi web              dues page from real Tally
"""
from __future__ import annotations

import argparse
import sys
import webbrowser
from datetime import date
from pathlib import Path

from . import settings as settingsModule
from . import version
from .dues import buildDues, summary
from .fakecompany import fakeTransport
from .reminders import ReminderLog
from .tally import TallyClient, TallyError
from .web import DuesService, GstService, lastMonth, serve
from .whatsapp import rupees


def makeClient(config: dict, demo: bool) -> TallyClient:
    if demo:
        return TallyClient(company="Demo Irrigation Shop", transport=fakeTransport(date.today()))
    return TallyClient(config["tallyHost"], int(config["tallyPort"]), config["company"])


def commandDues(config: dict, demo: bool) -> int:
    client = makeClient(config, demo)
    asOn = date.today()
    dues = buildDues(client.customers(), client.billsReceivable(asOn), asOn, config["ageingBasis"])
    totals = summary(dues)
    print(f"Dues as on {asOn:%d %b %Y} ({'DEMO DATA' if demo else 'Tally'}), age from {config['ageingBasis']}")
    print(f"{'Customer':45} {'Due':>14} {'Days':>5}  Mobile")
    for due in dues:
        print(f"{due.name[:45]:45} {rupees(due.net):>14} {due.days:>5}  {due.mobile or '-'}")
    print(f"\nTotal {rupees(totals['total'])} from {totals['customers']} customers; "
          + ", ".join(f"{k} days {rupees(v)}" for k, v in totals["byBucket"].items())
          + f"; missing mobile: {totals['missingMobile']}")
    return 0


def commandCheck(config: dict) -> int:
    client = makeClient(config, False)
    print(f"Asking Tally at {client.url} ...")
    customers = client.customers()
    withMobile = sum(1 for c in customers if c["Mobile"])
    print(f"OK: {len(customers)} customers (Sundry Debtors), {withMobile} with a mobile number.")
    return 0


def commandGst(config: dict, demo: bool, fromText: str, toText: str) -> int:
    client = makeClient(config, demo)
    fromDate, toDate = lastMonth(date.today())
    try:
        fromDate = date.fromisoformat(fromText) if fromText else fromDate
        toDate = date.fromisoformat(toText) if toText else toDate
    except ValueError:
        print("Dates must look like 2026-11-01", file=sys.stderr)
        return 1
    try:
        result = GstService(client, config, demo).check(fromDate, toDate)
    except ValueError as error:
        print(f"Period problem: {error}", file=sys.stderr)
        return 1
    totals = result["report"]
    print(f"GST check {fromDate:%d %b %Y} to {toDate:%d %b %Y} ({'DEMO DATA' if demo else 'Tally'})")
    print(f"{totals['liveInvoices']} invoices ({totals['b2b']} B2B, {totals['cancelled']} cancelled), "
          f"taxable {rupees(totals['taxable'])}, tax {rupees(totals['tax'])}")
    print(f"{totals['errors']} to fix before filing, {totals['warnings']} to check, {totals['infos']} notes\n")
    for finding in result["findings"]:
        invoices = finding["invoices"]
        where = f"{invoices[0]}" + (f" and {len(invoices) - 1} more" if len(invoices) > 1 else "") if invoices else ""
        print(f"[{finding['level'].upper():7}] {finding['title']}" + (f"  ({where}, {finding['party']})" if where else ""))
        print(f"          {finding['detail']}")
        print(f"          Fix: {finding['fix']}\n")
    return 1 if totals["errors"] else 0


def commandWeb(config: dict, demo: bool, openBrowser: bool) -> int:
    host, port = config["webHost"], int(config["webPort"])
    if host not in ("127.0.0.1", "localhost") and not config["pin"]:  # checked first: a refused start touches nothing
        if not demo:
            print("Refusing to start: real Tally data would be open to every device on the network without a PIN. "
                  "Set \"pin\" in settings.json, or keep \"webHost\" as 127.0.0.1 (this computer only).", file=sys.stderr)
            return 1
        print("Warning: demo page is open to the whole network without a PIN.", file=sys.stderr)
    client = makeClient(config, demo)
    dataFolder = settingsModule.projectRoot / config["dataFolder"]
    log = ReminderLog(dataFolder / ("demoreminders.db" if demo else "reminders.db"))
    service = DuesService(client, config, log, demo=demo)
    try:
        server = serve(service, host, port, config["pin"], gstService=GstService(client, config, demo))
    except OSError as error:
        print(f"Cannot open port {port}: {error.strerror}. Munshi may already be running "
              f"(open http://localhost:{port}/), or set another \"webPort\" in settings.json.", file=sys.stderr)
        return 1
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}/"
    print(f"Munshi {version} dues page: {url}  GST check: {url}gst")
    print(f"      ({'DEMO DATA' if demo else 'reading Tally at ' + client.url})")
    print("Press Ctrl+C to stop.")
    if openBrowser:
        webbrowser.open(url)
    try:
        server.serve_forever()  # method name fixed by socketserver
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()  # method name fixed by socketserver
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="munshi", description="Munshi: dues, reminders and GST check from TallyPrime (read only)")
    parser.add_argument("--settings", help="path to settings.json")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("dues", "web"):
        p = sub.add_parser(name)
        p.add_argument("--demo", action="store_true", help="use the fake shop instead of Tally")
        if name == "web":
            p.add_argument("--noBrowser", action="store_true", help="do not open the browser")
    sub.add_parser("check", help="test the connection to Tally")
    gstParser = sub.add_parser("gstcheck", help="check last month's sales invoices before GST filing")
    gstParser.add_argument("--demo", action="store_true", help="use the fake shop instead of Tally")
    gstParser.add_argument("--from", dest="fromDate", help="first day, yyyy-mm-dd (default: first of last month)")
    gstParser.add_argument("--to", dest="toDate", help="last day, yyyy-mm-dd (default: end of last month)")
    args = parser.parse_args(argv)
    config = settingsModule.load(args.settings)
    try:
        if args.command == "dues":
            return commandDues(config, args.demo)
        if args.command == "check":
            return commandCheck(config)
        if args.command == "gstcheck":
            return commandGst(config, args.demo, args.fromDate, args.toDate)
        return commandWeb(config, args.demo, not args.noBrowser)
    except TallyError as error:
        print(f"Tally problem: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
