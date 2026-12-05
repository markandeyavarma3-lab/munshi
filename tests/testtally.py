import unittest
from datetime import date

from munshi.fakecompany import fakeTransport
from munshi.tally import (Field, ReadOnlyViolation, TallyClient, TallyError, billFields, buildCollectionRequest,
                          checkReadOnly, cleanXml, customerFields, parseRows)


class ReadOnlyGuard(unittest.TestCase):
    def testExportAllowed(self):
        checkReadOnly(buildCollectionRequest("Ledger", customerFields))

    def testImportRefused(self):
        for xml in ["<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER></ENVELOPE>",
                    "<ENVELOPE><HEADER><TALLYREQUEST>Import</TALLYREQUEST></HEADER></ENVELOPE>",
                    "<ENVELOPE><HEADER><TALLYREQUEST>Export</TALLYREQUEST></HEADER><BODY><IMPORTDATA/></BODY></ENVELOPE>",
                    "<ENVELOPE><HEADER><TALLYREQUEST>Export</TALLYREQUEST></HEADER><BODY><VOUCHER ACTION=\"Create\"/></BODY></ENVELOPE>",
                    "<ENVELOPE></ENVELOPE>"]:
            with self.assertRaises(ReadOnlyViolation, msg=xml):
                checkReadOnly(xml)

    def testClientNeverSendsImport(self):
        sent = []
        client = TallyClient(transport=lambda x: sent.append(x) or "<DATA/>")
        with self.assertRaises(ReadOnlyViolation):
            client.send("<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER></ENVELOPE>")
        self.assertEqual(sent, [])


class RequestShape(unittest.TestCase):
    def testRequestHasCompanyDateFilterAndEscapes(self):
        xml = buildCollectionRequest("Bill", billFields, '$$IsEqual:$X:"A & B"', company="Sri Sai & Co", asOn=date(2026, 12, 3))
        self.assertIn("<SVCURRENTCOMPANY>Sri Sai &amp; Co</SVCURRENTCOMPANY>", xml)
        self.assertIn("<SVTODATE>03-Dec-2026</SVTODATE>", xml)
        self.assertIn("<TYPE>Bill</TYPE>", xml)
        self.assertIn('"A &amp; B"', xml)
        self.assertIn("<FIELDS>FldBillDate,FldName,FldClosingBalance,FldParent,FldOverdueDays</FIELDS>", xml)
        self.assertNotIn("_", xml.replace("$_OverDueDays", "").replace("$_PrimaryGroup", ""))

    def testNoFilterNoFetch(self):
        xml = buildCollectionRequest("Ledger", customerFields)
        self.assertNotIn("<FILTER>", xml)
        self.assertNotIn("SVCURRENTCOMPANY", xml)


class Parsing(unittest.TestCase):
    fields = [Field("Name"), Field("ClosingBalance", "amount"), Field("BillDate", "date"), Field("OverdueDays", "number")]

    def testRowsAndTypes(self):
        xml = ("<DATA><ROW><NAME>Ramesh &amp; Sons</NAME><CLOSINGBALANCE>-12,500.50</CLOSINGBALANCE>"
               "<BILLDATE>2026-10-01</BILLDATE><OVERDUEDAYS>33</OVERDUEDAYS></ROW>"
               "<ROW><NAME>Empty</NAME><CLOSINGBALANCE></CLOSINGBALANCE><BILLDATE></BILLDATE></ROW></DATA>")
        rows = parseRows(xml, self.fields)
        self.assertEqual(rows[0], {"Name": "Ramesh & Sons", "ClosingBalance": -12500.5,
                                   "BillDate": date(2026, 10, 1), "OverdueDays": 33.0})
        self.assertEqual(rows[1], {"Name": "Empty", "ClosingBalance": 0.0, "BillDate": None, "OverdueDays": 0.0})

    def testControlCharactersRemoved(self):
        xml = "<DATA><ROW><NAME>Bad&#4;Name\x04</NAME></ROW></DATA>"
        self.assertEqual(parseRows(xml, [Field("Name")])[0]["Name"], "BadName")
        self.assertEqual(cleanXml("a&#10;b&#4;c"), "a&#10;bc")  # keeps newline entity

    def testTallyErrorAnswer(self):
        xml = "<ENVELOPE><BODY><DATA><LINEERROR>Could not find Report 'X'!</LINEERROR></DATA></BODY></ENVELOPE>"
        with self.assertRaisesRegex(TallyError, "Could not find Report"):
            parseRows(xml, self.fields)

    def testNotXml(self):
        with self.assertRaises(TallyError):
            parseRows("<html>oops", self.fields)

    def testUnreachableTallyGivesFriendlyError(self):
        client = TallyClient("127.0.0.1", 9, timeout=2)  # port 9: nothing listens
        with self.assertRaisesRegex(TallyError, "Cannot reach Tally"):
            client.customers()


class FakeTallyRoundTrip(unittest.TestCase):
    def testCustomersAndBillsThroughXml(self):
        asOn = date(2026, 12, 3)
        client = TallyClient(transport=fakeTransport(asOn))
        customers = client.customers()
        bills = client.billsReceivable(asOn)
        self.assertEqual(len(customers), 60)
        self.assertTrue(all(isinstance(b["BillDate"], date) for b in bills))
        self.assertTrue(any(b["ClosingBalance"] > 0 for b in bills))  # some advances
        self.assertTrue(any(c["Mobile"] == "" for c in customers))   # some missing mobiles


if __name__ == "__main__":
    unittest.main()
