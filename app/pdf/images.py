"""Images for the PDF writer: JPEG passed through as DCTDecode after reading its frame header, and PNG decoded with zlib and the five row filters (grey, RGB, palette, any alpha flattened onto white) and stored as Flate RGB or grey."""

import struct
import zlib
from pathlib import Path
from typing import Optional


class ImageError(ValueError):
    pass


class Image:
    def __init__(self, width: int, height: int, colors: int, data: bytes, jpeg: bool = False,
                 adobe_cmyk: bool = False):
        self.width = width
        self.height = height
        self.colors = colors
        self.data = data
        self.jpeg = jpeg
        self.adobe_cmyk = adobe_cmyk

    @classmethod
    def load(cls, path) -> "Image":
        try:
            data = Path(path).read_bytes()
        except OSError as e:
            raise ImageError(f"cannot read the image {path}: {e.strerror or e}") from None
        return cls.parse(data)

    @classmethod
    def parse(cls, data: bytes) -> "Image":
        if data[:2] == b"\xff\xd8":
            return read_jpeg(data)
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return read_png(data)
        raise ImageError("the logo must be a PNG or JPEG image")

    def write(self, doc):
        space = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[self.colors]
        head = {"Type": "/XObject", "Subtype": "/Image", "Width": self.width, "Height": self.height,
                "ColorSpace": space, "BitsPerComponent": 8}
        if self.jpeg:
            head["Filter"] = "/DCTDecode"
            if self.adobe_cmyk:
                head["Decode"] = [1, 0, 1, 0, 1, 0, 1, 0]
            return doc.stream(None, self.data, head, compress=False)
        return doc.stream(None, self.data, head)


def read_jpeg(data: bytes) -> Image:
    i = 2
    adobe = False
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            raise ImageError("the JPEG is damaged")
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xEE and data[i + 4:i + 9] == b"Adobe":
            adobe = True
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            colors = data[i + 9]
            if colors not in (1, 3, 4):
                raise ImageError(f"a JPEG with {colors} colour components is not supported")
            if width == 0 or height == 0:
                raise ImageError("the JPEG has no size")
            return Image(width, height, colors, data, jpeg=True, adobe_cmyk=adobe and colors == 4)
        i += 2 + length
    raise ImageError("the JPEG has no frame header")


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def unfilter(raw: bytes, width: int, height: int, bpp: int, row_bytes: int) -> bytearray:
    out = bytearray(row_bytes * height)
    prev = bytearray(row_bytes)
    p = 0
    for y in range(height):
        if p >= len(raw):
            raise ImageError("the PNG data is short")
        kind = raw[p]
        line = bytearray(raw[p + 1:p + 1 + row_bytes])
        p += 1 + row_bytes
        if len(line) < row_bytes:
            raise ImageError("the PNG data is short")
        if kind == 1:
            for x in range(bpp, row_bytes):
                line[x] = (line[x] + line[x - bpp]) & 0xFF
        elif kind == 2:
            for x in range(row_bytes):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif kind == 3:
            for x in range(row_bytes):
                left = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif kind == 4:
            for x in range(row_bytes):
                left = line[x - bpp] if x >= bpp else 0
                upleft = prev[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + _paeth(left, prev[x], upleft)) & 0xFF
        elif kind != 0:
            raise ImageError(f"the PNG uses an unknown row filter {kind}")
        out[y * row_bytes:(y + 1) * row_bytes] = line
        prev = line
    return out


def _samples(row: bytes, depth: int, count: int):
    if depth == 8:
        return list(row[:count])
    if depth == 16:
        return [row[i * 2] for i in range(count)]
    per = 8 // depth
    mask = (1 << depth) - 1
    out = []
    for i in range(count):
        byte = row[i // per]
        shift = 8 - depth * (i % per + 1)
        out.append((byte >> shift) & mask)
    return out


def read_png(data: bytes) -> Image:
    p = 8
    width = height = depth = ctype = interlace = None
    palette = b""
    trns: Optional[bytes] = None
    idat = bytearray()
    while p + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[p:p + 8])
        body = data[p + 8:p + 8 + length]
        p += 12 + length
        if kind == b"IHDR":
            width, height, depth, ctype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
    if width is None:
        raise ImageError("the PNG has no header")
    if interlace:
        raise ImageError("interlaced PNGs are not supported: save the logo again without interlacing")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if channels is None or depth not in (1, 2, 4, 8, 16):
        raise ImageError("the PNG has a colour type this writer does not read")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        raise ImageError("the PNG data is damaged") from None
    bits = channels * depth
    row_bytes = (width * bits + 7) // 8
    bpp = max(1, bits // 8)
    pixels = unfilter(raw, width, height, bpp, row_bytes)
    grey = ctype in (0, 4)
    out = bytearray()
    scale = 255 // ((1 << depth) - 1) if depth < 8 else 1
    grey_key = None
    if ctype == 0 and trns is not None and len(trns) >= 2:
        grey_key = struct.unpack(">H", trns[:2])[0] >> (8 if depth == 16 else 0)
    for y in range(height):
        row = pixels[y * row_bytes:(y + 1) * row_bytes]
        samples = _samples(row, depth, width * channels)
        for x in range(width):
            s = samples[x * channels:(x + 1) * channels]
            alpha = 255
            if ctype == 3:
                idx = s[0]
                r, g, b = palette[idx * 3:idx * 3 + 3] if idx * 3 + 3 <= len(palette) else (0, 0, 0)
                if trns is not None and idx < len(trns):
                    alpha = trns[idx]
                rgb = (r, g, b)
            elif ctype == 0:
                v = s[0] * scale
                if grey_key is not None and s[0] == grey_key:
                    alpha = 0
                rgb = (v, v, v)
            elif ctype == 4:
                rgb = (s[0], s[0], s[0])
                alpha = s[1]
            elif ctype == 2:
                rgb = (s[0], s[1], s[2])
            else:
                rgb = (s[0], s[1], s[2])
                alpha = s[3]
            if alpha != 255:
                rgb = tuple((c * alpha + 255 * (255 - alpha)) // 255 for c in rgb)
            if grey:
                out.append(rgb[0])
            else:
                out += bytes(rgb)
    return Image(width, height, 1 if grey else 3, bytes(out))


def png_bytes(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
