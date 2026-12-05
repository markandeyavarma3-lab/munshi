import json
import threading
import unittest
import urllib.request
from datetime import date
from urllib.error import HTTPError

from munshi.fakecompany import fakeTransport
from munshi.reminders import ReminderLog
from munshi.settings import defaults
from munshi.tally import TallyClient, TallyError
from munshi.web import DuesService, serve

asOn = date(2026, 12, 3)


class BrokenClient:
    def customers(self):
        raise TallyError("Cannot reach Tally at http://x:9000")

    def billsReceivable(self, asOn=None):
        return []


class WebTests(unittest.TestCase):
    def startServer(self, client, pin="", demo=False):
        settings = dict(defaults, shopPhone="9999999999")
        self.service = DuesService(client, settings, ReminderLog(), demo=demo, today=lambda: asOn)
        server = serve(self.service, "127.0.0.1", 0, pin)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(self, path, body=None, pin=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method="POST" if data else "GET",
                                         headers={"Content-Type": "application/json", **({"Munshipin": pin} if pin else {})})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def testPageAndDuesAndReminder(self):
        self.startServer(TallyClient(transport=fakeTransport(asOn)))
        status, page = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Munshi", page)
        status, body = self.call("/api/dues")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertGreater(data["summary"]["customers"], 10)
        first = next(c for c in data["customers"] if c["mobile"])
        self.assertTrue(first["whatsapp"].startswith("https://wa.me/91" + first["mobile"]))
        noMobile = [c for c in data["customers"] if not c["mobile"]]
        self.assertTrue(noMobile and all(c["whatsapp"] == "" for c in noMobile))
        status, body = self.call("/api/reminded", {"name": first["name"], "amount": first["net"]})
        self.assertEqual(status, 200)
        data = json.loads(self.call("/api/dues")[1])
        again = next(c for c in data["customers"] if c["name"] == first["name"])
        self.assertTrue(again["lastReminded"])

    def testDemoLinksHaveNoNumber(self):
        self.startServer(TallyClient(transport=fakeTransport(asOn)), demo=True)
        data = json.loads(self.call("/api/dues")[1])
        self.assertTrue(data["demo"])
        withMobile = [c for c in data["customers"] if c["mobile"]]
        self.assertTrue(withMobile and all(c["whatsapp"].startswith("https://wa.me/?text=") for c in withMobile))
        self.assertTrue(all(c["whatsapp"] == "" for c in data["customers"] if not c["mobile"]))

    def testPin(self):
        self.startServer(TallyClient(transport=fakeTransport(asOn)), pin="4321")
        self.assertEqual(self.call("/api/dues")[0], 401)
        self.assertEqual(self.call("/api/dues", pin="0000")[0], 401)
        self.assertEqual(self.call("/api/dues", pin="4321")[0], 200)
        self.assertEqual(self.call("/api/reminded", {"name": "x", "amount": 1})[0], 401)
        self.assertEqual(self.call("/")[0], 200)  # the page itself loads, then asks for the PIN

    def testTallyDownGives503(self):
        self.startServer(BrokenClient())
        status, body = self.call("/api/dues")
        self.assertEqual(status, 503)
        self.assertIn("Cannot reach Tally", json.loads(body)["error"])

    def testBadReminderBody(self):
        self.startServer(TallyClient(transport=fakeTransport(asOn)))
        self.assertEqual(self.call("/api/reminded", {"amount": 5})[0], 400)
        self.assertEqual(self.call("/nothing")[0], 404)


if __name__ == "__main__":
    unittest.main()
