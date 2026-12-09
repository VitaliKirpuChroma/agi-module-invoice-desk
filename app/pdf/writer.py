"""A PDF 1.4 writer: numbered objects, Flate streams, pages drawn on a canvas (text, lines, filled rectangles, images), document info, and the cross-reference table with exact byte offsets."""

import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .fonts import Font, StandardFont
from .images import Image

A4 = (595.28, 841.89)


class Ref:
    def __init__(self, num: int):
        self.num = num

    def __repr__(self) -> str:
        return f"{self.num} 0 R"


def pdf_string(text: str) -> str:
    try:
        raw = text.encode("latin-1")
        return "(" + raw.decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"
    except UnicodeEncodeError:
        return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"


def num(value: float) -> str:
    if isinstance(value, int):
        return str(value)
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def serialize(value: Any) -> str:
    if isinstance(value, Ref):
        return repr(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return num(value)
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "[" + " ".join(serialize(v) for v in value) + "]"
    if isinstance(value, dict):
        return "<<" + " ".join(f"/{k} {serialize(v)}" for k, v in value.items()) + ">>"
    if value is None:
        return "null"
    raise TypeError(f"cannot write {type(value).__name__} into a PDF")


class Doc:
    def __init__(self):
        self._objects: Dict[int, bytes] = {}
        self._next = 1

    def reserve(self, n: int = 1) -> List[Ref]:
        refs = [Ref(self._next + i) for i in range(n)]
        self._next += n
        return refs

    def put(self, ref: Ref, value: Any) -> Ref:
        self._objects[ref.num] = serialize(value).encode("latin-1")
        return ref

    def add(self, value: Any) -> Ref:
        return self.put(self.reserve()[0], value)

    def stream(self, ref: Optional[Ref], data: bytes, extra: Optional[dict] = None, compress: bool = True) -> Ref:
        ref = ref or self.reserve()[0]
        head = dict(extra or {})
        if compress and "Filter" not in head:
            data = zlib.compress(data, 9)
            head["Filter"] = "/FlateDecode"
        head["Length"] = len(data)
        self._objects[ref.num] = serialize(head).encode("latin-1") + b"\nstream\n" + data + b"\nendstream"
        return ref

    def build(self, root: Ref, info: Optional[Ref] = None) -> bytes:
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = {}
        size = self._next
        for n in range(1, size):
            body = self._objects.get(n)
            if body is None:
                body = b"null"
            offsets[n] = len(out)
            out += f"{n} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {size}\n".encode("ascii")
        out += b"0000000000 65535 f \n"
        for n in range(1, size):
            out += f"{offsets[n]:010d} 00000 n \n".encode("ascii")
        trailer = {"Size": size, "Root": root}
        if info is not None:
            trailer["Info"] = info
        out += b"trailer\n" + serialize(trailer).encode("latin-1") + f"\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
        return bytes(out)


class Page:
    def __init__(self, width: float, height: float):
        self.width = width
        self.height = height
        self.ops: List[bytes] = []
        self.fonts: Dict[str, Font] = {}
        self.images: Dict[str, Image] = {}

    def _op(self, text: str) -> None:
        self.ops.append(text.encode("latin-1"))

    @staticmethod
    def _rgb(color: Sequence[float]) -> str:
        return " ".join(num(round(c, 4)) for c in color)

    def text(self, x: float, y: float, text: str, font: Font, size: float, color: Sequence[float] = (0, 0, 0),
             fake_bold: bool = False) -> None:
        if not text:
            return
        key = font.key
        self.fonts[key] = font
        mode = "2 Tr 0.35 w " if fake_bold else ""
        self.ops.append(f"BT {self._rgb(color)} rg {self._rgb(color)} RG {mode}/{key} {num(size)} Tf "
                        f"{num(x)} {num(y)} Td ".encode("latin-1") + font.show(text) + b" Tj ET")

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float = 0.5,
             color: Sequence[float] = (0, 0, 0)) -> None:
        self._op(f"{self._rgb(color)} RG {num(width)} w {num(x1)} {num(y1)} m {num(x2)} {num(y2)} l S")

    def rect(self, x: float, y: float, w: float, h: float, fill: Optional[Sequence[float]] = None,
             stroke: Optional[Sequence[float]] = None, width: float = 0.5) -> None:
        parts = []
        if fill is not None:
            parts.append(f"{self._rgb(fill)} rg")
        if stroke is not None:
            parts.append(f"{self._rgb(stroke)} RG {num(width)} w")
        paint = "B" if fill is not None and stroke is not None else ("f" if fill is not None else "S")
        parts.append(f"{num(x)} {num(y)} {num(w)} {num(h)} re {paint}")
        self._op(" ".join(parts))

    def rects(self, boxes: Sequence[Tuple[float, float, float, float]], fill: Sequence[float]) -> None:
        if not boxes:
            return
        body = " ".join(f"{num(x)} {num(y)} {num(w)} {num(h)} re" for x, y, w, h in boxes)
        self._op(f"{self._rgb(fill)} rg {body} f")

    def image(self, img: Image, x: float, y: float, w: float, h: float) -> None:
        key = "Im" + str(id(img) % 100000)
        self.images[key] = img
        self._op(f"q {num(w)} 0 0 {num(h)} {num(x)} {num(y)} cm /{key} Do Q")


