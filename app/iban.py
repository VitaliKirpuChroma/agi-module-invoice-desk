"""Bank identifiers: IBAN validation (length per country and the mod-97 check), BIC shape, and ISO 11649 RF creditor references made from an invoice number."""

import re

LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BR": 29,
    "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28, "EE": 20, "EG": 29,
    "ES": 24, "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28,
    "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20,
    "LB": 28, "LC": 32, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19,
    "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15, "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29,
    "RO": 24, "RS": 22, "SA": 24, "SC": 31, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "ST": 25, "SV": 28,
    "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}
SEPA = {"AD", "AT", "BE", "BG", "CH", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GB", "GI", "GR", "HR",
        "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MC", "MT", "NL", "NO", "PL", "PT", "RO", "SE", "SI",
        "SK", "SM", "VA"}
BIC = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")


def compact(text: str) -> str:
    return re.sub(r"[\s\-.]", "", str(text or "")).upper()


def _digits(text: str) -> str:
    return "".join(str(int(ch, 36)) for ch in text)


def mod97(text: str) -> int:
    return int(_digits(text)) % 97


def iban_problem(iban: str) -> str:
    value = compact(iban)
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{8,30}", value):
        return "an IBAN is a country code, two check digits and up to 30 letters and digits"
    want = LENGTHS.get(value[:2])
    if want and len(value) != want:
        return f"an IBAN from {value[:2]} has {want} characters, this one has {len(value)}"
    if mod97(value[4:] + value[:4]) != 1:
        return "its check digits do not match: a character is wrong or two are swapped"
    return ""


def valid_iban(iban: str) -> bool:
    return not iban_problem(iban)


def format_iban(iban: str) -> str:
    value = compact(iban)
    return " ".join(value[i:i + 4] for i in range(0, len(value), 4))


def valid_bic(bic: str) -> bool:
    return bool(BIC.match(compact(bic)))


def is_sepa(iban: str) -> bool:
    return compact(iban)[:2] in SEPA


def rf_reference(base: str) -> str:
    body = re.sub(r"[^A-Z0-9]", "", str(base or "").upper())[-21:]
    if not body:
        raise ValueError("a creditor reference needs letters or digits")
    check = 98 - mod97(body + "RF00")
    return f"RF{check:02d}{body}"


def valid_rf(reference: str) -> bool:
    value = compact(reference)
    if not re.fullmatch(r"RF[0-9]{2}[A-Z0-9]{1,21}", value):
        return False
    return mod97(value[4:] + value[:4]) == 1


def format_rf(reference: str) -> str:
    return format_iban(reference)
