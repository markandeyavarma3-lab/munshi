"""A made up irrigation shop's customers, pending bills and sales invoices, for demos and tests. No real data.

fakeTransport() answers Munshi's Tally requests with XML in the same shape real Tally returns,
so the whole path (request -> XML -> rows -> dues) runs without Tally.

Demo mobiles are never real: demo mode builds WhatsApp links without a number (see web.py).
"""
from __future__ import annotations

import random
import re
from datetime import date, datetime, timedelta
from xml.sax.saxutils import escape

firstNames = ["Ramesh", "Suresh", "Venkata", "Srinivas", "Nagaraju", "Satyanarayana", "Lakshmi", "Prasad",
              "Raju", "Krishna", "Subba Rao", "Anjaneyulu", "Durga", "Bhaskar", "Mallikarjuna", "Rambabu",
              "Chandra", "Koteswara", "Padma", "Veerraju"]
lastNames = ["Reddy", "Naidu", "Chowdary", "Varma", "Raju", "Rao", "Sastry", "Murthy"]
villages = ["Pedavegi", "Denduluru", "Bhimadole", "Nidamarru", "Unguturu", "Pedapadu", "Kaikaluru",
            "Chintalapudi", "Jangareddygudem", "Lingapalem", "Kamavarapukota", "Dwaraka Tirumala"]
dealers = ["Sri Sai Agro Agencies", "Godavari Pipes & Fittings", "Annapurna Farm Supplies",
           "Krishna Irrigation Works", "Vijaya Drip Centre"]


def makeCompany(asOn: date, seed: int = 7, customerCount: int = 60) -> tuple:
    """Return (customers, bills) as rows shaped like TallyClient output (amounts: debit negative)."""
    rng = random.Random(seed)
    customers, bills = [], []
    names = set()
    while len(names) < customerCount - len(dealers):
        names.add(f"{rng.choice(firstNames)} {rng.choice(lastNames)} ({rng.choice(villages)})")
    allNames = sorted(names) + dealers
    billNumber = 1000
    for index, name in enumerate(allNames):
        isDealer = name in dealers
        mobile = "" if rng.random() < 0.15 else f"9{rng.randint(0, 999999999):09d}"
        creditDays = rng.choice([0, 15, 30, 45]) if isDealer else rng.choice([0, 0, 30, 60, 90])
        customers.append({"Name": name, "Mobile": mobile, "CreditDays": float(creditDays), "ClosingBalance": 0.0})
        billCount = rng.choice([0, 1, 1, 2, 3]) + (2 if isDealer else 0)
        total = 0.0
        for _ in range(billCount):
            billNumber += 1
            age = rng.choice([3, 12, 25, 40, 55, 75, 95, 130, 200, 320])
            billDate = asOn - timedelta(days=age)
            amount = round(rng.uniform(2500, 60000 if not isDealer else 250000) / 10) * 10
            partPaid = rng.random() < 0.3
            pending = round(amount * rng.choice([0.3, 0.5, 0.7]), 2) if partPaid else float(amount)
            overdue = max(0, age - creditDays)
            bills.append({"BillDate": billDate, "Name": f"WB/{asOn.year % 100}/{billNumber}", "ClosingBalance": -pending,
                          "Parent": name, "OverdueDays": float(overdue)})
            total += pending
        if rng.random() < 0.06:  # a customer who paid in advance
            bills.append({"BillDate": asOn - timedelta(days=10), "Name": "Advance", "ClosingBalance": 5000.0,
                          "Parent": name, "OverdueDays": 0.0})
            total -= 5000
        customers[index]["ClosingBalance"] = -total
    return customers, bills


