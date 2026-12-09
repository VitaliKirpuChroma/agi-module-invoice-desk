"""The invoice as a PDF: logo and title, the two parties, an items table that wraps descriptions and runs onto further pages with its header repeated, right-aligned totals, notes, payment details with the GiroCode drawn as rectangles, and a footer with page numbers."""

from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from .girocode import epc_qr
from .pdf import A4, Font, Image, ImageError, Page, TrueTypeError, TrueTypeFont, Writer, find_unicode_fonts

INK = (0.13, 0.14, 0.16)
MUTED = (0.45, 0.48, 0.53)
RULE = (0.86, 0.88, 0.91)
MARGIN = 48.0
BOTTOM = 64.0
W, H = A4

_logo_cache = {}


def _all_text(view: dict) -> Iterable[str]:
    yield view["title"]
    yield view["stamp"]
    yield view["footer"]
    yield view["business"]["name"]
    yield view["client"]["name"]
    yield from view["business"]["lines"]
    yield from view["client"]["lines"]
    for a, b in view["meta"]:
        yield a
        yield b
    yield from view["columns"].values()
    for row in view["rows"]:
        yield from row.values()
    for a, b, _ in view["sums"]:
        yield a
        yield b
    yield from view["notes"]
    if view["payment"]:
        for a, b in view["payment"]["rows"]:
            yield a
            yield b
    yield view["scan_label"]
    yield view["page_label"]
    yield view["from_label"]
    yield view["to_label"]


def load_logo(path: str) -> Optional[Image]:
    if not path:
        return None
    p = Path(path)
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        return None
    if key not in _logo_cache:
        try:
            _logo_cache.clear()
            _logo_cache[key] = Image.load(p)
        except ImageError:
            return None
    return _logo_cache[key]


class Fonts:
    def __init__(self, writer: Writer, view: dict, font_path: str = ""):
        self.note = ""
        self.fake_bold = False
        text = "".join(_all_text(view))
        probe = writer.standard()
        if probe.can(text):
            self.regular: Font = probe
            self.bold: Font = writer.standard("Helvetica-Bold")
            return
        try:
            regular, bold = find_unicode_fonts(font_path)
        except TrueTypeError as e:
            regular, bold, self.note = None, None, str(e)
        if regular is None:
            self.regular, self.bold = probe, writer.standard("Helvetica-Bold")
            self.note = self.note or ("some characters are not in the standard PDF fonts and no TrueType font was "
                                      "found: set font_path to a .ttf such as DejaVuSans.ttf")
            return
        try:
            self.regular = writer.font(TrueTypeFont(regular))
            if bold is not None:
                self.bold = writer.font(TrueTypeFont(bold))
            else:
                self.bold, self.fake_bold = self.regular, True
        except TrueTypeError as e:
            self.regular, self.bold = probe, writer.standard("Helvetica-Bold")
            self.note = str(e)


