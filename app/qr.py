"""QR codes from scratch: byte mode at error correction level M, Reed-Solomon over GF(256), block interleaving, function patterns, the eight masks scored by the standard penalty rules, and the format and version bits."""

from typing import List, Optional, Sequence

ECC_PER_BLOCK = (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28,
                 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28)
BLOCKS = (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26,
          28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49)
FORMAT_M = 0
MAX_VERSION = 40

EXP = [0] * 512
LOG = [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return EXP[LOG[a] + LOG[b]]


def rs_generator(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        nxt = [0] * (len(poly) + 1)
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= gf_mul(coef, EXP[i])
        poly = nxt
    return poly[1:]


def rs_remainder(data: Sequence[int], degree: int) -> List[int]:
    gen = rs_generator(degree)
    rem = [0] * degree
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        for i, coef in enumerate(gen):
            rem[i] ^= gf_mul(coef, factor)
    return rem


def raw_modules(version: int) -> int:
    result = (16 * version + 128) * version + 64
    if version >= 2:
        n = version // 7 + 2
        result -= (25 * n - 10) * n - 55
        if version >= 7:
            result -= 36
    return result


def data_codewords(version: int) -> int:
    return raw_modules(version) // 8 - ECC_PER_BLOCK[version] * BLOCKS[version]


def capacity(version: int) -> int:
    header = 4 + (8 if version < 10 else 16)
    return (data_codewords(version) * 8 - header) // 8


def alignment_positions(version: int) -> List[int]:
    if version == 1:
        return []
    n = version // 7 + 2
    size = version * 4 + 17
    step = (version * 8 + n * 3 + 5) // (n * 4 - 4) * 2
    return [6] + sorted(size - 7 - i * step for i in range(n - 1))


def format_bits(mask: int) -> int:
    data = FORMAT_M << 3 | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return (data << 10 | rem) ^ 0x5412


def version_bits(version: int) -> int:
    rem = version
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return version << 12 | rem


def encode_data(data: bytes, version: int) -> List[int]:
    bits: List[int] = []

    def put(value: int, length: int) -> None:
        bits.extend((value >> i) & 1 for i in range(length - 1, -1, -1))

    put(0b0100, 4)
    put(len(data), 8 if version < 10 else 16)
    for byte in data:
        put(byte, 8)
    room = data_codewords(version) * 8
    put(0, min(4, room - len(bits)))
    put(0, (-len(bits)) % 8)
    out = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(out) < data_codewords(version):
        out.append(pad)
        pad ^= 0xEC ^ 0x11
    return out


def add_ecc(codewords: List[int], version: int) -> List[int]:
    blocks_n = BLOCKS[version]
    ecc_len = ECC_PER_BLOCK[version]
    raw = raw_modules(version) // 8
    short_n = blocks_n - raw % blocks_n
    short_len = raw // blocks_n
    blocks: List[List[int]] = []
    k = 0
    for i in range(blocks_n):
        take = short_len - ecc_len + (0 if i < short_n else 1)
        dat = codewords[k:k + take]
        k += take
        blocks.append(dat + rs_remainder(dat, ecc_len))
    out: List[int] = []
    longest = short_len - ecc_len + 1
    for i in range(longest):
        for j, block in enumerate(blocks):
            if i == longest - 1 and j < short_n:
                continue
            out.append(block[i])
    for i in range(ecc_len):
        for block in blocks:
            out.append(block[len(block) - ecc_len + i])
    return out


class QrCode:
    def __init__(self, version: int, mask: int, modules: List[List[bool]]):
        self.version = version
        self.mask = mask
        self.modules = modules
        self.size = len(modules)

    def dark(self, x: int, y: int) -> bool:
        return 0 <= x < self.size and 0 <= y < self.size and self.modules[y][x]

    def rows(self) -> List[str]:
        return ["".join("1" if c else "0" for c in row) for row in self.modules]

    def svg(self, scale: int = 4, border: int = 4) -> str:
        n = self.size + border * 2
        parts = [f"M{x + border},{y + border}h1v1h-1z" for y in range(self.size) for x in range(self.size)
                 if self.modules[y][x]]
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{n * scale}" '
                f'height="{n * scale}" shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="#fff"/>'
                f'<path d="{"".join(parts)}" fill="#000"/></svg>')


class _Builder:
    def __init__(self, version: int):
        self.version = version
        self.size = version * 4 + 17
        self.m = [[False] * self.size for _ in range(self.size)]
        self.f = [[False] * self.size for _ in range(self.size)]

    def set(self, x: int, y: int, dark: bool) -> None:
        self.m[y][x] = dark
        self.f[y][x] = True

    def function_patterns(self) -> None:
        size = self.size
        for i in range(size):
            self.set(6, i, i % 2 == 0)
            self.set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self.set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = alignment_positions(self.version)
        last = len(pos) - 1
        for i, ay in enumerate(pos):
            for j, ax in enumerate(pos):
                if (i == 0 and j == 0) or (i == 0 and j == last) or (i == last and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.set(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)
        self.draw_format(0)
        if self.version >= 7:
            bits = version_bits(self.version)
            for i in range(18):
                bit = (bits >> i) & 1 == 1
                a, b = size - 11 + i % 3, i // 3
                self.set(a, b, bit)
                self.set(b, a, bit)

    def draw_format(self, mask: int) -> None:
        bits = format_bits(mask)
        bit = lambda i: (bits >> i) & 1 == 1
        size = self.size
        for i in range(6):
            self.set(8, i, bit(i))
        self.set(8, 7, bit(6))
        self.set(8, 8, bit(7))
        self.set(7, 8, bit(8))
        for i in range(9, 15):
            self.set(14 - i, 8, bit(i))
        for i in range(8):
            self.set(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.set(8, size - 15 + i, bit(i))
        self.set(8, size - 8, True)

    def place(self, codewords: List[int]) -> None:
        i = 0
        total = len(codewords) * 8
        right = self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(self.size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = self.size - 1 - vert if upward else vert
                    if not self.f[y][x] and i < total:
                        self.m[y][x] = (codewords[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            right -= 2

    def apply_mask(self, mask: int) -> None:
        for y in range(self.size):
            for x in range(self.size):
                if not self.f[y][x] and MASKS[mask](x, y):
                    self.m[y][x] = not self.m[y][x]


MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)
FINDER_A = (True, False, True, True, True, False, True, False, False, False, False)
FINDER_B = tuple(reversed(FINDER_A))


def _line_penalty(line: Sequence[bool]) -> int:
    score = 0
    run = 1
    for i in range(1, len(line) + 1):
        if i < len(line) and line[i] == line[i - 1]:
            run += 1
            continue
        if run >= 5:
            score += 3 + run - 5
        run = 1
    padded = (False,) * 4 + tuple(line) + (False,) * 4
    for i in range(len(padded) - 10):
        window = padded[i:i + 11]
        if window == FINDER_A or window == FINDER_B:
            score += 40
    return score


def penalty(m: List[List[bool]]) -> int:
    size = len(m)
    score = 0
    for row in m:
        score += _line_penalty(row)
    for x in range(size):
        score += _line_penalty([m[y][x] for y in range(size)])
    for y in range(size - 1):
        for x in range(size - 1):
            c = m[y][x]
            if c == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(sum(row) for row in m)
    total = size * size
    k = (abs(dark * 20 - total * 10) + total - 1) // total - 1
    return score + k * 10


def choose_version(length: int, min_version: int = 1, max_version: int = MAX_VERSION) -> int:
    for version in range(max(1, min_version), max_version + 1):
        if length <= capacity(version):
            return version
    raise ValueError(f"{length} bytes do not fit a QR code of version {max_version} at level M "
                     f"(at most {capacity(max_version)})")


def encode(data, *, mask: Optional[int] = None, min_version: int = 1, max_version: int = MAX_VERSION) -> QrCode:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    version = choose_version(len(raw), min_version, max_version)
    codewords = add_ecc(encode_data(raw, version), version)
    base = _Builder(version)
    base.function_patterns()
    base.place(codewords)
    best: Optional[_Builder] = None
    best_score = 0
    for m in ([mask] if mask is not None else range(8)):
        trial = _Builder(version)
        trial.m = [row[:] for row in base.m]
        trial.f = base.f
        trial.apply_mask(m)
        trial.draw_format(m)
        score = penalty(trial.m)
        if best is None or score < best_score:
            best, best_score, chosen = trial, score, m
    return QrCode(version, chosen, best.m)
