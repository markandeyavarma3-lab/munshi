import json
import threading
import unittest
import urllib.request
from datetime import date
from urllib.error import HTTPError

from munshi.fakecompany import fakeTransport, makeSales, plantedCodes
from munshi.gst import (Invoice, ItemLine, buildInvoices, checkInvoices, gstinCheckCharacter, gstinProblem,
                        report)
from munshi.reminders import ReminderLog
from munshi.settings import defaults
from munshi.tally import TallyClient, buildCollectionRequest, checkReadOnly, convert, itemLineFields
from munshi.web import DuesService, GstService, lastMonth, serve

goodGstin = "37" + "ABCDE1234F" + "1Z"
goodGstin += gstinCheckCharacter(goodGstin)
otherStateGstin = "36" + "PQRSX6789K" + "1Z"
otherStateGstin += gstinCheckCharacter(otherStateGstin)


def invoice(number="WB/1", day=date(2026, 11, 10), party="Farmer", gstin="", place="Andhra Pradesh",
            lines=((100000.0, 18.0, "39172390"),), taxes=None, irn="x", eWayBill="", value=None, **extra):
    items = [ItemLine(f"Item {i}", hsn, rate, taxable) for i, (taxable, rate, hsn) in enumerate(lines)]
    tax = round(sum(l.taxable * l.rate / 100 for l in items), 2)
    if taxes is None:
        taxes = {"CGST": tax / 2, "SGST": tax / 2, "IGST": 0.0} if place == "Andhra Pradesh" else {"CGST": 0.0, "SGST": 0.0, "IGST": tax}
    taxes = dict({"Cess": 0.0}, **taxes)
    total = value if value is not None else sum(l.taxable for l in items) + tax
    return Invoice(number, number, day, "Sales", party, gstin, place, irn if gstin else "", eWayBill or ("EWB1" if total > 50000 else ""),
                   value=total, taxes=taxes, lines=items, **extra)


def codes(findings):
    return sorted(f.code for f in findings)


class GstinTests(unittest.TestCase):
    def testPublishedSamplesAreValid(self):
        for sample in ("27AAPFU0939F1ZV", "29AAGCB7383J1Z4"):
            self.assertEqual(gstinProblem(sample), "")

    def testMistakes(self):
        self.assertIn("wrong last character", gstinProblem("27AAPFU0939F1ZA"))
        self.assertIn("right shape", gstinProblem("27AAPFU0939F1Z"))
        self.assertIn("right shape", gstinProblem(""))
        bad = "99ABCDE1234F1Z"
        self.assertIn("not a state code", gstinProblem(bad + gstinCheckCharacter(bad)))
        self.assertEqual(gstinProblem(goodGstin.lower()), "")  # small letters are accepted