class Layout:
    def __init__(self, writer: Writer, fonts: Fonts, view: dict):
        self.w = writer
        self.f = fonts
        self.v = view
        self.pages: List[Page] = []
        self.page: Page = None
        self.y = 0.0
        self.accent = view["accent"]

    def text(self, x: float, y: float, s: str, size: float = 9.5, bold: bool = False, color=INK,
             align: str = "left") -> None:
        font = self.f.bold if bold else self.f.regular
        if align == "right":
            x -= font.width(s, size)
        elif align == "center":
            x -= font.width(s, size) / 2
        self.page.text(x, H - y, s, font, size, color, fake_bold=bold and self.f.fake_bold)

    def width(self, s: str, size: float, bold: bool = False) -> float:
        return (self.f.bold if bold else self.f.regular).width(s, size)

    def wrap(self, s: str, size: float, width: float, bold: bool = False) -> List[str]:
        return (self.f.bold if bold else self.f.regular).wrap(s, size, width)

    def new_page(self) -> None:
        self.page = self.w.new_page()
        self.pages.append(self.page)
        self.y = MARGIN
        if len(self.pages) > 1:
            self.text(MARGIN, self.y + 10, f"{self.v['title']} {self.v['number']}".strip(), 10, True, self.accent)
            self.y += 28

    def room(self, need: float) -> bool:
        return self.y + need <= H - BOTTOM

    def ensure(self, need: float) -> bool:
        if not self.room(need):
            self.new_page()
            return True
        return False

    def header(self) -> None:
        v = self.v
        top = MARGIN
        logo = load_logo(v["logo"])
        left_bottom = top
        if logo is not None:
            scale = min(160.0 / logo.width, 56.0 / logo.height)
            lw, lh = logo.width * scale, logo.height * scale
            self.page.image(logo, MARGIN, H - top - lh, lw, lh)
            left_bottom = top + lh
        else:
            for i, line in enumerate(self.wrap(v["business"]["name"], 15, 260, True)[:2]):
                self.text(MARGIN, top + 14 + i * 18, line, 15, True, self.accent)
            left_bottom = top + 22
        self.text(W - MARGIN, top + 20, v["title"].upper(), 22, True, self.accent, "right")
        y = top + 40
        for label, value in v["meta"]:
            self.text(W - MARGIN - 110, y, label, 8.5, False, MUTED, "right")
            self.text(W - MARGIN, y, value, 9, True, INK, "right")
            y += 13
        if v["stamp"]:
            colour = {"paid": (0.16, 0.55, 0.25), "draft": MUTED}.get(v["stamp_kind"], (0.78, 0.16, 0.16))
            size = 11
            tw = self.width(v["stamp"], size, True)
            sy = y + 6
            self.page.rect(W - MARGIN - tw - 12, H - sy - 18, tw + 12, 18, stroke=colour, width=1.2)
            self.text(W - MARGIN - 6, sy + 13, v["stamp"], size, True, colour, "right")
            y = sy + 22
        self.y = max(left_bottom, y) + 22
        col = (W - 2 * MARGIN - 24) / 2
        start = self.y
        heights = []
        for i, (label, party) in enumerate(((v["from_label"], v["business"]), (v["to_label"], v["client"]))):
            x = MARGIN + i * (col + 24)
            yy = start
            self.text(x, yy, label.upper(), 7.5, True, MUTED)
            yy += 15
            for line in self.wrap(party["name"], 11, col, True):
                self.text(x, yy, line, 11, True)
                yy += 14
            for raw in party["lines"]:
                for line in self.wrap(raw, 9, col):
                    self.text(x, yy, line, 9, False, (0.3, 0.32, 0.36))
                    yy += 12
            heights.append(yy)
        self.y = max(heights) + 18

    def columns(self) -> List[Tuple[str, str, float]]:
        v = self.v
        cols = [("qty", "right", 56), ("price", "right", 70)]
        if v["show_discount"]:
            cols.append(("discount", "right", 44))
        if v["show_vat"]:
            cols.append(("vat", "right", 40))
        cols.append(("amount", "right", 78))
        desc = W - 2 * MARGIN - sum(c[2] for c in cols)
        return [("description", "left", desc)] + cols

    def table_head(self, cols) -> None:
        tint = tuple(1 - (1 - c) * 0.12 for c in self.accent)
        self.page.rect(MARGIN, H - self.y - 20, W - 2 * MARGIN, 20, fill=tint)
        x = MARGIN
        for key, align, width in cols:
            label = self.v["columns"][key]
            if align == "right":
                self.text(x + width - 6, self.y + 13.5, label, 8, True, INK, "right")
            else:
                self.text(x + 6, self.y + 13.5, label, 8, True, INK)
            x += width
        self.y += 24

    def table(self) -> None:
        cols = self.columns()
        self.ensure(60)
        self.table_head(cols)
        for row in self.v["rows"]:
            desc = self.wrap(row["description"], 9.5, cols[0][2] - 12)
            height = 12 * len(desc) + 8
            if not self.room(height):
                self.new_page()
                self.table_head(cols)
            x = MARGIN
            for key, align, width in cols:
                if key == "description":
                    for i, line in enumerate(desc):
                        self.text(x + 6, self.y + 9 + i * 12, line, 9.5)
                else:
                    self.text(x + width - 6, self.y + 9, row[key], 9.5, key == "amount", INK, "right")
                x += width
            self.y += height
            self.page.line(MARGIN, H - self.y + 3, W - MARGIN, H - self.y + 3, 0.5, RULE)

    def sums(self) -> None:
        rows = self.v["sums"]
        need = 18 * len(rows) + 16
        self.ensure(need)
        self.y += 10
        left = W - MARGIN - 250
        for label, value, strong in rows:
            if strong:
                self.y += 4
                self.page.line(left, H - self.y, W - MARGIN, H - self.y, 0.8, self.accent)
                self.y += 5
            size = 11 if strong else 9.5
            self.text(left, self.y + 10, label, size, strong, INK if strong else MUTED)
            self.text(W - MARGIN, self.y + 10, value, size, strong, INK, "right")
            self.y += 18 if strong else 15
        self.y += 10

    def closing(self) -> None:
        v = self.v
        qr = epc_qr(v["qr"]) if v["qr"] else None
        qr_size = 92.0
        text_width = W - 2 * MARGIN - (qr_size + 24 if qr else 0)
        blocks: List[Tuple[str, List[Tuple[str, str]]]] = []
        if v["payment"]:
            blocks.append((v["payment_label"], v["payment"]["rows"]))
        lines_needed = 0
        note_lines = []
        for note in v["notes"]:
            wrapped = self.wrap(note, 8.5, text_width)
            note_lines.append(wrapped)
            lines_needed += len(wrapped)
        need = max((qr_size + 24) if qr else 0, 36 + 13 * sum(len(b[1]) for b in blocks) + 11 * min(lines_needed, 12))
        self.ensure(need)
        top = self.y
        top_page = self.page
        y = top
        for title, rows in blocks:
            self.text(MARGIN, y + 8, title.upper(), 7.5, True, MUTED)
            y += 20
            indent = max([60.0] + [self.width(label, 9) + 14 for label, _ in rows])
            for label, value in rows:
                if label:
                    self.text(MARGIN, y, label, 9, False, MUTED)
                self.text(MARGIN + indent, y, value, 9, True)
                y += 13
            y += 8
        if note_lines:
            self.text(MARGIN, y + 8, v["notes_label"].upper(), 7.5, True, MUTED)
            y += 20
            for wrapped in note_lines:
                for line in wrapped:
                    if not self.room(12):
                        self.new_page()
                        y = self.y
                    self.text(MARGIN, y, line, 8.5, False, (0.3, 0.32, 0.36))
                    y += 11
                y += 4
        if qr:
            self.draw_qr(top_page, qr, W - MARGIN - qr_size, top, qr_size)
        self.y = max(y, top + (qr_size + 20 if qr and top_page is self.page else 0))

    def draw_qr(self, page: Page, code, x: float, y: float, size: float) -> None:
        cell = size / (code.size + 8)
        page.rect(x, H - y - size, size, size, fill=(1, 1, 1), stroke=RULE, width=0.5)
        boxes = []
        for row in range(code.size):
            col = 0
            while col < code.size:
                if code.modules[row][col]:
                    start = col
                    while col < code.size and code.modules[row][col]:
                        col += 1
                    boxes.append((x + (start + 4) * cell, H - y - (row + 5) * cell, (col - start) * cell, cell))
                else:
                    col += 1
        page.rects(boxes, (0, 0, 0))
        current, self.page = self.page, page
        self.text(x + size / 2, y + size + 11, self.v["scan_label"], 7.5, False, MUTED, "center")
        self.page = current

    def footers(self) -> None:
        total = len(self.pages)
        for n, page in enumerate(self.pages, 1):
            self.page = page
            page.line(MARGIN, BOTTOM - 22, W - MARGIN, BOTTOM - 22, 0.5, RULE)
            footer = self.v["footer"]
            lines = self.wrap(footer, 7.5, W - 2 * MARGIN - 90)[:2]
            for i, line in enumerate(lines):
                self.text(MARGIN, H - BOTTOM + 34 + i * 9.5, line, 7.5, False, MUTED)
            label = self.v["page_label"].replace("{n}", str(n)).replace("{total}", str(total))
            self.text(W - MARGIN, H - BOTTOM + 34, label, 7.5, False, MUTED, "right")


def render_pdf(view: dict, font_path: str = "", created: str = "") -> Tuple[bytes, str]:
    info = view["info"]
    writer = Writer(A4, info["title"], info["author"], info["subject"])
    if created:
        writer.set_date(created)
    fonts = Fonts(writer, view, font_path)
    layout = Layout(writer, fonts, view)
    layout.new_page()
    layout.header()
    layout.table()
    layout.sums()
    layout.closing()
    layout.footers()
    return writer.to_bytes(), fonts.note