class Writer:
    def __init__(self, size: Tuple[float, float] = A4, title: str = "", author: str = "", subject: str = ""):
        self.size = size
        self.pages: List[Page] = []
        self.fonts: List[Font] = []
        self.info = {"Producer": "Invoice Desk", "Title": title, "Author": author, "Subject": subject}
        self._date = ""

    def font(self, font: Font) -> Font:
        if font not in self.fonts:
            self.fonts.append(font)
            font.key = f"F{len(self.fonts)}"
        return font

    def standard(self, name: str = "Helvetica") -> Font:
        for f in self.fonts:
            if isinstance(f, StandardFont) and f.name == name:
                return f
        return self.font(StandardFont(name))

    def new_page(self) -> Page:
        page = Page(*self.size)
        self.pages.append(page)
        return page

    def set_date(self, stamp: str) -> None:
        self._date = stamp

    def to_bytes(self) -> bytes:
        doc = Doc()
        catalog, pages_ref, info = doc.reserve(3)
        for font in self.fonts:
            font.ref = doc.reserve()[0]
        image_refs: Dict[int, Ref] = {}
        kids = []
        page_bodies = []
        for page in self.pages:
            content = doc.stream(None, b"\n".join(page.ops))
            page_bodies.append((page, content))
        for page, content in page_bodies:
            xobjects = {}
            for key, img in page.images.items():
                if id(img) not in image_refs:
                    image_refs[id(img)] = img.write(doc)
                xobjects[key] = image_refs[id(img)]
            resources: Dict[str, Any] = {"ProcSet": ["/PDF", "/Text", "/ImageB", "/ImageC"]}
            if page.fonts:
                resources["Font"] = {k: f.ref for k, f in page.fonts.items()}
            if xobjects:
                resources["XObject"] = xobjects
            kids.append(doc.add({"Type": "/Page", "Parent": pages_ref, "MediaBox": [0, 0, page.width, page.height],
                                 "Resources": resources, "Contents": content}))
        for font in self.fonts:
            font.objects(doc)
        doc.put(pages_ref, {"Type": "/Pages", "Kids": kids, "Count": len(kids)})
        doc.put(catalog, {"Type": "/Catalog", "Pages": pages_ref})
        meta = {k: pdf_string(v) for k, v in self.info.items() if v}
        if self._date:
            meta["CreationDate"] = pdf_string(self._date)
        doc.put(info, meta)
        return doc.build(catalog, info)
