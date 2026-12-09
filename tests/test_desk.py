"""The desk: gap-free numbering (also under concurrent creation), drafts without numbers, patterns and yearly restarts, dates in order, payments, credit notes, aging buckets, revenue, the overdue watch and the backup."""

import datetime
import json
import tempfile
import threading
import unittest
from decimal import Decimal as D
from pathlib import Path

from app.desk import DeskError, bucket_for
from app.numbering import check_pattern, format_number, scope
from tests.helpers import DAY, AppCase, Clock, make_desk


class NumberingTest(unittest.TestCase):
    def test_patterns(self):
        day = datetime.date(2026, 3, 5)
        self.assertEqual(format_number("{YYYY}-{seq:04}", day, 7), "2026-0007")
        self.assertEqual(format_number("INV/{YY}{MM}/{seq}", day, 12), "INV/2603/12")
        self.assertEqual(scope("{YYYY}-{seq:04}", day), "2026-#")
        self.assertEqual(check_pattern("{YYYY}-{seq:04}"), "")
        self.assertTrue(check_pattern("{YYYY}"))
        self.assertTrue(check_pattern("{seq}{seq}"))
        self.assertTrue(check_pattern("{seq}{FOO}"))
        self.assertTrue(check_pattern("A&{seq}"))


class DeskCase(unittest.TestCase):
    settings = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.desk = make_desk(Path(self.tmp.name), self.clock, **self.settings)
        self.desk.save_business({"name": "Me", "iban": "DE89370400440532013000", "vat_rate": "19"})

    def tearDown(self):
        self.desk.store.close()
        self.tmp.cleanup()

    def make(self, client="Acme", price="100", **kw):
        detail, _ = self.desk.create(client=client, items=[{"description": "Work", "price": price}], **kw)
        return detail


