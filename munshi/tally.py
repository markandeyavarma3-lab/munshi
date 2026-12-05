"""Read data from TallyPrime over its XML port (default 9000). Standard library only.

    client = TallyClient("192.168.1.10", 9000, company="Waterbase Technologies")
    client.customers()          # Sundry Debtors with mobile and credit days
    client.billsReceivable()    # pending customer bills with overdue days
    client.salesInvoices(fromDate, toDate)  # for the GST check: invoices, ledger lines, item lines

How it asks Tally: an Export request carrying a tiny inline report that returns flat rows
(<DATA><ROW>...</ROW></DATA>). This request shape and the Ledger/Bill field expressions follow
dhananjay1405/tally-mcp-server (MIT), which uses them against real TallyPrime.

Safety: this client is read only. Any request that is not an Export is refused before it is sent.
"""
from __future__ import annotations

import re
import urllib.request
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional
from xml.sax.saxutils import escape


class TallyError(RuntimeError):
    """Tally could not be reached, or answered with something we cannot read."""


class ReadOnlyViolation(TallyError):
    """Someone tried to send a request that could change Tally data."""


@dataclass
class Field:
    """One column to read. `expression` is a TDL formula; empty means read the method `name` as is."""
    name: str
    kind: str = "text"  # text, amount, number, date, flag (Yes/No)
    expression: str = ""


# Customers: ledgers whose primary group is Sundry Debtors.
customerFields = [
    Field("Name"),
    Field("Mobile", "text", 'if NOT $$IsEmpty:$LedgerMobile then $LedgerMobile else ""'),
    Field("CreditDays", "number", "$$Number:$BillCreditPeriod"),
    Field("ClosingBalance", "amount"),
]
debtorFilter = '$$IsEqual:($_PrimaryGroup:Group:$Parent):"Sundry Debtors"'

# Pending bills of customers. Bill objects sit under a party ledger ($Parent).
billFields = [
    Field("BillDate", "date"),
    Field("Name"),
    Field("ClosingBalance", "amount"),
    Field("Parent"),
    Field("OverdueDays", "number", "$_OverDueDays"),
]
billDebtorFilter = '$$IsEqual:($_PrimaryGroup:Group:($Parent:Ledger:$Parent)):"Sundry Debtors"'

# GST check. Field names come from Tally's own schema and invoice print pages (see tallyknowledge);
# NOT yet tried on the shop's Tally: run `python3 -m munshi gstcheck` on a real month first.
partyFields = [
    Field("Name"),
    Field("Gstin", "text", "$PartyGSTIN"),
    Field("State", "text", "$LedStateName"),
    Field("RegistrationType", "text", "$GSTRegistrationType"),
]
salesFilter = "$$IsSales:$VoucherTypeName"
voucherFields = [
    Field("MasterId", "text", "$MasterID"),
    Field("Date", "date"),
    Field("VoucherNumber"),
    Field("VoucherTypeName"),
    Field("PartyLedgerName"),
    Field("PartyGstin", "text", "$PartyGSTIN"),
    Field("PlaceOfSupply", "text", "$PlaceOfSupply"),
    Field("Irn", "text", "$IRN"),
    Field("EWayBill", "text", "$$CollectionField:$BillNumber:First:EWayBillDetails"),
    Field("Cancelled", "flag", 'if $IsCancelled then "Yes" else "No"'),
    Field("Optional", "flag", 'if $IsOptional then "Yes" else "No"'),
]
# Walked collections: one row per ledger line or item line; $.. reads the voucher that owns the line.
walkedSalesFilter = "$$IsSales:$..VoucherTypeName"
ledgerLineFields = [
    Field("MasterId", "text", "$..MasterID"),
    Field("LedgerName"),
    Field("Amount", "amount"),
    Field("DutyHead", "text", "$GSTDutyHead:Ledger:$LedgerName"),
]
itemLineFields = [
    Field("MasterId", "text", "$..MasterID"),
    Field("StockItemName"),
    Field("Hsn", "text", "$GSTItemHSNCodeEx"),
    Field("Rate", "number", "$$String:$GSTClsfnIGSTRateEx"),
    Field("Amount", "amount"),
]


