"""The page and its routes: the shell and static files, summary, business and logo upload, clients, live preview, creating and marking invoices, the PDF download, receivables and revenue, and errors as 400s."""

import json
import unittest

from app.pdf.images import png_bytes
from kit.testing import Client, live
from tests.helpers import AppCase, PdfFile


class PageTest(AppCase):
    def test_shell_and_assets(self):
        page = self.c.request("GET", "/ui/")
        self.assertEqual(page.status, 200)
        body = page.body.decode()
        self.assertIn('src="static/app.js"', body)
        self.assertIn('href="static/app.css"', body)
        for path in ("/ui/static/app.js", "/ui/static/app.css", "/ui/kit/kit.js"):
            self.assertEqual(self.c.request("GET", path).status, 200, path)
        self.assertEqual(self.c.request("GET", "/ui/api/summary", key=None).status, 401)
        js = self.c.request("GET", "/ui/static/app.js").body.decode()
        for banned in ("window.open", "alert(", "prompt(", "http://", "https://"):
            self.assertNotIn(banned, js)

    def test_flow(self):
        summary = self.c.get("api/summary")
        self.assertFalse(summary["setup"])
        biz = self.c.post("api/business", {"name": "Northwind", "iban": "DE89370400440532013000", "vat_rate": "19",
                                           "logo": "C:/Windows/notepad.exe"})
        self.assertEqual(biz["iban"], "DE89370400440532013000")
        self.assertEqual(biz["logo"], "")
        logo = self.c.post("api/logo", body=png_bytes(1, 1, bytes([0, 0, 255, 255])))
        self.assertTrue(logo["logo"].endswith(".png"))
        bad = self.c.request("POST", "/ui/api/logo", body=b"not an image")
        self.assertEqual(bad.status, 400)
        client = self.c.post("api/clients", {"name": "Acme", "email": "ap@acme.example", "payment_days": "30"})
        self.assertTrue(client["added"])
        self.assertEqual(client["client"]["payment_days"], 30)
        self.assertEqual(self.c.get("api/clients")["total"], 1)
        preview = self.c.post("api/preview", {"client": "Acme", "items": [
            {"description": "<b>Design</b>", "qty": "2", "price": "50"}, {"description": "", "price": ""}]})
        html = preview["html"]
        self.assertIn("&lt;b&gt;Design&lt;/b&gt;", html)
        self.assertIn("119.00 EUR", html)
        self.assertIn("DRAFT", html)
        self.assertIn("<svg", html)
        self.assertIn("data:image/png;base64,", html)
        made = self.c.post("api/invoices", {"client": "Acme", "items": [{"description": "Design", "qty": 2, "price": 50}]})
        doc = made["document"]
        self.assertEqual(doc["number"], "2026-0001")
        self.assertEqual(doc["due_date"], "2026-04-14")
        got = self.c.get(f"api/invoices/{doc['id']}")
        self.assertIn("2026-0001", got["html"])
        self.assertNotIn("business", got)
        pdf = self.c.request("GET", f"/ui/api/invoices/{doc['id']}/pdf")
        self.assertEqual(pdf.content_type, "application/pdf")
        self.assertIn("attachment", pdf.headers["Content-Disposition"])
        self.assertIn("2026-0001", PdfFile(pdf.body).text())
        listed = self.c.get("api/invoices", status="open")
        self.assertEqual(listed["total"], 1)
        marked = self.c.post(f"api/invoices/{doc['id']}/mark", {"status": "paid", "amount": "19"})
        self.assertEqual(marked["document"]["balance"], "100.00")
        self.assertEqual(self.c.get("api/receivables")["totals"]["EUR"]["total"], "100.00")
        revenue = self.c.get("api/revenue", group_by="client", csv="1")
        self.assertEqual(revenue["rows"][0]["group"], "Acme")
        self.assertEqual(len(revenue["files"]), 2)
        cancelled = self.c.post(f"api/invoices/{doc['id']}/mark", {"status": "cancelled"})
        self.assertEqual(cancelled["credit_note"], "CN2026-001")
        self.assertEqual(self.c.get("api/summary")["counts"]["open"], 0)

    def test_errors_are_400(self):
        r = self.c.request("POST", "/ui/api/invoices", json_body={"client": "x", "items": [{"description": "x", "price": 1}]})
        self.assertEqual(r.status, 400)
        self.assertIn("set up your business", json.loads(r.body)["error"])
        self.assertEqual(self.c.request("GET", "/ui/api/invoices/999").status, 404)
        self.assertEqual(self.c.request("GET", "/ui/api/revenue", query={"group_by": "planet"}).status, 400)
        self.assertEqual(self.c.request("POST", "/ui/api/business", body=b"[1]").status, 400)

    def test_live_server(self):
        import http.client
        with live(self.app) as url:
            conn = http.client.HTTPConnection(url[7:], timeout=5)
            conn.request("GET", "/health")
            r = conn.getresponse()
            self.assertEqual(json.loads(r.read())["module"], "invoice-desk")
            conn.close()


if __name__ == "__main__":
    unittest.main()
