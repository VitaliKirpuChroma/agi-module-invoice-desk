"""Test helpers: an app in a temp folder with a fixed day and a recording AGI, a desk on its own, and a minimal PDF reader that follows the xref table."""

import datetime
import re
import tempfile
import unittest
import zlib
from pathlib import Path

import main
from app.desk import Desk
from kit import RecordingAgi
from kit.testing import Client, config

HERE = Path(__file__).resolve().parent.parent
DAY = datetime.date(2026, 3, 15)


class Clock:
    def __init__(self, day=DAY):
        self.day = day

    def __call__(self):
        return self.day


class AppCase(unittest.TestCase):
    settings = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.clock = Clock()
        self.agi = RecordingAgi()
        self.cfg = config(self.root, HERE, **self.settings)
        self.app = main.build(self.cfg, agi=self.agi, today=self.clock)
        self.office = self.app.office
        self.desk = self.office.desk
        self.c = Client(self.app)

    def tearDown(self):
        self.desk.store.close()
        self.tmp.cleanup()

    def setup_business(self, **extra):
        fields = {"name": "Northwind Studio OÜ", "address": "Tartu mnt 1\n10115 Tallinn", "vat_id": "EE100000001",
                  "iban": "EE382200221020145685", "bic": "HABAEE2X", "vat_rate": "24"}
        fields.update(extra)
        return self.desk.save_business(fields)

    def invoice(self, client="Acme GmbH", items=None, **kw):
        items = items or [{"description": "Design work", "qty": 10, "unit": "h", "price": "80"}]
        detail, _, _ = self.office.create(client=client, items=items, **kw)
        return detail


def make_desk(root: Path, today=None, **settings) -> Desk:
    values = {"rounding": "line"}
    values.update(settings)
    return Desk.open(root / "db.sqlite", lambda key, default="": values.get(key) or default, root,
                     lambda *parts: root.joinpath("out", *parts), today or Clock())


class PdfFile:
    def __init__(self, data: bytes):
        self.data = data
        start = int(re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", data).group(1))
        if data[start:start + 4] != b"xref":
            raise AssertionError("startxref does not point at the xref table")
        head = re.match(rb"xref\s+0 (\d+)\s+", data[start:])
        count = int(head.group(1))
        at = start + head.end()
        self.offsets = {}
        for n in range(count):
            entry = data[at + n * 20: at + n * 20 + 20]
            if len(entry) != 20 or entry[17:18] not in (b"n", b"f"):
                raise AssertionError(f"xref entry {n} is not 20 bytes: {entry!r}")
            if entry[17:18] == b"n":
                self.offsets[n] = int(entry[:10])
        self.objects = {}
        for n, offset in self.offsets.items():
            m = re.match(rb"(\d+) 0 obj\n", data[offset:])
            if not m or int(m.group(1)) != n:
                raise AssertionError(f"object {n} is not at offset {offset}")
            end = data.index(b"\nendobj", offset)
            self.objects[n] = data[offset + m.end(): end]
        self.trailer = data[data.index(b"trailer", start):]

    def streams(self):
        for n, body in self.objects.items():
            if b"stream\n" not in body:
                continue
            head, _, rest = body.partition(b"\nstream\n")
            raw = rest[: rest.rindex(b"\nendstream")]
            length = int(re.search(rb"/Length (\d+)", head).group(1))
            if length != len(raw):
                raise AssertionError(f"object {n}: /Length {length} but the stream has {len(raw)} bytes")
            if b"/FlateDecode" in head:
                raw = zlib.decompress(raw)
            yield n, head, raw

    def text(self) -> str:
        out = []
        for _, head, raw in self.streams():
            if b"/Subtype" in head:
                continue
            for literal in re.findall(rb"\(((?:\\.|[^\\)])*)\) Tj", raw):
                out.append(re.sub(rb"\\(.)", rb"\1", literal).decode("cp1252"))
        return "\n".join(out)

    def count(self, kind: bytes) -> int:
        return sum(1 for body in self.objects.values() if re.search(rb"/Type /" + kind + rb"\b", body))
