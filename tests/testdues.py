import unittest
from datetime import date

from munshi.dues import bucketFor, buildDues, cleanMobile, summary

asOn = date(2026, 12, 3)
customers = [
    {"Name": "Ramesh", "Mobile": "+91 98490 12345", "CreditDays": 30.0},
    {"Name": "Suresh", "Mobile": "", "CreditDays": 0.0},
    {"Name": "Paid Up", "Mobile": "9000000000", "CreditDays": 0.0},
]
bills = [
    {"Parent": "Ramesh", "Name": "B1", "BillDate": date(2026, 9, 4), "ClosingBalance": -10000.0, "OverdueDays": 60.0},
    {"Parent": "Ramesh", "Name": "B2", "BillDate": date(2026, 11, 23), "ClosingBalance": -2500.0, "OverdueDays": 0.0},
    {"Parent": "Ramesh", "Name": "Adv", "BillDate": date(2026, 11, 30), "ClosingBalance": 1500.0, "OverdueDays": 0.0},
    {"Parent": "Suresh", "Name": "B3", "BillDate": date(2026, 11, 13), "ClosingBalance": -4000.0, "OverdueDays": 20.0},
    {"Parent": "Paid Up", "Name": "B4", "BillDate": date(2026, 8, 1), "ClosingBalance": 0.0, "OverdueDays": 0.0},
    {"Parent": "Unknown Party", "Name": "B5", "BillDate": date(2026, 12, 1), "ClosingBalance": -700.0, "OverdueDays": 0.0},
    {"Parent": "", "Name": "orphan", "BillDate": None, "ClosingBalance": -1.0, "OverdueDays": 0.0},
]


class Dues(unittest.TestCase):
    def testBillDateBasis(self):
        dues = buildDues(customers, bills, asOn, "billDate")
        self.assertEqual([d.name for d in dues], ["Ramesh", "Suresh", "Unknown Party"])
        ramesh = dues[0]
        self.assertEqual(ramesh.owed, 12500.0)
        self.assertEqual(ramesh.advance, 1500.0)
        self.assertEqual(ramesh.net, 11000.0)
        self.assertEqual(ramesh.days, 90)          # 4 Sep to 3 Dec
        self.assertEqual(ramesh.bucket, "61-90")
        self.assertEqual(ramesh.mobile, "9849012345")
        self.assertEqual(ramesh.oldest.number, "B1")

    def testDueDateBasisUsesTallyOverdueDays(self):
        dues = buildDues(customers, bills, asOn, "dueDate")
        byName = {d.name: d for d in dues}
        self.assertEqual(byName["Ramesh"].days, 60)
        self.assertEqual(byName["Suresh"].days, 20)

    def testNotYetDueShowsZeroDays(self):
        future = [{"Parent": "Ramesh", "Name": "F1", "BillDate": date(2026, 12, 10), "ClosingBalance": -100.0, "OverdueDays": -25.0}]
        for basis in ("billDate", "dueDate"):
            [due] = buildDues(customers, future, asOn, basis)
            self.assertEqual(due.days, 0)

    def testSummary(self):
        s = summary(buildDues(customers, bills, asOn))
        self.assertEqual(s["customers"], 3)
        self.assertEqual(s["total"], 11000.0 + 4000.0 + 700.0)
        self.assertEqual(s["byBucket"]["61-90"], 11000.0)
        self.assertEqual(s["missingMobile"], 2)

    def testFullyAdvancedCustomerHidden(self):
        dues = buildDues([{"Name": "X", "Mobile": "", "CreditDays": 0}],
                         [{"Parent": "X", "Name": "a", "BillDate": asOn, "ClosingBalance": -100.0, "OverdueDays": 0},
                          {"Parent": "X", "Name": "b", "BillDate": asOn, "ClosingBalance": 300.0, "OverdueDays": 0}], asOn)
        self.assertEqual(dues, [])

    def testBadBasis(self):
        with self.assertRaises(ValueError):
            buildDues([], [], asOn, "whenever")

    def testBuckets(self):
        self.assertEqual([bucketFor(d) for d in (-3, 0, 30, 31, 60, 61, 90, 91, 400)],
                         ["0-30", "0-30", "0-30", "31-60", "31-60", "61-90", "61-90", "90+", "90+"])

    def testCleanMobile(self):
        cases = {"9849012345": "9849012345", "+91 98490-12345": "9849012345", "09849012345": "9849012345",
                 "919849012345": "9849012345", "98490 12345, 9000000000": "9849012345", "0866 2421234": "",
                 "12345": "", "": "", None: "", "5849012345": ""}
        for raw, expected in cases.items():
            self.assertEqual(cleanMobile(raw), expected, raw)


if __name__ == "__main__":
    unittest.main()