# Items: (name, HSN, GST rate after 22 Sep 2025, price). Drip, sprinkler and water pumps are 5%, pipes and fittings 18%.
items = [
    ("Drip Lateral 16mm (400 m roll)", "84248200", 5, 3200),
    ("Sprinkler Set 1.25 inch", "84248200", 5, 18500),
    ("Venturi Injector 1 inch", "84248200", 5, 1450),
    ("Submersible Pump 5 HP", "84137010", 5, 42000),
    ("PVC Pipe 63mm 6kg (6 m)", "39172390", 18, 640),
    ("PVC Pipe 90mm 4kg (6 m)", "39172390", 18, 910),
    ("HDPE Pipe 75mm (100 m)", "39172190", 18, 9800),
    ("Ball Valve 63mm", "84818090", 18, 520),
    ("Screen Filter 2 inch", "84212190", 18, 2600),
    ("Solvent Cement 500 ml", "35069190", 18, 380),
]
otherStateDealers = [("Deccan Agri Pipes, Khammam", "Telangana", "36"), ("Tungabhadra Irrigation, Ballari", "Karnataka", "29")]
taxLedgers = {"CGST": ("Output CGST", "Central Tax"), "SGST": ("Output SGST", "State Tax"), "IGST": ("Output IGST", "Integrated Tax")}

# Mistakes planted in every demo month, so the GST check has something to find (tests rely on these codes).
plantedCodes = ["gstinInvalid", "gstinMissing", "taxType", "taxAmount", "rateSlab", "hsnMissing", "hsnShort",
                "noIrn", "noEWayBill", "duplicateNumber", "numberGap", "optional"]


def fakeGstin(rng, stateCode: str) -> str:
    from .gst import gstinCheckCharacter
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    pan = "".join(rng.choice(letters) for _ in range(3)) + rng.choice("PCF") + rng.choice(letters) + f"{rng.randint(0, 9999):04d}" + rng.choice(letters)
    first14 = f"{stateCode}{pan}1Z"
    return first14 + gstinCheckCharacter(first14)


def makeSales(fromDate: date, toDate: date, seed: int = 7) -> dict:
    """Sales invoices for a period as the four row lists TallyClient.salesInvoices returns. Same period, same data."""
    rng = random.Random(seed * 100003 + fromDate.toordinal())
    customers, _ = makeCompany(toDate, seed)
    parties = []
    for row in customers:
        if row["Name"] in dealers:
            parties.append({"Name": row["Name"], "Gstin": fakeGstin(rng, "37"), "State": "Andhra Pradesh", "RegistrationType": "Regular"})
        else:
            parties.append({"Name": row["Name"], "Gstin": "", "State": "Andhra Pradesh", "RegistrationType": "Unregistered/Consumer"})
    for name, state, code in otherStateDealers:
        parties.append({"Name": name, "Gstin": fakeGstin(rng, code), "State": state, "RegistrationType": "Regular"})
    byName = {p["Name"]: p for p in parties}
    farmers = [p["Name"] for p in parties if not p["Gstin"]]
    businesses = [p["Name"] for p in parties if p["Gstin"]]

    yearStart = fromDate.year if fromDate.month >= 4 else fromDate.year - 1
    prefix = f"WB/{yearStart % 100}-{(yearStart + 1) % 100}/"
    number = 1 + 9 * (fromDate - date(yearStart, 4, 1)).days
    vouchers, ledgerLines, itemLines = [], [], []
    day = fromDate
    while day <= toDate:
        for _ in range(rng.randint(6, 12)):
            party = rng.choice(businesses) if rng.random() < 0.35 else rng.choice(farmers)
            info = byName[party]
            local = info["State"] == "Andhra Pradesh"
            key = str(len(vouchers) + 1)
            lines = []
            for name, hsn, rate, price in rng.sample(items, rng.randint(1, 4)):
                quantity = rng.randint(1, 6 if price > 5000 else 40)
                lines.append({"MasterId": key, "StockItemName": name, "Hsn": hsn, "Rate": float(rate),
                              "Amount": float(quantity * price)})
            itemLines.extend(lines)
            taxable = sum(line["Amount"] for line in lines)
            tax = round(sum(line["Amount"] * line["Rate"] / 100 for line in lines), 2)
            value = round(taxable + tax, 2)
            heads = {"CGST": round(tax / 2, 2), "SGST": round(tax / 2, 2)} if local else {"IGST": tax}
            ledgerLines.append({"MasterId": key, "LedgerName": party, "Amount": -value, "DutyHead": ""})
            for head, amount in heads.items():
                ledgerLines.append({"MasterId": key, "LedgerName": taxLedgers[head][0], "Amount": amount, "DutyHead": taxLedgers[head][1]})
            vouchers.append({"MasterId": key, "Date": day, "VoucherNumber": f"{prefix}{number}", "VoucherTypeName": "Sales",
                             "PartyLedgerName": party, "PartyGstin": info["Gstin"], "PlaceOfSupply": info["State"],
                             "Irn": f"{rng.getrandbits(256):064x}" if info["Gstin"] else "",
                             "EWayBill": f"{rng.randint(10**11, 10**12 - 1)}" if value > 50000 else "",
                             "Cancelled": False, "Optional": False})
            number += 1
        day += timedelta(days=1)
    if len(vouchers) >= 40:
        plantMistakes(rng, vouchers, ledgerLines, itemLines, parties)
    return {"parties": parties, "vouchers": vouchers, "ledgerLines": ledgerLines, "itemLines": itemLines}


