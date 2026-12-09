"""Fonts for the PDF writer: the standard Helvetica pair measured with Adobe's AFM widths (WinAnsi text), and a TrueType file read for an embedded Identity-H CID font (any Unicode text), each able to measure, wrap and encode text."""

import json
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

WIDTHS = json.loads((Path(__file__).resolve().parent / "afm_widths.json").read_text(encoding="utf-8"))
METRICS = {"Helvetica": (718, -207, 718, (-166, -225, 1000, 931)),
           "Helvetica-Bold": (718, -207, 718, (-170, -228, 1003, 962))}


class Font:
    name = ""
    ref = None
    key = "F0"

    def width(self, text: str, size: float) -> float:
        raise NotImplementedError

    def can(self, text: str) -> bool:
        raise NotImplementedError

    def show(self, text: str) -> bytes:
        raise NotImplementedError

    def wrap(self, text: str, size: float, width: float) -> List[str]:
        out: List[str] = []
        for para in str(text or "").replace("\r\n", "\n").split("\n"):
            words = para.split(" ")
            line = ""
            for word in words:
                trial = word if not line else line + " " + word
                if self.width(trial, size) <= width:
                    line = trial
                    continue
                if line:
                    out.append(line)
                    line = ""
                while self.width(word, size) > width and len(word) > 1:
                    cut = len(word) - 1
                    while cut > 1 and self.width(word[:cut], size) > width:
                        cut -= 1
                    out.append(word[:cut])
                    word = word[cut:]
                line = word
            out.append(line)
        return out


def _escape(data: bytes) -> bytes:
    return b"(" + data.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"\\r") + b")"


class StandardFont(Font):
    def __init__(self, name: str = "Helvetica"):
        if name not in WIDTHS:
            raise ValueError(f"no widths for {name}")
        self.name = name
        self._w = WIDTHS[name]

    def can(self, text: str) -> bool:
        try:
            str(text).encode("cp1252")
            return True
        except UnicodeEncodeError:
            return False

    def encode(self, text: str) -> bytes:
        return str(text).encode("cp1252", "replace")

    def width(self, text: str, size: float) -> float:
        return sum(self._w[b] for b in self.encode(text)) * size / 1000.0

    def show(self, text: str) -> bytes:
        return _escape(self.encode(text))

    def objects(self, doc) -> None:
        doc.put(self.ref, {"Type": "/Font", "Subtype": "/Type1", "BaseFont": "/" + self.name,
                           "Encoding": "/WinAnsiEncoding"})


class TrueTypeError(ValueError):
    pass


