"""QR encoder against reference module matrices and a small independent decoder, its format and version bits, IBAN and RF creditor references, and the EPC GiroCode payload."""

import unittest
from decimal import Decimal as D

from app import iban as bank
from app import qr
from app.girocode import epc_payload, epc_qr

HELLO_MASK3 = ['1fd17f', '105141', '17405d', '17555d', '174e5d', '104741', '1fd57f', '1f00', '16eb4b', 'c2fec', 'faa3',
               '15b22a', '116d85', '1665', '1fd7f0', '105caf', '174948', '175c4e', '175924', '104ef1', '1fdaa0']
LONG = ("https://www.sinnon.net/invoice-desk?ref=RF18539007547034&amount=1234.56&currency=EUR&client=acme-gmbh-berlin"
        "&x=1234567890")
LONG_MASK3 = ['1fd79288e97f', '1057b7c7c241', '1746256ab25d', '175a2d4aeb5d', '174347f79f5d', '1049b317d041',
              '1fd55555557f', '194b19ab00', '16ea53ff4b4b', '110ea5abd11f', '13e10ae3dc8b', 'e94bee25a4a', 'be42efac2c1',
              '1f865cb61ae0', '4f1bf267d60', '1d399a899316', '75f73ccf585', '13918cb39681', '1b469ddb0eea',
              '1e054ba78df0', '15f711fdcdf5', '5193912531d', '1553a558555b', '171087109d18', '19fb59fae5fb', 'd032aed3880',
              '13ef0fd64928', '1389efb9bb7e', '1343ce14d634', 'c33c4390fff', 'c7f886f0b2e', '13be352f690b',
              '13cb5cc3418d', '1808a7f9d069', '169ecbce6e3', 'f206e8a56f8', '1351a7feedf2', '126914b910', '1fda4155c352',
              '1051cf1bb31e', '174e79f6fdf7', '175a9b5a9521', '175926550f2a', '104bdc9f2861', '1fd3440763d4']


def as_hex(code):
    return ["%x" % int(row, 2) for row in code.rows()]