def plantMistakes(rng, vouchers: list, ledgerLines: list, itemLines: list, parties: list) -> None:
    """The usual errors of a busy billing counter, one of each (see plantedCodes)."""
    linesOf = lambda key, rows: [r for r in rows if r["MasterId"] == key]
    local = [v for v in vouchers if v["PlaceOfSupply"] == "Andhra Pradesh"]
    farmer = [v for v in local if not v["PartyGstin"]]
    b2b = [v for v in local if v["PartyGstin"]]
    outside = [v for v in vouchers if v["PlaceOfSupply"] != "Andhra Pradesh"]
    used = set()

    def pick(pool):
        choice = rng.choice([v for v in pool if v["MasterId"] not in used])
        used.add(choice["MasterId"])
        return choice

    # Wrong GSTIN typed on one invoice (last character off)
    v = pick(b2b)
    v["PartyGstin"] = v["PartyGstin"][:14] + ("A" if v["PartyGstin"][14] != "A" else "B")
    # A dealer registered as Regular, GSTIN never entered in Tally
    v = pick(b2b)
    for party in parties:
        if party["Name"] == v["PartyLedgerName"]:
            party["Gstin"] = ""
    for other in vouchers:
        if other["PartyLedgerName"] == v["PartyLedgerName"]:
            other["PartyGstin"], other["Irn"] = "", ""
    # Sale to Telangana booked with CGST + SGST
    if outside:
        v = pick(outside)
        for line in linesOf(v["MasterId"], ledgerLines):
            if line["DutyHead"] == "Integrated Tax":
                half = round(line["Amount"] / 2, 2)
                line.update(LedgerName="Output CGST", DutyHead="Central Tax", Amount=half)
                ledgerLines.append(dict(line, LedgerName="Output SGST", DutyHead="State Tax"))
    # Tax ledger amount typed by hand
    v = pick(local)
    line = next(l for l in linesOf(v["MasterId"], ledgerLines) if l["DutyHead"] == "Central Tax")
    line["Amount"] = round(line["Amount"] + 250, 2)
    next(l for l in linesOf(v["MasterId"], ledgerLines) if l["DutyHead"] == "State Tax")["Amount"] = line["Amount"]
    # Old 12% rate on a sprinkler set (tax worked out at 12%, so only the slab is wrong)
    v = pick(farmer)
    item = linesOf(v["MasterId"], itemLines)[0]
    extra = round(item["Amount"] * (12 - item["Rate"]) / 100 / 2, 2)
    item["Rate"] = 12.0
    for l in linesOf(v["MasterId"], ledgerLines):
        if l["DutyHead"] in ("Central Tax", "State Tax"):
            l["Amount"] = round(l["Amount"] + extra, 2)
        elif l["LedgerName"] == v["PartyLedgerName"]:
            l["Amount"] = round(l["Amount"] - 2 * extra, 2)
    # HSN missing, HSN only 4 digits
    linesOf(pick(farmer)["MasterId"], itemLines)[0]["Hsn"] = ""
    linesOf(pick(farmer)["MasterId"], itemLines)[0]["Hsn"] = "3917"
    # e-Invoice not generated
    pick([b for b in b2b if b["PartyGstin"]])["Irn"] = ""
    # Big invoice without e-Way Bill
    big = [b for b in vouchers if b["EWayBill"] and b["MasterId"] not in used]
    if big:
        pick(big)["EWayBill"] = ""
    # Same number typed twice, and one number skipped (deleted invoice)
    v = pick(vouchers[1:-1])
    index = vouchers.index(v)
    v["VoucherNumber"] = vouchers[index - 1]["VoucherNumber"]
    gap = pick(vouchers[1:-1])
    start = vouchers.index(gap)
    for later in vouchers[start:]:
        if later is not v:
            later["VoucherNumber"] = re.sub(r"(\d+)$", lambda m: str(int(m.group(1)) + 1), later["VoucherNumber"])
    # Optional voucher left in the books, and one properly cancelled invoice (not a mistake)
    pick(farmer)["Optional"] = True
    pick(farmer)["Cancelled"] = True