def setExpression(field: Field) -> str:
    """TDL formula that turns a field into plain text Python can read."""
    if field.expression:
        return field.expression
    value = "$" + field.name
    if field.kind == "date":
        return f'if $$IsEmpty:{value} then "" else $$PyrlYYYYMMDDFormat:{value}:"-"'
    if field.kind == "amount":
        # debit comes out negative, credit positive
        return f'$$StringFindAndReplace:(if $$IsDebit:{value} then -$$NumValue:{value} else $$NumValue:{value}):"(-)":"-"'
    if field.kind == "number":
        return f'if $$IsEmpty:{value} then 0 else $$StringFindAndReplace:($$String:{value}):"(-)":"-"'
    return value


def buildCollectionRequest(collectionType: str, fields: list, filterExpression: str = "",
                           company: str = "", asOn: Optional[date] = None, fromDate: Optional[date] = None,
                           walk: str = "") -> str:
    """Build the Export envelope with an inline report over one Tally collection.

    asOn/fromDate set Tally's period; walk (for example AllLedgerEntries) gives one row per line inside each object.
    """
    statics = "<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
    if fromDate:
        statics += f"<SVFROMDATE>{fromDate.strftime('%d-%b-%Y')}</SVFROMDATE>"
    if asOn:
        statics += f"<SVTODATE>{asOn.strftime('%d-%b-%Y')}</SVTODATE>"
    if company:
        statics += f"<SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY>"
    fieldNames = ",".join(f"Fld{f.name}" for f in fields)
    fieldDefs = "".join(
        f'<FIELD NAME="Fld{f.name}"><SET>{escape(setExpression(f))}</SET><XMLTAG>{f.name.upper()}</XMLTAG></FIELD>'
        for f in fields)
    filterPart = ""
    filterSystem = ""
    if filterExpression:
        filterPart = f"<FILTER>FltMunshi</FILTER><FETCH>{fieldNames}</FETCH>"
        filterSystem = f'<SYSTEM TYPE="Formulae" NAME="FltMunshi">{escape(filterExpression)}</SYSTEM>'
    return (
        "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST><TYPE>Data</TYPE>"
        "<ID>MunshiReport</ID></HEADER><BODY><DESC>"
        f"<STATICVARIABLES>{statics}</STATICVARIABLES>"
        "<TDL><TDLMESSAGE>"
        '<REPORT NAME="MunshiReport"><FORMS>MunshiForm</FORMS></REPORT>'
        '<FORM NAME="MunshiForm"><PARTS>MunshiPart</PARTS><XMLTAG>DATA</XMLTAG></FORM>'
        '<PART NAME="MunshiPart"><LINES>MunshiLine</LINES><REPEAT>MunshiLine : MunshiCollection</REPEAT>'
        "<SCROLLED>Vertical</SCROLLED></PART>"
        f'<LINE NAME="MunshiLine"><FIELDS>{fieldNames}</FIELDS><XMLTAG>ROW</XMLTAG></LINE>'
        f"{fieldDefs}"
        f'<COLLECTION NAME="MunshiCollection"><TYPE>{escape(collectionType)}</TYPE>'
        f'{f"<WALK>{escape(walk)}</WALK>" if walk else ""}{filterPart}</COLLECTION>'
        f"{filterSystem}"
        "</TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )


def checkReadOnly(xmlText: str) -> None:
    """Refuse anything except an Export request. Called before every send."""
    match = re.search(r"<TALLYREQUEST>\s*([^<]*?)\s*</TALLYREQUEST>", xmlText, re.I)
    if not match or match.group(1).strip().lower() != "export":
        raise ReadOnlyViolation("Munshi is read only: only Export requests may be sent to Tally")
    if re.search(r"<\s*IMPORTDATA\b|<\s*ACTION\b|\bACTION\s*=", xmlText, re.I):
        raise ReadOnlyViolation("Munshi is read only: request contains import or action parts")


badCharacterEntity = re.compile(r"&#(?:x0*[0-8bcef]|x0*1[0-9a-f]|0*(?:[0-8]|1[124-9]|2[0-9]|3[01]));", re.I)
badCharacter = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def cleanXml(text: str) -> str:
    """Tally sometimes sends control characters (as raw bytes or &#4; style entities) that break XML parsers."""
    return badCharacter.sub("", badCharacterEntity.sub("", text))


def parseRows(xmlText: str, fields: list) -> list:
    """Turn <DATA><ROW>..</ROW></DATA> into a list of dicts with Python types."""
    try:
        root = ElementTree.fromstring(cleanXml(xmlText))
    except ElementTree.ParseError as error:
        raise TallyError(f"Tally answer is not valid XML: {error}") from error
    if root.tag != "DATA":
        lineError = root.findtext(".//LINEERROR") or root.findtext(".//ERRORS")
        raise TallyError(f"Unexpected answer from Tally ({root.tag}){': ' + lineError if lineError else ''}")
    rows = []
    for row in root.findall("ROW"):
        item = {}
        for field in fields:
            raw = (row.findtext(field.name.upper()) or "").strip()
            item[field.name] = convert(raw, field.kind)
        rows.append(item)
    return rows


def convert(raw: str, kind: str):
    if kind == "flag":
        return raw.lower() in ("yes", "true", "1")
    if kind in ("amount", "number"):
        cleaned = raw.replace(",", "").replace("%", "").strip()
        try:
            return float(cleaned) if cleaned else 0.0
        except ValueError:
            return 0.0
    if kind == "date":
        try:
            return date.fromisoformat(raw) if raw else None
        except ValueError:
            return None
    return raw


Transport = Callable[[str], str]


class TallyClient:
    def __init__(self, host: str = "localhost", port: int = 9000, company: str = "",
                 timeout: float = 30, transport: Optional[Transport] = None):
        self.url = f"http://{host}:{port}"
        self.company = company
        self.timeout = timeout
        self.transport = transport or self.httpPost

    def httpPost(self, xmlText: str) -> str:
        request = urllib.request.Request(self.url, data=xmlText.encode("utf-8"),
                                         headers={"Content-Type": "text/xml; charset=utf-8"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
        except OSError as error:
            raise TallyError(f"Cannot reach Tally at {self.url}: is TallyPrime open with the company loaded? ({error})") from error
        for encoding in ("utf-8", "utf-16"):
            try:
                return body.decode(encoding)
            except UnicodeDecodeError:
                continue
        return body.decode("latin-1")

    def send(self, xmlText: str) -> str:
        checkReadOnly(xmlText)
        return self.transport(xmlText)

    def query(self, collectionType: str, fields: list, filterExpression: str = "", asOn: Optional[date] = None,
              fromDate: Optional[date] = None, walk: str = "") -> list:
        request = buildCollectionRequest(collectionType, fields, filterExpression, self.company, asOn, fromDate, walk)
        return parseRows(self.send(request), fields)

    def customers(self) -> list:
        return self.query("Ledger", customerFields, debtorFilter)

    def billsReceivable(self, asOn: Optional[date] = None) -> list:
        return self.query("Bill", billFields, billDebtorFilter, asOn or date.today())

    def parties(self, fromDate: Optional[date] = None, toDate: Optional[date] = None) -> list:
        """Customers with GSTIN, state and registration type (period only matters to the fake shop)."""
        return self.query("Ledger", partyFields, debtorFilter, toDate, fromDate)

    def salesInvoices(self, fromDate: date, toDate: date) -> dict:
        """Everything the GST check needs for one period, in four reads."""
        return {
            "parties": self.parties(fromDate, toDate),
            "vouchers": self.query("Voucher", voucherFields, salesFilter, toDate, fromDate),
            "ledgerLines": self.query("Voucher", ledgerLineFields, walkedSalesFilter, toDate, fromDate, "AllLedgerEntries"),
            "itemLines": self.query("Voucher", itemLineFields, walkedSalesFilter, toDate, fromDate, "AllInventoryEntries"),
        }
