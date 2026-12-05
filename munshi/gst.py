"""GST check before filing: reads one period's sales invoices and lists problems in plain English.

    invoices = buildInvoices(client.salesInvoices(fromDate, toDate))
    findings = checkInvoices(invoices, settings)

Every finding says what is wrong, on which invoice, and where to fix it in Tally. Read only:
Munshi never changes an invoice, staff fix it in Tally and press Refresh.

Rules used (checked 2026-12-03, see README for sources):
- GSTIN: 15 characters, 2 digit state code + PAN + entity + Z + check character (base 36).
- Same state as the shop: CGST + SGST, equal halves. Other state: IGST only.
- GST 2.0 from 22 Sep 2025: the 12% and 28% slabs were folded into 5% / 18% / 40%
  (drip and sprinkler items went from 12% to 5%).
- HSN: 6 digits when last year's turnover was above Rs 5 crore (notification 78/2020), 4 digits otherwise.
- e-Way Bill: Andhra Pradesh needs one above Rs 50,000 consignment value, within the state too.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Optional

from .whatsapp import rupees

stateCodes = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}
# 28 was Andhra Pradesh before 2014; Tally and old GSTINs never use it for new registrations.


def normaliseState(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").replace("&", "and")).strip().lower()


codeForState = {normaliseState(name): code for code, name in stateCodes.items()}
codeForState["delhi (nct)"] = codeForState["new delhi"] = "07"
codeForState["orissa"] = "21"
codeForState["pondicherry"] = "34"

gstinPattern = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
base36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstinCheckCharacter(first14: str) -> str:
    """The 15th character of a GSTIN, worked out from the first 14 (GSTN's base 36 rule)."""
    total = 0
    for position, character in enumerate(first14):
        product = base36.index(character) * (2 if position % 2 else 1)
        total += product // 36 + product % 36
    return base36[(36 - total % 36) % 36]


def gstinProblem(gstin: str) -> str:
    """Empty string if the GSTIN looks valid, else the reason in plain English."""
    value = (gstin or "").strip().upper()
    if not gstinPattern.match(value):
        return f"GSTIN {value or '(blank)'} is not in the right shape (15 characters: state code, PAN, 1 digit, Z, check character)"
    if value[:2] not in stateCodes:
        return f"GSTIN {value} starts with {value[:2]}, which is not a state code"
    if gstinCheckCharacter(value[:14]) != value[14]:
        return f"GSTIN {value} has a wrong last character, most likely a typing mistake"
    return ""


gst2Start = date(2025, 9, 22)
slabsBefore = {0, 0.1, 0.25, 1.5, 3, 5, 12, 18, 28}
slabsFrom = {0, 0.1, 0.25, 1.5, 3, 5, 18, 28, 40}  # 28 survives only for tobacco type goods
registeredTypes = {"regular", "composition", "regular - sez", "sez", "uin holders"}


@dataclass
class ItemLine:
    item: str
    hsn: str
    rate: float
    taxable: float


@dataclass
class Invoice:
    key: str
    number: str
    date: Optional[date]
    voucherType: str
    party: str
    partyGstin: str
    placeOfSupply: str
    irn: str = ""
    eWayBill: str = ""
    cancelled: bool = False
    optional: bool = False
    value: float = 0.0                       # what the party is billed (incl. tax)
    otherCharges: float = 0.0                # freight, packing etc. typed as extra ledger lines (not tax, not round off)
    taxes: dict = field(default_factory=lambda: {"CGST": 0.0, "SGST": 0.0, "IGST": 0.0, "Cess": 0.0})
    lines: list = field(default_factory=list)

    @property
    def taxable(self) -> float:
        return round(sum(line.taxable for line in self.lines), 2)


@dataclass
class Finding:
    level: str      # error (fix before filing), warning (check), info
    code: str
    title: str
    detail: str
    fix: str
    number: str = ""
    date: str = ""
    party: str = ""
    invoices: list = field(default_factory=list)  # every invoice with this same problem (grouped findings)

    def toDict(self) -> dict:
        return asdict(self)


# Problems that come from a master (customer ledger or stock item): fixed once, so shown once with all their invoices.
partyCodes = {"gstinMissing", "gstinInvalid", "placeMissing", "placeUnknown", "gstinState", "gstinNotOnInvoice"}
itemCodes = {"rateSlab", "hsnMissing", "hsnShort"}


def groupFindings(findings: list) -> list:
    grouped, order = {}, []
    for finding in findings:
        if finding.code in partyCodes:
            key = (finding.code, finding.party, finding.detail)
        elif finding.code in itemCodes:
            key = (finding.code, finding.detail)  # detail names the item and the wrong value
        else:
            key = None
        if key is None or key not in grouped:
            if finding.number:
                finding.invoices = [finding.number]
            if key is not None:
                grouped[key] = finding
            order.append(finding)
        elif finding.number and finding.number not in grouped[key].invoices:
            grouped[key].invoices.append(finding.number)
            if finding.code in itemCodes and grouped[key].party != finding.party:
                grouped[key].party = "several customers"
    return order


dutyHeads = {"central tax": "CGST", "cgst": "CGST", "state tax": "SGST", "sgst": "SGST", "ut tax": "SGST",
             "utgst": "SGST", "integrated tax": "IGST", "igst": "IGST", "cess": "Cess"}


def buildInvoices(data: dict) -> list:
    """Join the four Tally reads (see TallyClient.salesInvoices) into Invoice objects."""
    invoices = {}
    for row in data["vouchers"]:
        invoices[row["MasterId"]] = Invoice(
            key=row["MasterId"], number=row["VoucherNumber"], date=row["Date"], voucherType=row["VoucherTypeName"],
            party=row["PartyLedgerName"], partyGstin=row["PartyGstin"].strip().upper(),
            placeOfSupply=row["PlaceOfSupply"], irn=row["Irn"].strip(), eWayBill=row["EWayBill"].strip(),
            cancelled=row["Cancelled"], optional=row["Optional"])
    for row in data["ledgerLines"]:
        invoice = invoices.get(row["MasterId"])
        if not invoice:
            continue
        head = dutyHeads.get(row["DutyHead"].strip().lower())
        if row["LedgerName"] == invoice.party:
            invoice.value = round(invoice.value - row["Amount"], 2)  # party is debited: amount comes negative
        elif head:
            invoice.taxes[head] = round(invoice.taxes[head] + row["Amount"], 2)  # tax is credited: positive
        elif "round" not in row["LedgerName"].lower() and abs(row["Amount"]) >= 1:
            invoice.otherCharges = round(invoice.otherCharges + row["Amount"], 2)
    for row in data["itemLines"]:
        invoice = invoices.get(row["MasterId"])
        if invoice:
            invoice.lines.append(ItemLine(row["StockItemName"], str(row["Hsn"]).strip(), float(row["Rate"]), row["Amount"]))
    return sorted(invoices.values(), key=lambda i: (i.date or date.min, i.number))


ledgerFix = ("Gateway of Tally > Alter > Ledger > {party} > GSTIN/UIN. Then open each listed invoice, check the party details "
             "show the corrected value, and save (Ctrl+A).")
itemFix = ("Gateway of Tally > Alter > Stock Item > {item} > {section}. Then open each listed invoice, check the item line "
           "shows the corrected value, and save (Ctrl+A).")
voucherFix = "Open the invoice in Tally (Day Book, or Display More Reports > GST Reports > GSTR-1) and correct it."


def checkInvoices(invoices: list, settings: dict, parties: Optional[list] = None) -> list:
    """Run every check. settings: homeState, hsnDigits, eInvoice, eWayBillLimit."""
    homeCode = codeForState.get(normaliseState(settings.get("homeState", "Andhra Pradesh")), "37")
    hsnDigits = int(settings.get("hsnDigits", 6))
    eWayBillLimit = float(settings.get("eWayBillLimit", 50000))
    partyInfo = {p["Name"]: p for p in (parties or [])}
    findings = []

    def add(level, code, title, detail, fix, invoice=None):
        findings.append(Finding(level, code, title, detail, fix,
                                invoice.number if invoice else "", invoice.date.isoformat() if invoice and invoice.date else "",
                                invoice.party if invoice else ""))

    live = [i for i in invoices if not i.cancelled and not i.optional]
    for invoice in invoices:
        if invoice.optional and not invoice.cancelled:
            add("warning", "optional", "Optional voucher in the period",
                "Optional vouchers are not part of the books or GSTR-1. If this sale really happened, make it regular.",
                "Open the invoice, press Ctrl+L (Regular) and save.", invoice)

    for invoice in live:
        info = partyInfo.get(invoice.party, {})
        registrationType = (info.get("RegistrationType", "") or "").strip().lower()
        registered = registrationType in registeredTypes
        sez = "sez" in registrationType
        ledgerGstin = (info.get("Gstin", "") or "").strip().upper()
        gstin = invoice.partyGstin or ledgerGstin
        if ledgerGstin and not invoice.partyGstin:
            add("warning", "gstinNotOnInvoice", "Customer has a GSTIN but this invoice does not",
                f"The ledger has GSTIN {ledgerGstin}, but the invoice was saved without it (often: GSTIN added to the ledger later). "
                "It will go to GSTR-1 as a B2C sale and the customer cannot claim the credit.",
                "Open each listed invoice, check Party Details shows the GSTIN, and save (Ctrl+A).", invoice)

        # 1. GSTIN present and valid
        if gstin:
            problem = gstinProblem(gstin)
            if problem:
                add("error", "gstinInvalid", "Wrong GSTIN", problem + ". The GST portal will reject it.",
                    ledgerFix.format(party=invoice.party), invoice)
        elif registered:
            add("error", "gstinMissing", "Registered customer without GSTIN",
                "The customer ledger says Regular registration but the invoice has no GSTIN, so this sale would go to B2C and the customer loses the credit.",
                ledgerFix.format(party=invoice.party), invoice)

        # 2. Place of supply and tax type
        if not invoice.placeOfSupply:
            invoice.placeOfSupply = (info.get("State", "") or "").strip()  # Tally falls back to the ledger state too
        placeCode = codeForState.get(normaliseState(invoice.placeOfSupply))
        if not invoice.placeOfSupply:
            add("error", "placeMissing", "No place of supply",
                "Neither the invoice nor the customer ledger has a state, so Tally cannot decide CGST+SGST or IGST.",
                ledgerFix.format(party=invoice.party).replace("GSTIN/UIN", "State"), invoice)
        elif not placeCode:
            add("warning", "placeUnknown", "Place of supply not recognised",
                f"'{invoice.placeOfSupply}' is not a state name Munshi knows.", voucherFix, invoice)
        if gstin and placeCode and gstinPattern.match(gstin) and gstin[:2] != placeCode:
            add("warning", "gstinState", "GSTIN state and place of supply differ",
                f"GSTIN is from {stateCodes.get(gstin[:2], gstin[:2])} but place of supply is {invoice.placeOfSupply}. "
                "Fine only if goods were delivered to another state on purpose.", voucherFix, invoice)
        taxes = invoice.taxes
        if placeCode and invoice.taxable > 0:
            localSale = placeCode == homeCode and not sez  # SEZ supplies carry IGST even inside the state
            if localSale and taxes["IGST"]:
                add("error", "taxType", "IGST charged on a sale inside the state",
                    f"Place of supply is {invoice.placeOfSupply} (same state as the shop), so it should be CGST + SGST, not IGST of {rupees(taxes['IGST'])}.",
                    voucherFix + " Usually the party ledger's State is wrong.", invoice)
            elif not localSale and (taxes["CGST"] or taxes["SGST"]):
                add("error", "taxType", "CGST + SGST charged on a sale to another state",
                    f"Place of supply is {invoice.placeOfSupply}, so it should be IGST only.",
                    voucherFix + " Usually the party ledger's State is wrong.", invoice)
        if abs(taxes["CGST"] - taxes["SGST"]) > 0.05:
            add("error", "halvesUnequal", "CGST and SGST are not equal",
                f"CGST {rupees(taxes['CGST'])} and SGST {rupees(taxes['SGST'])} should be the same amount.", voucherFix, invoice)

        # 3. Tax amount matches rate x taxable value
        expected = sum(line.taxable * line.rate / 100 for line in invoice.lines)
        charged = taxes["CGST"] + taxes["SGST"] + taxes["IGST"]
        if invoice.lines and abs(expected - charged) > 1.0:
            difference = (f"Items at their GST rates give {rupees(expected)} tax, the invoice charges {rupees(charged)} "
                          f"({'more' if charged > expected else 'less'} by {rupees(abs(charged - expected))}).")
            if invoice.otherCharges and charged > expected:
                add("warning", "taxAmount", "Tax amount: check the extra charges", difference +
                    f" The invoice also has other charges (freight, packing…) of {rupees(invoice.otherCharges)}; "
                    "if those carry GST the difference is fine.", voucherFix, invoice)
            else:
                add("error", "taxAmount", "Tax amount does not match the rates",
                    difference + " A tax ledger was probably typed in by hand or left out.", voucherFix, invoice)

        # 4. Item lines: rate slab and HSN
        for line in invoice.lines:
            slabs = slabsFrom if invoice.date and invoice.date >= gst2Start else slabsBefore
            if line.rate not in slabs:
                removed = line.rate in (12, 28) and slabs is slabsFrom
                add("error" if removed else "warning", "rateSlab",
                    "Old GST rate after 22 Sep 2025" if removed else "Unusual GST rate",
                    f"{line.item} is billed at {line.rate:g}%. "
                    + ("The 12% slab ended on 22 Sep 2025 (drip and sprinkler items are now 5%; most 12% items moved to 5% or 18%). Check the item's current rate."
                       if removed else "This is not a normal GST slab."),
                    itemFix.format(item=line.item, section="GST Rate & Related Details") + " Add the new rate from 22-Sep-2025 rather than overwriting the old one.",
                    invoice)
            digits = re.sub(r"\D", "", line.hsn)
            if not digits:
                add("error", "hsnMissing", "Item without HSN code", f"{line.item} has no HSN code on this invoice.",
                    itemFix.format(item=line.item, section="HSN/SAC & Related Details"), invoice)
            elif len(digits) < hsnDigits:
                add("warning", "hsnShort", f"HSN shorter than {hsnDigits} digits",
                    f"{line.item} has HSN {line.hsn}; the shop needs at least {hsnDigits} digits.",
                    itemFix.format(item=line.item, section="HSN/SAC & Related Details"), invoice)

        # 5. e-Invoice and e-Way Bill
        if settings.get("eInvoice", True) and gstin and not gstinProblem(gstin) and not invoice.irn:
            add("error", "noIrn", "B2B invoice without e-Invoice (IRN)",
                "This sale to a registered customer has no IRN. Without it the invoice is not valid for the buyer's credit.",
                "Gateway of Tally > Display More Reports > GST Reports > e-Invoice, select the invoice and send it.", invoice)
        if invoice.value > eWayBillLimit and not invoice.eWayBill:
            add("warning", "noEWayBill", "No e-Way Bill on a big invoice",
                f"Invoice value {rupees(invoice.value)} is above {rupees(eWayBillLimit)}. Goods moving by vehicle need an e-Way Bill. "
                "Ignore if the customer carried the goods only a short exempt distance or no goods moved.",
                "Gateway of Tally > Display More Reports > GST Reports > e-Way Bill.", invoice)

    # 6. Invoice numbers: duplicates and gaps
    counts = Counter(i.number for i in invoices if i.number)
    for number, count in sorted(counts.items()):
        if count > 1:
            first = next(i for i in invoices if i.number == number)
            add("error", "duplicateNumber", "Same invoice number used twice",
                f"Invoice number {number} appears {count} times. Each invoice number must be unique in a financial year.",
                "Day Book: find both invoices and renumber one (Voucher Type > Method of Voucher Numbering should be Automatic).", first)
    series = defaultdict(list)
    for invoice in invoices:
        match = re.match(r"^(.*?)(\d+)$", invoice.number or "")
        if match:
            series[(invoice.voucherType, match.group(1))].append(int(match.group(2)))
    for (voucherType, prefix), numbers in sorted(series.items()):
        present = set(numbers)
        if max(numbers) - min(numbers) > 2 * len(present) + 500:  # one mistyped huge number, not a real gap
            add("warning", "numberOdd", f"Invoice numbers in {voucherType} jump a lot",
                f"Numbers run from {prefix}{min(numbers)} to {prefix}{max(numbers)} for only {len(present)} invoices. "
                "Look for an invoice number typed wrongly.", "Day Book: sort by voucher number and look at the first and last ones.")
            continue
        missing = [n for n in range(min(numbers), max(numbers)) if n not in present]
        if missing:
            shown = ", ".join(f"{prefix}{n}" for n in missing[:10]) + (" …" if len(missing) > 10 else "")
            add("info", "numberGap", f"{len(missing)} invoice number(s) missing in {voucherType}",
                f"Missing: {shown}. Fine if they were deleted on purpose, but GSTR-1 document summary must show them as cancelled.",
                "Check Day Book for the missing numbers; deleted invoices should be marked cancelled instead (Alt+X).")
    return groupFindings(findings)


levelOrder = {"error": 0, "warning": 1, "info": 2}


def report(invoices: list, findings: list) -> dict:
    """Totals for the page and the terminal."""
    live = [i for i in invoices if not i.cancelled and not i.optional]
    badInvoices = {n for f in findings if f.level == "error" for n in (f.invoices or [f.number]) if n}
    byCode = Counter(f.code for f in findings)
    return {
        "invoices": len(invoices),
        "liveInvoices": len(live),
        "cancelled": sum(1 for i in invoices if i.cancelled),
        "taxable": round(sum(i.taxable for i in live), 2),
        "tax": round(sum(i.taxes["CGST"] + i.taxes["SGST"] + i.taxes["IGST"] for i in live), 2),
        "b2b": sum(1 for i in live if i.partyGstin),
        "errors": sum(1 for f in findings if f.level == "error"),
        "warnings": sum(1 for f in findings if f.level == "warning"),
        "infos": sum(1 for f in findings if f.level == "info"),
        "invoicesWithErrors": len(badInvoices),
        "problems": len(findings),
        "byCode": dict(byCode),
    }


def sortFindings(findings: list) -> list:
    return sorted(findings, key=lambda f: (levelOrder[f.level], f.date, f.number, f.code))