def toXml(rows: list, fields: list) -> str:
    """Rows -> <DATA><ROW> XML exactly as tally.parseRows expects (dates as yyyy-mm-dd)."""
    parts = ["<DATA>"]
    for row in rows:
        parts.append("<ROW>")
        for field in fields:
            value = row.get(field.name, "")
            if field.kind == "flag":
                value = "Yes" if value else "No"
            elif field.kind == "date":
                value = value.isoformat() if value else ""
            elif field.kind in ("amount", "number"):
                value = f"{float(value or 0):.2f}"
            parts.append(f"<{field.name.upper()}>{escape(str(value))}</{field.name.upper()}>")
        parts.append("</ROW>")
    parts.append("</DATA>")
    return "".join(parts)


def fakeTransport(asOn: date, seed: int = 7):
    """A function with the same job as TallyClient.httpPost, answering from the fake company."""
    from .tally import billFields, customerFields, itemLineFields, ledgerLineFields, partyFields, voucherFields
    customers, bills = makeCompany(asOn, seed)
    salesCache = {}

    def period(xmlText: str) -> tuple:
        def find(tag):
            match = re.search(rf"<{tag}>([^<]+)</{tag}>", xmlText)
            return datetime.strptime(match.group(1), "%d-%b-%Y").date() if match else asOn
        return find("SVFROMDATE"), find("SVTODATE")

    def sales(xmlText: str) -> dict:
        key = period(xmlText)
        if key not in salesCache:
            salesCache[key] = makeSales(*key, seed=seed)
        return salesCache[key]

    def answer(xmlText: str) -> str:
        kind = re.search(r'<COLLECTION NAME="MunshiCollection"><TYPE>([^<]+)</TYPE>(?:<WALK>([^<]+)</WALK>)?', xmlText)
        collection, walk = (kind.group(1), kind.group(2)) if kind else ("", None)
        if collection == "Ledger" and "<XMLTAG>GSTIN</XMLTAG>" in xmlText:
            return toXml(sales(xmlText)["parties"], partyFields)
        if collection == "Ledger":
            return toXml(customers, customerFields)
        if collection == "Bill":
            return toXml(bills, billFields)
        if collection == "Voucher" and walk == "AllLedgerEntries":
            return toXml(sales(xmlText)["ledgerLines"], ledgerLineFields)
        if collection == "Voucher" and walk == "AllInventoryEntries":
            return toXml(sales(xmlText)["itemLines"], itemLineFields)
        if collection == "Voucher":
            return toXml(sales(xmlText)["vouchers"], voucherFields)
        return "<ENVELOPE><HEADER><STATUS>0</STATUS></HEADER><BODY><DATA><LINEERROR>Unknown request</LINEERROR></DATA></BODY></ENVELOPE>"

    return answer