class CheckTests(unittest.TestCase):
    settings = {"homeState": "Andhra Pradesh", "hsnDigits": 6, "eInvoice": True, "eWayBillLimit": 50000}

    def runCheck(self, invoices, parties=None, **settings):
        return checkInvoices(invoices, dict(self.settings, **settings), parties)

    def testCleanInvoicesGiveNothing(self):
        clean = [invoice("WB/1"), invoice("WB/2", gstin=goodGstin, party="Dealer"),
                 invoice("WB/3", gstin=otherStateGstin, place="Telangana", party="Khammam dealer")]
        self.assertEqual(self.runCheck(clean), [])

    def testTaxType(self):
        local = invoice(taxes={"CGST": 0.0, "SGST": 0.0, "IGST": 18000.0})
        outside = invoice("WB/2", place="Karnataka", taxes={"CGST": 9000.0, "SGST": 9000.0, "IGST": 0.0})
        self.assertEqual(codes(self.runCheck([local, outside])), ["taxType", "taxType"])

    def testHalvesAndAmount(self):
        unequal = invoice(taxes={"CGST": 9000.0, "SGST": 8000.0, "IGST": 0.0})
        self.assertEqual(codes(self.runCheck([unequal])), ["halvesUnequal", "taxAmount"])
        roundedPaisa = invoice(taxes={"CGST": 9000.4, "SGST": 9000.4, "IGST": 0.0})
        self.assertEqual(self.runCheck([roundedPaisa]), [])  # under one rupee is rounding, not an error

    def testRateSlabsAroundGst2(self):
        before = invoice("WB/1", day=date(2025, 9, 21), lines=((10000.0, 12.0, "84248200"),))
        after = invoice("WB/2", day=date(2025, 9, 22), lines=((10000.0, 12.0, "84248200"),))
        odd = invoice("WB/3", lines=((10000.0, 7.0, "84248200"),))
        findings = self.runCheck([before, after, odd])
        self.assertEqual([(f.code, f.level, f.number) for f in findings],
                         [("rateSlab", "error", "WB/2"), ("rateSlab", "warning", "WB/3")])

    def testHsn(self):
        missing = invoice("WB/1", lines=((1000.0, 18.0, ""),))
        short = invoice("WB/2", lines=((1000.0, 18.0, "3917"),))
        self.assertEqual(codes(self.runCheck([missing, short])), ["hsnMissing", "hsnShort"])
        self.assertEqual(codes(self.runCheck([missing, short], hsnDigits=4)), ["hsnMissing"])

    def testIrnAndEWayBill(self):
        noIrn = invoice("WB/1", gstin=goodGstin, irn="")
        noBill = invoice("WB/2", lines=((60000.0, 5.0, "84248200"),))
        noBill.eWayBill = ""
        small = invoice("WB/3", lines=((40000.0, 5.0, "84248200"),))
        self.assertEqual(codes(self.runCheck([noIrn, noBill, small])), ["noEWayBill", "noIrn"])
        self.assertEqual(codes(self.runCheck([noIrn], eInvoice=False)), [])

    def testRegisteredWithoutGstinIsGroupedPerCustomer(self):
        parties = [{"Name": "Dealer", "Gstin": "", "State": "Andhra Pradesh", "RegistrationType": "Regular"}]
        invoices = [invoice(f"WB/{n}", party="Dealer") for n in (1, 2, 3)]
        findings = self.runCheck(invoices, parties)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].code, "gstinMissing")
        self.assertEqual(findings[0].invoices, ["WB/1", "WB/2", "WB/3"])

    def testPlaceOfSupplyFallsBackToLedgerState(self):
        parties = [{"Name": "Dealer", "Gstin": otherStateGstin, "State": "Telangana", "RegistrationType": "Regular"}]
        blank = invoice(party="Dealer", gstin=otherStateGstin, place="Telangana")
        blank.placeOfSupply = ""
        self.assertEqual(self.runCheck([blank], parties), [])
        nowhere = invoice(place="Andhra Pradesh")
        nowhere.placeOfSupply = ""
        self.assertEqual(codes(self.runCheck([nowhere])), ["placeMissing"])

    def testGstinFromOtherStateWarns(self):
        mixed = invoice(gstin=otherStateGstin, party="Dealer")  # Telangana GSTIN, delivered in Andhra Pradesh
        self.assertEqual(codes(self.runCheck([mixed])), ["gstinState"])

    def testNumbersOptionalAndCancelled(self):
        invoices = [invoice("WB/26-27/10"), invoice("WB/26-27/10"), invoice("WB/26-27/13"),
                    invoice("WB/26-27/14", optional=True), invoice("WB/26-27/15", cancelled=True, taxes={"CGST": 1.0, "SGST": 5.0, "IGST": 0.0})]
        findings = self.runCheck(invoices)
        self.assertEqual(codes(findings), ["duplicateNumber", "numberGap", "optional"])
        gap = next(f for f in findings if f.code == "numberGap")
        self.assertIn("WB/26-27/11, WB/26-27/12", gap.detail)


