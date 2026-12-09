"""Every tool over MCP, a happy path and a bad input each, the tool checks, and the events they send."""

import json
import unittest
from pathlib import Path

from kit.testing import tool_problems
from tests.helpers import AppCase, PdfFile

NAMES = ["create_invoice", "list_invoices", "get_invoice", "mark_invoice", "save_client", "list_clients",
         "setup_business", "get_receivables", "get_revenue_report", "export_data"]


class ToolsTest(AppCase):
    def business(self):
        return self.c.text("setup_business", {"name": "Northwind Studio OÜ", "address": "Tartu mnt 1\nTallinn",
                                              "iban": "EE38 2200 2210 2014 5685", "bic": "HABAEE2X", "vat_rate": 24})

    def test_list_and_checks(self):
        names = [t["name"] for t in self.c.rpc("tools/list")["tools"]]
        self.assertEqual(names, NAMES)
        self.assertEqual(tool_problems(self.app), [])
        self.assertLess(len(json.dumps(self.app.tools.definitions())), 14000)
        read_only = {t["name"] for t in self.c.rpc("tools/list")["tools"] if t["annotations"]["readOnlyHint"]}
        self.assertEqual(read_only, {"list_invoices", "get_invoice", "list_clients", "get_receivables", "get_revenue_report"})

    def test_setup_business(self):
        self.assertIn("No business profile yet", self.c.text("setup_business"))
        text = self.business()
        self.assertIn("EE38 2200 2210 2014 5685", text)
        self.assertIn("IBAN", self.c.error("setup_business", {"iban": "EE38 2200 2210 2014 5686"}))
        self.assertIn("language", self.c.error("setup_business", {"language": "xx"}))
        self.assertIn("no logo file", self.c.error("setup_business", {"logo": "Z:/missing.png"}))

    def test_create_invoice_needs_business_then_works(self):
        self.assertIn("setup_business", self.c.error("create_invoice", {"client": "Acme", "items": [
            {"description": "x", "price": 1}]}))
        self.business()
        res = self.c.call("create_invoice", {"client": "Acme GmbH", "items": [
            {"description": "Design", "qty": 10, "unit": "h", "price": 80},
            {"description": "Book", "price": 20, "vat_rate": 9}], "notes": "PO 4711"})
        self.assertFalse(res.get("isError"))
        text = res["content"][0]["text"]
        self.assertIn("Invoice 2026-0001 for Acme GmbH", text)
        self.assertIn("1,013.80 EUR", text)
        self.assertIn("Added a new client", text)
        path = [line[5:] for line in text.splitlines() if line.startswith("PDF: ")][0]
        pdf = PdfFile(Path(path).read_bytes())
        self.assertIn("2026-0001", pdf.text())
        self.assertEqual(self.agi.types(), ["invoice_created"])
        self.assertEqual(self.agi.events[0]["key"], "2026-0001")

    def test_create_invoice_bad_inputs(self):
        self.business()
        self.assertIn("price", self.c.error("create_invoice", {"client": "A", "items": [{"description": "x"}]}))
        self.assertIn("give items", self.c.error("create_invoice", {"client": "A"}))
        self.assertIn("discount", self.c.error("create_invoice", {"client": "A", "items": [
            {"description": "x", "price": 1, "discount": 150}]}))
        self.assertIn("issue_date", self.c.error("create_invoice", {"client": "A", "issue_date": "soon", "items": [
            {"description": "x", "price": 1}]}))
        self.assertEqual(self.agi.events, [])

    def test_draft_quote_and_list(self):
        self.business()
        draft = self.c.call("create_invoice", {"client": "Acme", "items": [{"description": "x", "price": 5}], "draft": True})
        self.assertIn("draft #1", draft["content"][0]["text"])
        self.c.text("create_invoice", {"client": "Acme", "kind": "quote", "items": [{"description": "Site", "price": 1000}]})
        listed = self.c.text("list_invoices")
        self.assertIn("draft #1", listed)
        self.assertIn("Q2026-001", listed)
        self.assertIn("1 document", self.c.text("list_invoices", {"status": "draft"}))
        self.assertIn("None match", self.c.text("list_invoices", {"status": "paid"}))
        self.assertIn("must be one of", self.c.error("list_invoices", {"status": "late"}))
        final = self.c.text("mark_invoice", {"invoice": "#1", "status": "final"})
        self.assertIn("2026-0001 is final", final)
        made = self.c.text("create_invoice", {"from_quote": "Q2026-001"})
        self.assertIn("Invoice 2026-0002", made)
        self.assertIn("accepted", self.c.text("list_invoices", {"kind": "quote"}))

    def test_get_invoice(self):
        self.business()
        self.c.text("create_invoice", {"client": "Acme", "items": [{"description": "Design", "price": 100}]})
        text = self.c.text("get_invoice", {"invoice": "2026-0001", "pdf": True})
        self.assertIn("Design", text)
        self.assertIn("RF31 2026 0001", text)
        self.assertIn("no invoice", self.c.error("get_invoice", {"invoice": "2026-0099"}))

    def test_mark_invoice_payments_and_cancel(self):
        self.business()
        self.c.text("create_invoice", {"client": "Acme", "items": [{"description": "Design", "price": 100}]})
        part = self.c.text("mark_invoice", {"invoice": "2026-0001", "status": "paid", "amount": 24, "note": "bank"})
        self.assertIn("100.00 EUR still open", part)
        self.assertIn("more than", self.c.error("mark_invoice", {"invoice": "2026-0001", "status": "paid", "amount": 500}))
        cancel = self.c.text("mark_invoice", {"invoice": "2026-0001", "status": "cancelled", "note": "Duplicate"})
        self.assertIn("Credit note CN2026-001", cancel)
        self.assertIn("refund it", cancel)
        self.assertIn("must be one of", self.c.error("mark_invoice", {"invoice": "2026-0001", "status": "lost"}))
        self.assertIn("already cancelled", self.c.error("mark_invoice", {"invoice": "2026-0001", "status": "cancelled"}))
        self.c.text("create_invoice", {"client": "Acme", "items": [{"description": "Again", "price": 10}]})
        self.c.text("mark_invoice", {"invoice": "2026-0002", "status": "sent"})
        paid = self.c.text("mark_invoice", {"invoice": "2026-0002", "status": "paid"})
        self.assertIn("paid in full", paid)
        self.assertEqual(self.agi.types().count("invoice_paid"), 1)
        self.assertEqual(self.agi.types().count("invoice_created"), 3)

    def test_clients(self):
        self.assertIn("No clients yet", self.c.text("list_clients"))
        text = self.c.text("save_client", {"name": "EU Co", "vat_id": "DE123456789", "vat_mode": "reverse_charge",
                                           "language": "de"})
        self.assertIn("Added client #1", text)
        self.assertIn("Updated client #1", self.c.text("save_client", {"id": 1, "email": "ap@eu.example"}))
        self.assertIn("ap@eu.example", self.c.text("list_clients", {"query": "EU"}))
        self.assertIn("no client #9", self.c.error("save_client", {"id": 9, "email": "x"}))
        self.assertIn("must be one of", self.c.error("save_client", {"name": "X", "vat_mode": "none"}))
        self.business()
        made = self.c.text("create_invoice", {"client": "EU Co", "items": [{"description": "x", "price": 100}]})
        self.assertIn("reverse_charge", made)
        self.assertIn("100.00 EUR", made)

    def test_receivables_report_export(self):
        self.business()
        self.assertIn("Nothing is owed", self.c.text("get_receivables"))
        self.assertIn("No final invoices", self.c.text("get_revenue_report"))
        self.c.text("create_invoice", {"client": "Acme", "items": [{"description": "x", "price": 100}], "due_days": 0})
        self.clock.day = self.clock.day.replace(month=5)
        aging = self.c.text("get_receivables")
        self.assertIn("31-60", aging)
        self.assertIn("Most overdue", aging)
        report = self.c.call("get_revenue_report", {"group_by": "client"})
        text = report["content"][0]["text"]
        self.assertIn("Acme", text)
        self.assertIn("124.00 EUR", text)
        self.assertNotIn("CSV", text)
        self.assertIn(".csv", self.c.text("export_data", {"what": "revenue_csv", "group_by": "client"}))
        self.assertIn("is before", self.c.error("get_revenue_report", {"from": "2026-05-01", "to": "2026-01-01"}))
        self.assertIn("as_of", self.c.error("get_receivables", {"as_of": "yesterday"}))
        backup = self.c.text("export_data")
        self.assertIn("1 clients, 1 documents", backup)


if __name__ == "__main__":
    unittest.main()
