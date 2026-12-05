import unittest
from datetime import date
from urllib.parse import unquote

from munshi.whatsapp import defaultTemplate, link, message, rupees


class WhatsApp(unittest.TestCase):
    def testRupees(self):
        self.assertEqual(rupees(0), "₹0")
        self.assertEqual(rupees(999), "₹999")
        self.assertEqual(rupees(1000), "₹1,000")
        self.assertEqual(rupees(123456), "₹1,23,456")
        self.assertEqual(rupees(12345678.5), "₹1,23,45,678.50")
        self.assertEqual(rupees(-2500), "-₹2,500")

    def testTinyNegativeIsZero(self):
        self.assertEqual(rupees(-0.004), "₹0")
        self.assertEqual(rupees(-5), "-₹5")

    def testMessageAndLink(self):
        text = message(defaultTemplate, "Ramesh", 18450, date(2026, 10, 12), "Waterbase Technologies, Eluru", "9999999999")
        self.assertIn("Namaste Ramesh garu, ₹18,450 is pending with Waterbase Technologies, Eluru since 12 Oct 2026.", text)
        url = link("9849012345", text)
        self.assertTrue(url.startswith("https://wa.me/919849012345?text="))
        self.assertEqual(unquote(url.split("text=")[1]), text)

    def testNoShopPhoneDropsThatSentence(self):
        text = message(defaultTemplate, "Ramesh", 100, date(2026, 10, 12), "Waterbase", "")
        self.assertNotIn("call", text)
        self.assertTrue(text.endswith("Please pay at your earliest convenience. Thank you."))

    def testBadTemplate(self):
        with self.assertRaises(ValueError):
            message("Hi {nme}", "A", 1, None, "S", "P")

    def testBadMobile(self):
        with self.assertRaises(ValueError):
            link("12345", "x")


if __name__ == "__main__":
    unittest.main()