class GapFreeTest(DeskCase):
    def test_drafts_have_no_number_and_take_one_when_final(self):
        a = self.make(draft=True)
        b = self.make()
        self.assertIsNone(a["number"])
        self.assertEqual(a["status"], "draft")
        self.assertEqual(b["number"], "2026-0001")
        final = self.desk.finalise(f"#{a['id']}")
        self.assertEqual(final["number"], "2026-0002")
        self.assertEqual(final["due_date"], (DAY + datetime.timedelta(days=14)).isoformat())

    def test_concurrent_creation_is_gap_free(self):
        errors = []

        def worker(n):
            try:
                for _ in range(10):
                    self.make(client=f"Client {n}")
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        numbers = sorted(r["number"] for r in self.desk.store.rows("SELECT number FROM documents"))
        self.assertEqual(numbers, [f"2026-{i:04d}" for i in range(1, 81)])

    def test_two_desks_on_one_file_share_the_counter(self):
        other = make_desk(Path(self.tmp.name), self.clock)
        try:
            got = []

            def worker(desk):
                for _ in range(10):
                    got.append(desk.create(client="X", items=[{"description": "a", "price": 1}])[0]["number"])
            threads = [threading.Thread(target=worker, args=(d,)) for d in (self.desk, other, self.desk, other)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(sorted(got), [f"2026-{i:04d}" for i in range(1, 41)])
        finally:
            other.store.close()

    def test_failed_finalise_takes_no_number(self):
        self.make()
        with self.assertRaises(DeskError):
            self.desk.create(client="Acme", items=[{"description": "Refund", "price": "-50"}])
        self.assertEqual(self.make()["number"], "2026-0002")

    def test_yearly_restart_and_series(self):
        self.assertEqual(self.make()["number"], "2026-0001")
        self.assertEqual(self.make(kind="quote")["number"], "Q2026-001")
        self.clock.day = datetime.date(2027, 1, 2)
        self.assertEqual(self.make()["number"], "2027-0001")
        self.assertEqual(self.make()["number"], "2027-0002")

    def test_dates_must_follow_numbers(self):
        self.make()
        with self.assertRaises(DeskError) as e:
            self.make(issue_date="2026-01-01")
        self.assertIn("numbers follow dates", str(e.exception))
        self.assertEqual(self.make(issue_date="2026-04-01")["number"], "2026-0002")

    def test_final_documents_cannot_be_edited(self):
        doc = self.make()
        with self.assertRaises(DeskError):
            self.desk.create(client="Acme", items=[{"description": "x", "price": 1}], draft_id=doc["id"])

    def test_draft_edit_replaces_lines(self):
        d = self.make(draft=True)
        got, _ = self.desk.create(client="Acme", items=[{"description": "New", "price": "5", "qty": 3}], draft=True,
                                  draft_id=d["id"])
        self.assertEqual(got["id"], d["id"])
        self.assertEqual([ln["description"] for ln in got["lines"]], ["New"])
        self.assertEqual(got["totals"]["gross"], "17.85")


class PatternSettingTest(DeskCase):
    settings = {"invoice_pattern": "INV-{YY}{MM}-{seq:03}"}

    def test_custom_pattern(self):
        self.assertEqual(self.make()["number"], "INV-2603-001")
        self.clock.day = datetime.date(2026, 4, 1)
        self.assertEqual(self.make()["number"], "INV-2604-001")


class BadPatternTest(DeskCase):
    settings = {"invoice_pattern": "{YYYY}"}

    def test_bad_pattern_is_explained(self):
        with self.assertRaises(DeskError) as e:
            self.make()
        self.assertIn("invoice_pattern", str(e.exception))
        self.assertEqual(self.desk.store.value("SELECT COUNT(*) FROM documents"), 0)


class LifecycleTest(DeskCase):
    def test_partial_then_full_payment(self):
        doc = self.make(price="100")
        self.assertEqual(doc["totals"]["gross"], "119.00")
        d, ev = self.desk.mark(doc["number"], "paid", amount="19", date="2026-03-20")
        self.assertEqual((d["status"], d["balance"]), ("issued", "100.00"))
        self.assertNotIn("paid", ev)
        with self.assertRaises(DeskError):
            self.desk.mark(doc["number"], "paid", amount="100.01")
        d, ev = self.desk.mark(doc["number"], "paid")
        self.assertEqual((d["status"], d["balance"], d["paid_date"]), ("paid", "0.00", DAY.isoformat()))
        self.assertTrue(ev["paid"])
        with self.assertRaises(DeskError):
            self.desk.mark(doc["number"], "paid", amount=1)

    def test_cancel_makes_a_credit_note(self):
        doc = self.make(price="200")
        self.desk.mark(doc["number"], "paid", amount="50")
        d, ev = self.desk.mark(doc["number"], "cancelled", note="Wrong client")
        credit = ev["credit_note"]
        self.assertEqual(d["status"], "cancelled")
        self.assertEqual(credit["kind"], "credit_note")
        self.assertEqual(credit["number"], "CN2026-001")
        self.assertEqual(credit["ref_number"], doc["number"])
        self.assertEqual(credit["totals"]["gross"], "-238.00")
        self.assertEqual(credit["notes"], "Wrong client")
        self.assertEqual(d["credit_notes"], ["CN2026-001"])
        self.assertEqual(self.desk.store.value("SELECT COUNT(*) FROM documents"), 2)
        with self.assertRaises(DeskError):
            self.desk.mark(doc["number"], "cancelled")
        with self.assertRaises(DeskError):
            self.desk.mark(credit["number"], "cancelled")
        with self.assertRaises(DeskError):
            self.desk.mark(doc["number"], "paid")

    def test_cancel_draft_keeps_it_without_number(self):
        d = self.make(draft=True)
        got, ev = self.desk.mark(f"#{d['id']}", "cancelled")
        self.assertEqual((got["status"], got["number"], ev), ("cancelled", None, {}))

    def test_sent_finalises_a_draft(self):
        d = self.make(draft=True)
        got, ev = self.desk.mark(f"#{d['id']}", "sent")
        self.assertEqual((got["status"], got["number"], got["sent_date"]), ("sent", "2026-0001", DAY.isoformat()))
        self.assertTrue(ev["created"])

    def test_quote_to_invoice(self):
        q = self.make(kind="quote", price="1000")
        inv, _ = self.desk.create(from_quote=q["number"])
        self.assertEqual(inv["kind"], "invoice")
        self.assertEqual(inv["totals"]["gross"], "1190.00")
        self.assertEqual(self.desk.find(q["number"])["status"], "accepted")
        with self.assertRaises(DeskError):
            self.desk.mark(q["number"], "paid")

    def test_snapshot_keeps_old_details(self):
        doc = self.make()
        self.desk.save_business({"name": "Renamed"})
        self.desk.save_client({"name": "Acme", "address": "New street"})
        again = self.desk.detail(self.desk.find(doc["number"]))
        self.assertEqual(json.loads(again["business"])["name"], "Me")
        self.assertEqual(again["client_data"]["address"], "")

    def test_reverse_charge_from_client(self):
        self.desk.save_client({"name": "EU Co", "vat_mode": "reverse_charge", "currency": "eur"})
        d = self.make(client="EU Co")
        self.assertEqual(d["vat_mode"], "reverse_charge")
        self.assertEqual(d["totals"]["vat"], "0.00")

    def test_find_and_errors(self):
        doc = self.make()
        self.assertEqual(self.desk.find("0001")["id"], doc["id"])
        self.assertEqual(self.desk.find(f"#{doc['id']}")["id"], doc["id"])
        with self.assertRaises(DeskError):
            self.desk.find("9999-9999")
        with self.assertRaises(DeskError):
            self.desk.save_business({"iban": "DE00 1234"})
        with self.assertRaises(DeskError):
            self.desk.save_client({"email": "x@y"})


class AgingTest(DeskCase):
    def test_buckets(self):
        self.assertEqual([bucket_for(d) for d in (-3, 0, 30, 31, 60, 61, 90, 91)],
                         ["not_due", "0-30", "0-30", "31-60", "31-60", "61-90", "61-90", "90+"])

    def test_receivables(self):
        self.clock.day = datetime.date(2026, 1, 1)
        old = self.make(price="100", due_days=0)
        self.clock.day = datetime.date(2026, 2, 20)
        mid = self.make(price="200", due_days=0)
        self.clock.day = datetime.date(2026, 3, 10)
        new = self.make(price="300", due_days=30, client="Other")
        self.clock.day = datetime.date(2026, 3, 12)
        self.make(price="50")
        self.desk.mark(self.desk.find("2026-0004")["number"], "paid")
        self.desk.mark(mid["number"], "paid", amount="38", date="2026-03-01")
        got = self.desk.receivables(datetime.date(2026, 4, 5))
        by = {i["number"]: i for i in got["items"]}
        self.assertEqual(by[old["number"]]["bucket"], "90+")
        self.assertEqual(by[mid["number"]]["bucket"], "31-60")
        self.assertEqual(by[mid["number"]]["balance"], "200.00")
        self.assertEqual(by[new["number"]]["bucket"], "not_due")
        self.assertNotIn("2026-0004", by)
        self.assertEqual(got["totals"]["EUR"]["total"], "676.00")
        earlier = self.desk.receivables(datetime.date(2026, 2, 25))
        self.assertEqual([i["number"] for i in earlier["items"]], [old["number"], mid["number"]])
        self.assertEqual(earlier["items"][1]["balance"], "238.00")


class OverdueTest(AppCase):
    def test_watch_sends_once(self):
        self.setup_business()
        doc = self.invoice(due_days=10)
        self.assertEqual(self.office.check_overdue(), [])
        self.clock.day = DAY + datetime.timedelta(days=11)
        found = self.office.check_overdue()
        self.assertEqual([d["number"] for d in found], [doc["number"]])
        self.assertEqual(self.office.check_overdue(), [])
        types = self.agi.types()
        self.assertEqual(types.count("invoice_overdue"), 1)
        self.assertEqual(types.count("invoice_created"), 1)
        event = [e for e in self.agi.events if e["type"] == "invoice_overdue"][0]
        self.assertEqual(event["key"], doc["number"])
        self.assertIn("1 day overdue", event["text"])

    def test_paid_is_not_overdue_and_sends_paid(self):
        self.setup_business()
        doc = self.invoice(due_days=1)
        self.office.mark(doc["number"], "paid")
        self.clock.day = DAY + datetime.timedelta(days=5)
        self.assertEqual(self.office.check_overdue(), [])
        self.assertIn("invoice_paid", self.agi.types())

    def test_revenue_and_backup(self):
        self.setup_business()
        a = self.invoice(items=[{"description": "A", "price": "100", "vat_rate": "24"},
                                {"description": "B", "price": "10", "vat_rate": "9"}])
        b = self.invoice(client="Other", items=[{"description": "C", "price": "50"}])
        self.office.mark(b["number"], "cancelled")
        report = self.office.revenue(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31), "vat_rate")
        rows = {r["group"]: r for r in report["rows"]}
        self.assertEqual(rows["24%"]["net"], "100.00")
        self.assertEqual(rows["9%"]["vat"], "0.90")
        self.assertEqual(report["totals"]["EUR"]["gross"], "134.90")
        files = self.office.revenue_csv(report, datetime.date(2026, 1, 1), datetime.date(2026, 12, 31), "vat_rate")
        detail = Path(files[0]).read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual(detail[0].split(",")[:3], ["number", "type", "date"])
        self.assertEqual(len(detail), 1 + 2 + 1 + 1)
        path, data = self.office.export()
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        self.assertEqual(saved["format"], "invoice-desk-backup")
        self.assertEqual(len(saved["documents"]), 3)
        self.assertEqual(saved["business"]["name"], "Northwind Studio OÜ")
        self.assertTrue(a["number"])


if __name__ == "__main__":
    unittest.main()
