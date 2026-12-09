"""The EPC069-12 SEPA credit transfer QR payload ("GiroCode"): beneficiary, IBAN, BIC, euro amount and an RF creditor reference, within the standard's field and size limits."""

from decimal import Decimal
from typing import Optional

from . import iban as bank
from .qr import QrCode, encode

MAX_BYTES = 331


def epc_payload(name: str, iban: str, amount: Decimal, *, bic: str = "", reference: str = "", text: str = "") -> str:
    account = bank.compact(iban)
    problem = bank.iban_problem(account)
    if problem:
        raise ValueError(f"the IBAN is not valid: {problem}")
    if not bank.is_sepa(account):
        raise ValueError("a GiroCode needs an IBAN in the SEPA area")
    if not Decimal("0.01") <= amount <= Decimal("999999999.99"):
        raise ValueError("a GiroCode amount is from 0.01 to 999999999.99 EUR")
    beneficiary = " ".join(str(name or "").split())[:70]
    if not beneficiary:
        raise ValueError("a GiroCode needs the beneficiary's name")
    structured = bank.compact(reference) if reference and bank.valid_rf(reference) else ""
    remittance = "" if structured else " ".join(str(text or reference or "").split())[:140]
    fields = ["BCD", "002", "1", "SCT", bank.compact(bic) if bic else "", beneficiary, account,
              f"EUR{amount.quantize(Decimal('0.01'))}", "", structured, remittance]
    while fields and fields[-1] == "":
        fields.pop()
    payload = "\n".join(fields)
    if len(payload.encode("utf-8")) > MAX_BYTES:
        raise ValueError("the GiroCode payload is longer than 331 bytes")
    return payload


def epc_qr(payload: str) -> Optional[QrCode]:
    return encode(payload, max_version=13)
