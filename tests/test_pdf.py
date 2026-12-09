"""The PDF writer: xref offsets and objects, stream lengths, text that appears, AFM widths and wrapping, PNG and JPEG images, embedded TrueType fonts, and whole invoices that run onto several pages."""

import struct
import unittest
import zlib
from decimal import Decimal as D
from pathlib import Path

from app.pdf import Image, ImageError, StandardFont, TrueTypeError, TrueTypeFont, Writer, find_unicode_fonts
from app.pdf.images import png_bytes, unfilter
from app.render_pdf import render_pdf
from app.view import build_view
from tests.helpers import PdfFile

FONT, _ = find_unicode_fonts("")


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def png(width, height, ctype, depth, rows, plte=b"", trns=None):
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, ctype, 0, 0, 0))
    if plte:
        out += chunk(b"PLTE", plte)
    if trns is not None:
        out += chunk(b"tRNS", trns)
    return out + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class WriterTest(unittest.TestCase):
    def test_structure_and_text(self):
        w = Writer(title="Test (1)")
        f = w.standard()
        page = w.new_page()
        page.text(50, 800, "Hello (world) \\ € äö", f, 12)
        page.rect(10, 10, 20, 20, fill=(1, 0, 0))
        page.line(0, 0, 10, 10)
        w.new_page().text(50, 800, "second", w.standard("Helvetica-Bold"), 10)
        data = w.to_bytes()
        self.assertTrue(data.startswith(b"%PDF-1.4\n"))
        pdf = PdfFile(data)
        self.assertEqual(sorted(pdf.offsets), list(range(1, len(pdf.offsets) + 1)))
        self.assertEqual(pdf.count(b"Page"), 2)
        self.assertEqual(pdf.count(b"Pages"), 1)
        self.assertIn(b"/Root 1 0 R", pdf.trailer)
        text = pdf.text()
        self.assertIn("Hello (world) \\ € äö", text)
        self.assertIn("second", text)
        self.assertIn(b"/Encoding /WinAnsiEncoding", data)
        self.assertIn(b"/Title (Test \\(1\\))", data)

    def test_afm_widths(self):
        f = StandardFont("Helvetica")
        self.assertAlmostEqual(f.width("Hello", 10), 22.78)
        self.assertAlmostEqual(StandardFont("Helvetica-Bold").width("Hello", 10), 24.45)
        self.assertAlmostEqual(f.width("€", 1000), 556)
        self.assertTrue(f.can("Grüße €"))
        self.assertFalse(f.can("Łódź"))

    def test_wrap(self):
        f = StandardFont()
        text = "The quick brown fox jumps over the lazy dog " * 3
        lines = f.wrap(text, 10, 120)
        self.assertGreater(len(lines), 3)
        for line in lines:
            self.assertLessEqual(f.width(line, 10), 120)
        self.assertEqual(" ".join(lines).split(), text.split())
        long = f.wrap("x" * 200, 10, 50)
        self.assertTrue(all(f.width(x, 10) <= 50 for x in long))
        self.assertEqual("".join(long), "x" * 200)
        self.assertEqual(f.wrap("a\nb", 10, 100), ["a", "b"])

    def test_png_filters_and_alpha(self):
        top = bytes([10, 20, 30, 40, 50, 60])
        row = bytes([15, 25, 35, 200, 10, 90])
        sub = bytes([(row[i] - (row[i - 3] if i >= 3 else 0)) & 0xFF for i in range(6)])
        up = bytes([(row[i] - top[i]) & 0xFF for i in range(6)])
        for kind, encoded in ((0, row), (1, sub), (2, up)):
            got = unfilter(bytes([0]) + top + bytes([kind]) + encoded, 2, 2, 3, 6)
            self.assertEqual(bytes(got), top + row, kind)
        with self.assertRaises(ImageError):
            unfilter(bytes([9]) + top, 2, 1, 3, 6)
        rows = bytes([0, 255, 0, 0, 255, 0, 0]) + bytes([2, 0, 0, 0, 0, 255, 0])
        img = Image.parse(png(2, 2, 2, 8, rows))
        self.assertEqual((img.width, img.height, img.colors), (2, 2, 3))
        self.assertEqual(img.data, bytes([255, 0, 0, 255, 0, 0, 255, 0, 0, 255, 255, 0]))
        rgba = Image.parse(png_bytes(1, 1, bytes([0, 0, 0, 0])))
        self.assertEqual(rgba.data, bytes([255, 255, 255]))
        half = Image.parse(png_bytes(1, 1, bytes([0, 0, 0, 128])))
        self.assertEqual(half.data, bytes([127, 127, 127]))
        pal = Image.parse(png(4, 1, 3, 2, bytes([0, 0b00011011]), plte=bytes([0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255]),
                              trns=bytes([255, 255, 255, 0])))
        self.assertEqual(pal.data, bytes([0, 0, 0, 255, 0, 0, 0, 255, 0, 255, 255, 255]))
        grey = Image.parse(png(2, 1, 0, 1, bytes([0, 0b10000000])))
        self.assertEqual((grey.colors, grey.data), (1, bytes([255, 0])))

    def test_png_paeth_and_average(self):
        top = bytes([100, 150, 200])
        second = bytes([110, 140, 210])
        avg = bytearray(3)
        for i in range(3):
            left = second[i - 1] if i >= 1 else 0
            avg[i] = (second[i] - ((left + top[i]) >> 1)) & 0xFF
        got = unfilter(bytes([0]) + top + bytes([3]) + bytes(avg), 3, 2, 1, 3)
        self.assertEqual(bytes(got), top + second)
        paeth = bytearray(3)
        from app.pdf.images import _paeth
        for i in range(3):
            a = second[i - 1] if i >= 1 else 0
            c = top[i - 1] if i >= 1 else 0
            paeth[i] = (second[i] - _paeth(a, top[i], c)) & 0xFF
        got = unfilter(bytes([0]) + top + bytes([4]) + bytes(paeth), 3, 2, 1, 3)
        self.assertEqual(bytes(got), top + second)

    def test_jpeg_header(self):
        sof = b"\xff\xc0" + struct.pack(">HBHHB", 17, 8, 30, 40, 3) + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
        data = b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + bytes(9) + sof + b"\xff\xd9"
        img = Image.parse(data)
        self.assertEqual((img.width, img.height, img.colors, img.jpeg), (40, 30, 3, True))
        w = Writer()
        w.new_page().image(img, 0, 0, 40, 30)
        out = w.to_bytes()
        self.assertIn(b"/DCTDecode", out)
        self.assertIn(data, out)
        with self.assertRaises(ImageError):
            Image.parse(b"GIF89a")

    def test_image_in_pdf(self):
        w = Writer()
        img = Image.parse(png_bytes(2, 1, bytes([255, 0, 0, 255, 0, 0, 255, 255])))
        page = w.new_page()
        page.image(img, 0, 0, 20, 10)
        page.image(img, 30, 0, 20, 10)
        pdf = PdfFile(w.to_bytes())
        images = [raw for _, head, raw in pdf.streams() if b"/Subtype /Image" in head]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0], bytes([255, 0, 0, 0, 0, 255]))

    @unittest.skipUnless(FONT, "no TrueType system font here")
    def test_truetype_cid_font(self):
        w = Writer()
        font = w.font(TrueTypeFont(FONT))
        self.assertTrue(font.can("Łódź"))
        self.assertGreater(font.width("Łódź", 10), 10)
        w.new_page().text(50, 800, "Łódź Ωμέγα", font, 12)
        data = w.to_bytes()
        pdf = PdfFile(data)
        for needle in (b"/Subtype /Type0", b"/Encoding /Identity-H", b"/CIDFontType2", b"/CIDToGIDMap /Identity",
                       b"/ToUnicode", b"/FontFile2", b"/W ["):
            self.assertIn(needle, data)
        cmap = [raw for _, head, raw in pdf.streams() if b"beginbfchar" in raw]
        self.assertEqual(len(cmap), 1)
        self.assertIn(b"<0141>", cmap[0])
        content = [raw for _, head, raw in pdf.streams() if b" Tj" in raw][0]
        gid = font.gid("Ł")
        self.assertIn(f"<{gid:04X}".encode(), content)

    def test_truetype_errors(self):
        with self.assertRaises(TrueTypeError):
            TrueTypeFont(Path(__file__))
        with self.assertRaises(TrueTypeError):
            find_unicode_fonts("Z:/nope/missing.ttf")


