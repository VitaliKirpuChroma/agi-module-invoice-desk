"""Invoice arithmetic: line amounts with discounts, VAT per rate, rounding per line or on the total, and the reverse charge and exempt modes that zero the VAT."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Sequence

from .money import HUNDRED, ZERO, dec, decimals, round_to

ROUNDINGS = ("line", "total")
VAT_MODES = ("standard", "reverse_charge", "exempt")


@dataclass
class Line:
    description: str
    qty: Decimal
    price: Decimal
    unit: str = ""
    discount: Decimal = ZERO
    vat_rate: Decimal = ZERO

    @classmethod
    def parse(cls, raw: dict, default_vat: Decimal = ZERO) -> "Line":
        text = str(raw.get("description") or "").strip()
        if not text:
            raise ValueError("every item needs a description")
        qty = dec(raw.get("qty", 1) if raw.get("qty") not in (None, "") else 1, "qty")
        price = dec(raw.get("price"), "price") if raw.get("price") not in (None, "") else None
        if price is None:
            raise ValueError(f"item '{text[:40]}' needs a price")
        discount = dec(raw.get("discount") or 0, "discount")
        rate_raw = raw.get("vat_rate")
        rate = default_vat if rate_raw in (None, "") else dec(rate_raw, "vat_rate")
        if not ZERO <= discount <= HUNDRED:
            raise ValueError(f"item '{text[:40]}': discount is a percent from 0 to 100")
        if not ZERO <= rate <= HUNDRED:
            raise ValueError(f"item '{text[:40]}': vat_rate is a percent from 0 to 100")
        if abs(qty) > Decimal("1e9") or abs(price) > Decimal("1e12"):
            raise ValueError(f"item '{text[:40]}': the quantity or price is out of range")
        return cls(text, qty, price, str(raw.get("unit") or "").strip()[:12], discount, rate)

    def raw_net(self) -> Decimal:
        return self.qty * self.price * (HUNDRED - self.discount) / HUNDRED

    def as_dict(self) -> dict:
        return {"description": self.description, "qty": str(self.qty), "unit": self.unit, "price": str(self.price),
                "discount": str(self.discount), "vat_rate": str(self.vat_rate)}


@dataclass
class VatGroup:
    rate: Decimal
    net: Decimal
    vat: Decimal

    @property
    def gross(self) -> Decimal:
        return self.net + self.vat


@dataclass
class Totals:
    currency: str
    line_nets: List[Decimal] = field(default_factory=list)
    groups: List[VatGroup] = field(default_factory=list)
    net: Decimal = ZERO
    vat: Decimal = ZERO
    gross: Decimal = ZERO

    def as_dict(self) -> dict:
        return {"currency": self.currency, "net": str(self.net), "vat": str(self.vat), "gross": str(self.gross),
                "lines": [str(x) for x in self.line_nets],
                "vat_groups": [{"rate": str(g.rate), "net": str(g.net), "vat": str(g.vat), "gross": str(g.gross)}
                               for g in self.groups]}


def effective_rate(line: Line, vat_mode: str) -> Decimal:
    return ZERO if vat_mode in ("reverse_charge", "exempt") else line.vat_rate


def compute(lines: Sequence[Line], currency: str, rounding: str = "line", vat_mode: str = "standard") -> Totals:
    places = decimals(currency)
    out = Totals(currency)
    nets: Dict[Decimal, Decimal] = {}
    vats: Dict[Decimal, Decimal] = {}
    for line in lines:
        rate = effective_rate(line, vat_mode)
        raw = line.raw_net()
        shown = round_to(raw, places)
        out.line_nets.append(shown)
        if rounding == "line":
            nets[rate] = nets.get(rate, ZERO) + shown
            vats[rate] = vats.get(rate, ZERO) + round_to(shown * rate / HUNDRED, places)
        else:
            nets[rate] = nets.get(rate, ZERO) + raw
    for rate in sorted(nets, reverse=True):
        if rounding == "line":
            net, vat = nets[rate], vats[rate]
        else:
            net = round_to(nets[rate], places)
            vat = round_to(net * rate / HUNDRED, places)
        out.groups.append(VatGroup(rate, net, vat))
    out.net = sum((g.net for g in out.groups), ZERO)
    out.vat = sum((g.vat for g in out.groups), ZERO)
    out.gross = out.net + out.vat
    return out