class ReviewFixTests(unittest.TestCase):
    settings = CheckTests.settings

    def testSezCustomerInsideStateTakesIgst(self):
        parties = [{"Name": "SEZ unit", "Gstin": goodGstin, "State": "Andhra Pradesh", "RegistrationType": "Regular - SEZ"}]
        sale = invoice(party="SEZ unit", gstin=goodGstin, taxes={"CGST": 0.0, "SGST": 0.0, "IGST": 18000.0})
        self.assertEqual(checkInvoices([sale], self.settings, parties), [])
        wrong = invoice(party="SEZ unit", gstin=goodGstin)  # CGST + SGST to an SEZ is wrong
        self.assertEqual(codes(checkInvoices([wrong], self.settings, parties)), ["taxType"])

    def testFreightWithGstIsOnlyAWarning(self):
        sale = invoice(taxes={"CGST": 9090.0, "SGST": 9090.0, "IGST": 0.0})  # 18% GST on Rs 1,000 freight too
        sale.otherCharges = 1000.0
        [finding] = checkInvoices([sale], self.settings)
        self.assertEqual((finding.code, finding.level), ("taxAmount", "warning"))
        sale.otherCharges = 0.0
        self.assertEqual(checkInvoices([sale], self.settings)[0].level, "error")

    def testGstinOnLedgerButNotOnInvoice(self):
        parties = [{"Name": "Dealer", "Gstin": goodGstin, "State": "Andhra Pradesh", "RegistrationType": "Regular"}]
        invoices = [invoice("WB/1", party="Dealer"), invoice("WB/2", party="Dealer")]
        for sale in invoices:
            sale.irn = "x"
        [finding] = checkInvoices(invoices, self.settings, parties)
        self.assertEqual((finding.code, finding.invoices), ("gstinNotOnInvoice", ["WB/1", "WB/2"]))

    def testMistypedHugeNumberDoesNotHang(self):
        invoices = [invoice(f"WB/{n}") for n in (1, 2, 3, 999999999)]
        self.assertEqual(codes(checkInvoices(invoices, self.settings)), ["numberOdd"])

    def testOtherChargesFromLedgerLines(self):
        data = {"vouchers": [{"MasterId": "1", "Date": date(2026, 11, 2), "VoucherNumber": "WB/1", "VoucherTypeName": "Sales",
                              "PartyLedgerName": "P", "PartyGstin": "", "PlaceOfSupply": "Andhra Pradesh", "Irn": "",
                              "EWayBill": "", "Cancelled": False, "Optional": False}],
                "ledgerLines": [{"MasterId": "1", "LedgerName": "P", "Amount": -1300.4, "DutyHead": ""},
                                {"MasterId": "1", "LedgerName": "Freight Charges", "Amount": 100.0, "DutyHead": ""},
                                {"MasterId": "1", "LedgerName": "Round Off", "Amount": 0.4, "DutyHead": ""}],
                "itemLines": []}
        self.assertEqual(buildInvoices(data)[0].otherCharges, 100.0)


class TallyRequestTests(unittest.TestCase):
    def testWalkAndPeriodInRequest(self):
        xml = buildCollectionRequest("Voucher", itemLineFields, "$$IsSales:$..VoucherTypeName",
                                     asOn=date(2026, 11, 30), fromDate=date(2026, 11, 1), walk="AllInventoryEntries")
        self.assertIn("<WALK>AllInventoryEntries</WALK>", xml)
        self.assertIn("<SVFROMDATE>01-Nov-2026</SVFROMDATE>", xml)
        self.assertIn("<SVTODATE>30-Nov-2026</SVTODATE>", xml)
        checkReadOnly(xml)  # still a plain Export

    def testConvert(self):
        self.assertTrue(convert("Yes", "flag"))
        self.assertFalse(convert("No", "flag"))
        self.assertEqual(convert("18%", "number"), 18.0)
        self.assertEqual(convert(" 5 % ", "number"), 5.0)

    def testBuildInvoicesSigns(self):
        data = {
            "vouchers": [{"MasterId": "7", "Date": date(2026, 11, 2), "VoucherNumber": "WB/1", "VoucherTypeName": "Sales",
                          "PartyLedgerName": "Dealer", "PartyGstin": goodGstin.lower() + " ", "PlaceOfSupply": "Andhra Pradesh",
                          "Irn": "abc", "EWayBill": "", "Cancelled": False, "Optional": False}],
            "ledgerLines": [{"MasterId": "7", "LedgerName": "Dealer", "Amount": -1180.0, "DutyHead": ""},
                            {"MasterId": "7", "LedgerName": "Output CGST", "Amount": 90.0, "DutyHead": "Central Tax"},
                            {"MasterId": "7", "LedgerName": "Output SGST", "Amount": 90.0, "DutyHead": "State Tax"},
                            {"MasterId": "99", "LedgerName": "Other", "Amount": 5.0, "DutyHead": ""}],
            "itemLines": [{"MasterId": "7", "StockItemName": "Pipe", "Hsn": "39172390", "Rate": 18.0, "Amount": 1000.0}],
        }
        [built] = buildInvoices(data)
        self.assertEqual(built.value, 1180.0)
        self.assertEqual(built.partyGstin, goodGstin)
        self.assertEqual(built.taxes["CGST"], 90.0)
        self.assertEqual(built.taxable, 1000.0)
        self.assertEqual(built.otherCharges, 0.0)