def sample_doc(lines=3, language="en", client="Acme GmbH", vat_mode="standard", state="issued"):
    from app.calc import Line, compute
    items = [Line(f"Item {i} with a fairly long description that will need wrapping across the column", D(2),
                  D("49.95"), "h", D(0), D(24)) for i in range(lines)]
    totals = compute(items, "EUR", "line", vat_mode)
    return {"id": 1, "kind": "invoice", "number": "2026-0001", "status": state, "state": state, "currency": "EUR",
            "language": language, "vat_mode": vat_mode, "issue_date": "2026-03-15", "due_date": "2026-03-29",
            "due_days": 14, "notes": "PO 4711", "reference": "RF3120260001",
            "client_data": {"name": client, "address": "Hauptstr. 5\nBerlin", "vat_id": "DE123456789"},
            "lines": [ln.as_dict() for ln in items], "totals": totals.as_dict(), "paid": "0",
            "balance": str(totals.gross)}


BUSINESS = {"name": "Northwind Studio OÜ", "address": "Tartu mnt 1\nTallinn", "vat_id": "EE100000001",
            "iban": "EE382200221020145685", "bic": "HABAEE2X", "email": "a@b.example"}


class InvoicePdfTest(unittest.TestCase):
    def test_single_page_invoice(self):
        data, note = render_pdf(build_view(sample_doc(), BUSINESS))
        self.assertEqual(note, "")
        pdf = PdfFile(data)
        self.assertEqual(pdf.count(b"Page"), 1)
        text = pdf.text()
        for needle in ("INVOICE", "2026-0001", "Acme GmbH", "Northwind Studio OÜ", "Total", "371.64 EUR",
                       "EE38 2200 2210 2014 5685", "RF31 2026 0001", "Page 1 of 1", "PO 4711", "Scan to pay"):
            self.assertIn(needle, text)
        rects = sum(raw.count(b" re") for _, head, raw in pdf.streams() if b"/Subtype" not in head)
        self.assertGreater(rects, 100)

    def test_many_lines_make_pages_with_numbers(self):
        data, _ = render_pdf(build_view(sample_doc(lines=60), BUSINESS))
        pdf = PdfFile(data)
        pages = pdf.count(b"Page")
        self.assertGreaterEqual(pages, 3)
        text = pdf.text()
        self.assertIn(f"Page {pages} of {pages}", text)
        self.assertEqual(text.count("Description"), pages)
        self.assertIn("Item 59", text)

    def test_german_reverse_charge(self):
        data, _ = render_pdf(build_view(sample_doc(language="de", vat_mode="reverse_charge"), BUSINESS))
        text = PdfFile(data).text()
        self.assertIn("RECHNUNG", text)
        self.assertIn("Steuerschuldnerschaft", text)
        self.assertIn("USt. 0%", text)
        self.assertIn("Seite 1 von 1", text)

    def test_paid_has_stamp_and_no_qr(self):
        view = build_view(sample_doc(state="paid"), BUSINESS)
        self.assertIsNone(view["qr"])
        self.assertIn("PAID", PdfFile(render_pdf(view)[0]).text())

    @unittest.skipUnless(FONT, "no TrueType system font here")
    def test_unicode_client_embeds_a_font(self):
        data, note = render_pdf(build_view(sample_doc(client="Łukasz Żółć"), BUSINESS))
        self.assertEqual(note, "")
        self.assertIn(b"/Identity-H", data)
        PdfFile(data)


if __name__ == "__main__":
    unittest.main()
