"""Money with Decimal: parsing amounts, the decimals each currency has, and rounding half up the way invoices and tax offices expect."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

ZERO = Decimal("0")
HUNDRED = Decimal("100")

DECIMALS = {
    "BIF": 0, "CLP": 0, "DJF": 0, "GNF": 0, "ISK": 0, "JPY": 0, "KMF": 0, "KRW": 0, "PYG": 0,
    "RWF": 0, "UGX": 0, "VND": 0, "VUV": 0, "XAF": 0, "XOF": 0, "XPF": 0, "HUF": 2,
    "BHD": 3, "IQD": 3, "JOD": 3, "KWD": 3, "LYD": 3, "OMR": 3, "TND": 3,
}


def decimals(currency: str) -> int:
    return DECIMALS.get((currency or "").upper(), 2)


def quantum(places: int) -> Decimal:
    return Decimal(1).scaleb(-places)


def round_to(value: Decimal, places: int) -> Decimal:
    return value.quantize(quantum(places), rounding=ROUND_HALF_UP)


def round_money(value: Decimal, currency: str) -> Decimal:
    return round_to(value, decimals(currency))


def dec(value: Any, what: str = "amount") -> Decimal:
    if isinstance(value, Decimal):
        out = value
    elif isinstance(value, bool) or value is None:
        raise ValueError(f"{what} must be a number")
    elif isinstance(value, int):
        out = Decimal(value)
    elif isinstance(value, float):
        out = Decimal(repr(value))
    else:
        text = str(value).strip().replace(" ", "").replace(" ", "")
        if "," in text and "." in text:
            text = text.replace(",", "") if text.rfind(".") > text.rfind(",") else text.replace(".", "").replace(",", ".")
        elif "," in text:
            text = text.replace(",", ".")
        try:
            out = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"{what} must be a number (got '{value}')") from None
    if not out.is_finite():
        raise ValueError(f"{what} must be a finite number")
    return out


def plain(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def fixed(value: Decimal, currency: str) -> str:
    return format(round_money(value, currency), "f")