class FakeShopTests(unittest.TestCase):
    def testDemoMonthFindsEveryPlantedMistake(self):
        client = TallyClient(transport=fakeTransport(date(2026, 12, 3)))
        data = client.salesInvoices(date(2026, 11, 1), date(2026, 11, 30))
        invoices = buildInvoices(data)
        findings = checkInvoices(invoices, defaults, data["parties"])
        self.assertEqual(sorted(set(f.code for f in findings)), sorted(plantedCodes))
        totals = report(invoices, findings)
        self.assertGreater(totals["liveInvoices"], 150)
        self.assertEqual(totals["cancelled"], 1)

    def testSamePeriodSameData(self):
        a = makeSales(date(2026, 11, 1), date(2026, 11, 30))
        b = makeSales(date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual(a["vouchers"], b["vouchers"])

    def testShortPeriodHasNoPlantedMistakes(self):
        data = makeSales(date(2026, 11, 3), date(2026, 11, 4))
        findings = checkInvoices(buildInvoices(data), defaults, data["parties"])
        self.assertEqual(findings, [])


class GstWebTests(unittest.TestCase):
    today = date(2026, 12, 3)

    def startServer(self, pin=""):
        client = TallyClient(transport=fakeTransport(self.today))
        dues = DuesService(client, dict(defaults), ReminderLog(), today=lambda: self.today)
        gst = GstService(client, dict(defaults), demo=True, today=lambda: self.today)
        server = serve(dues, "127.0.0.1", 0, pin, gstService=gst)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def get(self, path, pin=None):
        request = urllib.request.Request(self.base + path, headers={"Munshipin": pin} if pin else {})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def testLastMonthDefault(self):
        self.assertEqual(lastMonth(date(2026, 12, 3)), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(lastMonth(date(2026, 1, 15)), (date(2025, 12, 1), date(2025, 12, 31)))

    def testPageAndApi(self):
        self.startServer()
        status, page = self.get("/gst")
        self.assertEqual(status, 200)
        self.assertIn(b"GST check", page)
        status, body = self.get("/api/gst")
        data = json.loads(body)
        self.assertEqual((status, data["from"], data["to"]), (200, "2026-11-01", "2026-11-30"))
        self.assertTrue(data["demo"])
        self.assertEqual(data["findings"][0]["level"], "error")  # errors come first
        status, body = self.get("/api/gst?from=2026-10-01&to=2026-10-31&refresh=1")
        self.assertEqual((status, json.loads(body)["from"]), (200, "2026-10-01"))

    def testBadPeriods(self):
        self.startServer()
        self.assertEqual(self.get("/api/gst?from=2026-11-30&to=2026-11-01")[0], 400)
        self.assertEqual(self.get("/api/gst?from=2026-01-01&to=2026-11-30")[0], 400)
        self.assertEqual(self.get("/api/gst?from=nonsense&to=2026-11-30")[0], 400)

    def testNegativeLengthDoesNotHang(self):
        self.startServer()
        import http.client
        connection = http.client.HTTPConnection(self.base.replace("http://", ""), timeout=5)
        connection.putrequest("POST", "/api/reminded")
        connection.putheader("Content-Length", "-5")
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 400)

    def testGstResultsExpire(self):
        calls = []
        client = TallyClient(transport=fakeTransport(self.today))
        original = client.salesInvoices
        client.salesInvoices = lambda *a: calls.append(1) or original(*a)
        fresh = GstService(client, dict(defaults), today=lambda: self.today, cacheSeconds=0)
        fresh.check(); fresh.check()
        self.assertEqual(len(calls), 2)
        kept = GstService(client, dict(defaults), today=lambda: self.today)
        kept.check(); kept.check()
        self.assertEqual(len(calls), 3)

    def testPin(self):
        self.startServer(pin="4321")
        self.assertEqual(self.get("/api/gst")[0], 401)
        self.assertEqual(self.get("/api/gst", pin="4321")[0], 200)
        self.assertEqual(self.get("/gst")[0], 200)


if __name__ == "__main__":
    unittest.main()
