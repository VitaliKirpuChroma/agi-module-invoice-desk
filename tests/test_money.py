"""Money and VAT: parsing, currency decimals, line and total rounding, discounts, VAT by rate, reverse charge and exempt, and the number formats of each language."""

import unittest
from decimal import Decimal as D

from app.calc import Line, compute
from app.labels import fmt_date, fmt_money, fmt_number
from app.money import dec, decimals, round_money


def line(price, qty=1, rate="24", discount="0", text="x"):
    return Line(text, D(str(qty)), D(str(price)), "", D(discount), D(rate))


class MoneyTest(unittest.TestCase):
    def test_parse_forms(self):
        self.assertEqual(dec("1,5"), D("1.5"))
        self.assertEqual(dec("1.234,56"), D("1234.56"))
        self.assertEqual(dec("1,234.56"), D("1234.56"))
        self.assertEqual(dec(0.1), D("0.1"))
        with self.assertRaises(ValueError):
            dec("ten")
        with self.assertRaises(ValueError):
            dec("NaN")

    def test_currency_decimals_and_half_up(self):
        self.assertEqual(decimals("JPY"), 0)
        self.assertEqual(decimals("KWD"), 3)
        self.assertEqual(decimals("eur"), 2)
        self.assertEqual(round_money(D("2.675"), "EUR"), D("2.68"))
        self.assertEqual(round_money(D("2.5"), "JPY"), D("3"))
        self.assertEqual(round_money(D("-2.675"), "EUR"), D("-2.68"))


class VatTest(unittest.TestCase):
    def test_line_rounding_sums_rounded_lines(self):
        lines = [line("0.015", 1, "20") for _ in range(3)]
        t = compute(lines, "EUR", "line")
        self.assertEqual(t.line_nets, [D("0.02")] * 3)
        self.assertEqual(t.net, D("0.06"))
        self.assertEqual(t.vat, D("0.00"))
        self.assertEqual(t.gross, D("0.06"))

    def test_total_rounding_rounds_once_per_rate(self):
        lines = [line("0.015", 1, "20") for _ in range(3)]
        t = compute(lines, "EUR", "total")
        self.assertEqual(t.net, D("0.05"))
        self.assertEqual(t.vat, D("0.01"))
        self.assertEqual(t.gross, D("0.06"))

    def test_rounding_modes_differ_on_vat(self):
        lines = [line("1.05", 1, "19") for _ in range(10)]
        self.assertEqual(compute(lines, "EUR", "line").vat, D("2.00"))
        self.assertEqual(compute(lines, "EUR", "total").vat, D("2.00"))
        lines = [line("0.10", 1, "15") for _ in range(10)]
        self.assertEqual(compute(lines, "EUR", "line").vat, D("0.20"))
        self.assertEqual(compute(lines, "EUR", "total").vat, D("0.15"))

    def test_groups_by_rate_with_discount(self):
        t = compute([line("100", 3, "24", "10"), line("19.90", 2, "9"), line("50", 1, "24")], "EUR")
        self.assertEqual([g.rate for g in t.groups], [D("24"), D("9")])
        self.assertEqual(t.groups[0].net, D("320.00"))
        self.assertEqual(t.groups[0].vat, D("76.80"))
        self.assertEqual(t.groups[1].net, D("39.80"))
        self.assertEqual(t.groups[1].vat, D("3.58"))
        self.assertEqual(t.gross, D("440.18"))
        self.assertEqual(t.gross, t.net + t.vat)

    def test_reverse_charge_and_exempt_zero_the_vat(self):
        for mode in ("reverse_charge", "exempt"):
            t = compute([line("100", 1, "24"), line("10", 1, "9")], "EUR", "line", mode)
            self.assertEqual(t.vat, D("0"))
            self.assertEqual([g.rate for g in t.groups], [D("0")])
            self.assertEqual(t.gross, D("110.00"))

    def test_zero_decimal_currency(self):
        t = compute([line("1234.5", 1, "10")], "JPY")
        self.assertEqual(t.net, D("1235"))
        self.assertEqual(t.vat, D("124"))

    def test_line_validation(self):
        with self.assertRaises(ValueError):
            Line.parse({"description": "", "price": 1})
        with self.assertRaises(ValueError):
            Line.parse({"description": "x"})
        with self.assertRaises(ValueError):
            Line.parse({"description": "x", "price": 1, "discount": 120})
        parsed = Line.parse({"description": "x", "price": "9,99"}, D("20"))
        self.assertEqual((parsed.qty, parsed.price, parsed.vat_rate), (D("1"), D("9.99"), D("20")))


class FormatTest(unittest.TestCase):
    def test_numbers_per_language(self):
        self.assertEqual(fmt_number(D("1234567.5"), "en"), "1,234,567.50")
        self.assertEqual(fmt_number(D("1234567.5"), "de"), "1.234.567,50")
        self.assertEqual(fmt_number(D("1234567.5"), "fr"), "1 234 567,50")
        self.assertEqual(fmt_number(D("-0.5"), "en"), "-0.50")
        self.assertEqual(fmt_money(D("12"), "JPY", "en"), "12 JPY")

    def test_dates_per_language(self):
        self.assertEqual(fmt_date("2026-03-05", "en"), "5 Mar 2026")
        self.assertEqual(fmt_date("2026-03-05", "de"), "05.03.2026")
        self.assertEqual(fmt_date("2026-03-05", "es"), "05/03/2026")


if __name__ == "__main__":
    unittest.main()