class TrueTypeFont(Font):
    def __init__(self, path, name: str = ""):
        self.path = Path(path)
        try:
            self.data = self.path.read_bytes()
        except OSError as e:
            raise TrueTypeError(f"cannot read the font {path}: {e.strerror or e}") from None
        self.tables = self._directory()
        for need in ("head", "hhea", "hmtx", "maxp", "cmap"):
            if need not in self.tables:
                raise TrueTypeError(f"{self.path.name} is not a TrueType font this writer can embed (no {need} table)")
        if "glyf" not in self.tables:
            raise TrueTypeError(f"{self.path.name} has CFF outlines; give a TrueType (.ttf) font")
        head = self._table("head")
        self.units = struct.unpack(">H", head[18:20])[0] or 1000
        self.bbox = [self._scale(v) for v in struct.unpack(">hhhh", head[36:44])]
        hhea = self._table("hhea")
        ascent, descent = struct.unpack(">hh", hhea[4:8])
        metrics_n = struct.unpack(">H", hhea[34:36])[0]
        glyphs_n = struct.unpack(">H", self._table("maxp")[4:6])[0]
        hmtx = self._table("hmtx")
        adv = [struct.unpack(">H", hmtx[i * 4:i * 4 + 2])[0] for i in range(metrics_n)]
        self.advances = adv + [adv[-1]] * max(0, glyphs_n - metrics_n)
        self.ascent, self.descent = self._scale(ascent), self._scale(descent)
        self.cap = self.ascent
        os2 = self.tables.get("OS/2")
        if os2 and os2[1] >= 90:
            table = self._table("OS/2")
            if struct.unpack(">H", table[0:2])[0] >= 2 and len(table) >= 90:
                self.cap = self._scale(struct.unpack(">h", table[88:90])[0]) or self.ascent
        self.italic = 0
        post = self._table("post") if "post" in self.tables else b""
        if len(post) >= 8:
            whole, frac = struct.unpack(">hH", post[4:8])
            self.italic = whole + frac / 65536.0
        self.cmap = self._cmap()
        self.name = name or self._ps_name()
        self.used: Dict[int, str] = {}

    def _directory(self) -> Dict[str, Tuple[int, int]]:
        data = self.data
        if len(data) < 12:
            raise TrueTypeError(f"{self.path.name} is not a font")
        tag = data[:4]
        if tag == b"ttcf":
            raise TrueTypeError(f"{self.path.name} is a font collection (.ttc); give a single .ttf font")
        if tag not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
            raise TrueTypeError(f"{self.path.name} is not a TrueType font")
        count = struct.unpack(">H", data[4:6])[0]
        out = {}
        for i in range(count):
            rec = data[12 + i * 16: 28 + i * 16]
            name = rec[:4].decode("latin-1").strip()
            offset, length = struct.unpack(">II", rec[8:16])
            out[name] = (offset, length)
        return out

    def _table(self, name: str) -> bytes:
        offset, length = self.tables[name]
        return self.data[offset:offset + length]

    def _scale(self, value: float) -> int:
        return int(round(value * 1000.0 / self.units))

    def _cmap(self) -> Dict[int, int]:
        table = self._table("cmap")
        count = struct.unpack(">H", table[2:4])[0]
        best: Optional[Tuple[int, int]] = None
        for i in range(count):
            platform, encoding, offset = struct.unpack(">HHI", table[4 + i * 8:12 + i * 8])
            fmt = struct.unpack(">H", table[offset:offset + 2])[0]
            rank = {(3, 10, 12): 4, (0, 4, 12): 4, (3, 1, 4): 3, (0, 3, 4): 3}.get((platform, encoding, fmt), 0)
            if rank and (best is None or rank > best[0]):
                best = (rank, offset)
        if best is None:
            raise TrueTypeError(f"{self.path.name} has no Unicode character map")
        offset = best[1]
        fmt = struct.unpack(">H", table[offset:offset + 2])[0]
        out: Dict[int, int] = {}
        if fmt == 4:
            segs = struct.unpack(">H", table[offset + 6:offset + 8])[0] // 2
            p = offset + 14
            ends = struct.unpack(f">{segs}H", table[p:p + segs * 2])
            p += segs * 2 + 2
            starts = struct.unpack(f">{segs}H", table[p:p + segs * 2])
            p += segs * 2
            deltas = struct.unpack(f">{segs}h", table[p:p + segs * 2])
            p += segs * 2
            range_at = p
            ranges = struct.unpack(f">{segs}H", table[p:p + segs * 2])
            for s in range(segs):
                for code in range(starts[s], ends[s] + 1):
                    if code == 0xFFFF:
                        continue
                    if ranges[s] == 0:
                        gid = (code + deltas[s]) & 0xFFFF
                    else:
                        at = range_at + s * 2 + ranges[s] + (code - starts[s]) * 2
                        gid = struct.unpack(">H", table[at:at + 2])[0]
                        if gid:
                            gid = (gid + deltas[s]) & 0xFFFF
                    if gid:
                        out[code] = gid
        else:
            groups = struct.unpack(">I", table[offset + 12:offset + 16])[0]
            p = offset + 16
            for _ in range(groups):
                start, end, gid = struct.unpack(">III", table[p:p + 12])
                p += 12
                for code in range(start, min(end, start + 70000) + 1):
                    out[code] = gid + code - start
        return out

    def _ps_name(self) -> str:
        if "name" not in self.tables:
            return self.path.stem
        table = self._table("name")
        count, base = struct.unpack(">HH", table[2:6])
        for i in range(count):
            platform, encoding, _lang, name_id, length, offset = struct.unpack(">HHHHHH", table[6 + i * 12:18 + i * 12])
            if name_id == 6:
                raw = table[base + offset: base + offset + length]
                text = raw.decode("utf-16-be", "ignore") if platform in (0, 3) else raw.decode("latin-1")
                text = "".join(ch for ch in text if ch.isalnum() or ch in "-_")
                if text:
                    return text
        return "".join(ch for ch in self.path.stem if ch.isalnum()) or "Embedded"

    def gid(self, ch: str) -> int:
        return self.cmap.get(ord(ch), 0)

    def can(self, text: str) -> bool:
        return all(ch in " \n" or self.gid(ch) for ch in str(text))

    def width(self, text: str, size: float) -> float:
        return sum(self._scale(self.advances[self.gid(ch)]) for ch in str(text)) * size / 1000.0

    def show(self, text: str) -> bytes:
        out = []
        for ch in str(text):
            g = self.gid(ch)
            self.used.setdefault(g, ch)
            out.append(f"{g:04X}")
        return b"<" + "".join(out).encode("ascii") + b">"

    def objects(self, doc) -> None:
        descendant, descriptor, file_ref, tounicode = doc.reserve(4)
        doc.put(self.ref, {"Type": "/Font", "Subtype": "/Type0", "BaseFont": "/" + self.name,
                           "Encoding": "/Identity-H", "DescendantFonts": [descendant], "ToUnicode": tounicode})
        widths: List = []
        for g in sorted(self.used):
            widths += [g, [self._scale(self.advances[g])]]
        doc.put(descendant, {"Type": "/Font", "Subtype": "/CIDFontType2", "BaseFont": "/" + self.name,
                             "CIDSystemInfo": {"Registry": "(Adobe)", "Ordering": "(Identity)", "Supplement": 0},
                             "FontDescriptor": descriptor, "DW": 1000, "W": widths, "CIDToGIDMap": "/Identity"})
        doc.put(descriptor, {"Type": "/FontDescriptor", "FontName": "/" + self.name, "Flags": 32,
                             "FontBBox": self.bbox, "ItalicAngle": round(self.italic, 2), "Ascent": self.ascent,
                             "Descent": self.descent, "CapHeight": self.cap, "StemV": 80, "FontFile2": file_ref})
        doc.stream(file_ref, self.data, {"Length1": len(self.data)})
        doc.stream(tounicode, self._tounicode())

    def _tounicode(self) -> bytes:
        lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
                 "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
                 "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def", "1 begincodespacerange",
                 "<0000> <FFFF>", "endcodespacerange"]
        pairs = sorted(self.used.items())
        for i in range(0, len(pairs), 100):
            chunk = pairs[i:i + 100]
            lines.append(f"{len(chunk)} beginbfchar")
            for g, ch in chunk:
                units = ch.encode("utf-16-be").hex().upper()
                lines.append(f"<{g:04X}> <{units}>")
            lines.append("endbfchar")
        lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
        return "\n".join(lines).encode("ascii")


SYSTEM_FONTS = (
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("C:/Windows/Fonts/DejaVuSans.ttf", "C:/Windows/Fonts/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"),
    ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
)


def bold_sibling(path: Path) -> Optional[Path]:
    stem, suffix = path.stem, path.suffix
    for name in (stem + "bd", stem + "-Bold", stem + "Bold", stem + " Bold", stem.replace("Regular", "Bold")):
        candidate = path.with_name(name + suffix)
        if candidate != path and candidate.is_file():
            return candidate
    return None


def find_unicode_fonts(setting: str = "") -> Tuple[Optional[Path], Optional[Path]]:
    if setting:
        path = Path(setting).expanduser()
        if not path.is_file():
            raise TrueTypeError(f"the font file {setting} (setting font_path) does not exist")
        return path, bold_sibling(path)
    for regular, bold in SYSTEM_FONTS:
        if Path(regular).is_file():
            return Path(regular), Path(bold) if Path(bold).is_file() else None
    return None, None