def decode(code):
    size = code.size
    version = (size - 17) // 4
    m = [row[:] for row in code.modules]
    bits = 0
    for i in range(6):
        bits |= m[i][8] << i
    bits |= m[7][8] << 6 | m[8][8] << 7 | m[8][7] << 8
    for i in range(9, 15):
        bits |= m[8][14 - i] << i
    fmt = bits ^ 0x5412
    level, mask = fmt >> 13, (fmt >> 10) & 7
    assert level == 0, "not level M"
    function = [[False] * size for _ in range(size)]

    def mark(x, y):
        if 0 <= x < size and 0 <= y < size:
            function[y][x] = True
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                mark(cx + dx, cy + dy)
    for i in range(size):
        mark(6, i)
        mark(i, 6)
    for i in range(9):
        mark(8, i)
        mark(i, 8)
    for i in range(8):
        mark(size - 1 - i, 8)
        mark(8, size - 1 - i)
    pos = qr.alignment_positions(version)
    last = len(pos) - 1
    for i, ay in enumerate(pos):
        for j, ax in enumerate(pos):
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    mark(ax + dx, ay + dy)
    if version >= 7:
        for i in range(18):
            mark(size - 11 + i % 3, i // 3)
            mark(i // 3, size - 11 + i % 3)
    stream = []
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not function[y][x]:
                    stream.append(int(m[y][x]) ^ int(qr.MASKS[mask](x, y)))
    total = qr.raw_modules(version) // 8
    words = [int("".join(map(str, stream[i * 8:i * 8 + 8])), 2) for i in range(total)]
    blocks_n, ecc = qr.BLOCKS[version], qr.ECC_PER_BLOCK[version]
    short_n = blocks_n - total % blocks_n
    short = total // blocks_n
    sizes = [short + (0 if b < short_n else 1) for b in range(blocks_n)]
    blocks = [[] for _ in range(blocks_n)]
    k = 0
    for i in range(max(sizes) - ecc):
        for b in range(blocks_n):
            if i < sizes[b] - ecc:
                blocks[b].append(words[k])
                k += 1
    for i in range(ecc):
        for b in range(blocks_n):
            blocks[b].append(words[k])
            k += 1
    data = []
    for block in blocks:
        for root in range(ecc):
            acc = 0
            for word in block:
                acc = qr.gf_mul(acc, qr.EXP[root]) ^ word
            assert acc == 0, "a Reed-Solomon syndrome is not zero"
        data += block[:len(block) - ecc]
    bitstr = "".join(f"{w:08b}" for w in data)
    assert bitstr[:4] == "0100", "not byte mode"
    count_bits = 8 if version < 10 else 16
    n = int(bitstr[4:4 + count_bits], 2)
    start = 4 + count_bits
    return bytes(int(bitstr[start + i * 8:start + i * 8 + 8], 2) for i in range(n))


class QrTest(unittest.TestCase):
    def test_matches_reference_matrices(self):
        self.assertEqual(as_hex(qr.encode("HELLO WORLD", mask=3)), HELLO_MASK3)
        long = qr.encode(LONG, mask=3)
        self.assertEqual(long.version, 7)
        self.assertEqual(as_hex(long), LONG_MASK3)

    def test_format_and_version_bits(self):
        known = [0b101010000010010, 0b101000100100101, 0b101111001111100, 0b101101101001011,
                 0b100010111111001, 0b100000011001110, 0b100111110010111, 0b100101010100000]
        self.assertEqual([qr.format_bits(m) for m in range(8)], known)
        self.assertEqual(qr.version_bits(7), 0x07C94)
        self.assertEqual(qr.version_bits(8), 0x085BC)

    def test_capacities_at_level_m(self):
        self.assertEqual([qr.capacity(v) for v in (1, 2, 5, 10, 13, 40)], [14, 26, 84, 213, 331, 2331])

    def test_decodes_every_mask_and_size(self):
        for text in ("a", "Grüße aus Tallinn — €", "x" * 120, "BCD\n002\n1\nSCT\n" + "y" * 300):
            for mask in (None, 0, 5, 7):
                code = qr.encode(text, mask=mask)
                self.assertEqual(decode(code), text.encode("utf-8"), (text[:10], mask))
                self.assertEqual(code.size, code.version * 4 + 17)

    def test_reed_solomon_known_vector(self):
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual(qr.rs_remainder(data, 10), [196, 35, 39, 119, 235, 215, 231, 226, 93, 23])

    def test_too_long(self):
        with self.assertRaises(ValueError):
            qr.encode("z" * 332, max_version=13)


class BankTest(unittest.TestCase):
    def test_iban(self):
        for good in ("DE89 3704 0044 0532 0130 00", "EE382200221020145685", "GB82 WEST 1234 5698 7654 32",
                     "fr14 2004 1010 0505 0001 3m02 606"):
            self.assertTrue(bank.valid_iban(good), good)
        self.assertIn("check digits", bank.iban_problem("DE89370400440532013001"))
        self.assertIn("22 characters", bank.iban_problem("DE8937040044053201300"))
        self.assertTrue(bank.iban_problem("hello"))
        self.assertEqual(bank.format_iban("de89370400440532013000"), "DE89 3704 0044 0532 0130 00")

    def test_bic(self):
        self.assertTrue(bank.valid_bic("DEUTDEFF"))
        self.assertTrue(bank.valid_bic("HABAEE2X"))
        self.assertTrue(bank.valid_bic("DEUTDEFF500"))
        self.assertFalse(bank.valid_bic("DEUT"))

    def test_rf_creditor_reference(self):
        self.assertEqual(bank.rf_reference("539007547034"), "RF18539007547034")
        self.assertEqual(bank.rf_reference("2026-0001"), "RF3120260001")
        self.assertTrue(bank.valid_rf("RF18 5390 0754 7034"))
        self.assertFalse(bank.valid_rf("RF19539007547034"))
        for n in ("A", "INV-2026/77", "Q2026-001"):
            self.assertTrue(bank.valid_rf(bank.rf_reference(n)), n)


class GiroCodeTest(unittest.TestCase):
    def test_payload(self):
        p = epc_payload("Northwind OÜ", "EE38 2200 2210 2014 5685", D("1234.5"), bic="habaee2x",
                        reference="RF18539007547034")
        self.assertEqual(p.split("\n"), ["BCD", "002", "1", "SCT", "HABAEE2X", "Northwind OÜ", "EE382200221020145685",
                                         "EUR1234.50", "", "RF18539007547034"])
        self.assertEqual(decode(epc_qr(p)).decode("utf-8"), p)

    def test_unstructured_when_not_rf(self):
        p = epc_payload("A", "DE89370400440532013000", D("1"), reference="Invoice 7")
        self.assertTrue(p.endswith("EUR1.00\n\n\nInvoice 7"))

    def test_refuses_bad_input(self):
        with self.assertRaises(ValueError):
            epc_payload("A", "DE89370400440532013001", D("1"))
        with self.assertRaises(ValueError):
            epc_payload("A", "DE89370400440532013000", D("0"))
        with self.assertRaises(ValueError):
            epc_payload("A", "BR1800360305000010009795493C1", D("5"))


if __name__ == "__main__":
    unittest.main()
