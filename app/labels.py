"""The words on an invoice in English, German, French, Spanish and Estonian, and how each language writes dates and amounts."""

import datetime
from decimal import Decimal

from .money import decimals, round_money

LANGUAGES = ("en", "de", "fr", "es", "et")

LABELS = {
    "en": {
        "invoice": "Invoice", "quote": "Quote", "credit_note": "Credit note", "draft": "DRAFT", "number": "Number",
        "date": "Date", "due": "Due date", "valid_until": "Valid until", "bill_to": "Bill to", "from": "From",
        "description": "Description", "qty": "Qty", "price": "Unit price", "discount": "Disc.", "vat": "VAT",
        "amount": "Amount", "subtotal": "Subtotal", "total": "Total", "paid": "Paid", "amount_due": "Amount due",
        "payment": "Payment details", "iban": "IBAN", "bic": "BIC", "reference": "Reference",
        "scan": "Scan to pay", "notes": "Notes", "page": "Page {n} of {total}", "vat_id": "VAT ID",
        "credit_for": "Credit note for invoice {number} of {date}.", "net": "Net",
        "reverse_charge": "Reverse charge: VAT is to be accounted for by the recipient (Article 196, Directive 2006/112/EC).",
        "exempt": "VAT exempt supply.", "terms": "Payment terms: {days} days net.", "paid_stamp": "PAID",
        "cancelled_stamp": "CANCELLED", "vat_summary": "VAT summary", "rate": "Rate",
    },
    "de": {
        "invoice": "Rechnung", "quote": "Angebot", "credit_note": "Gutschrift", "draft": "ENTWURF", "number": "Nummer",
        "date": "Datum", "due": "Fällig am", "valid_until": "Gültig bis", "bill_to": "Rechnung an", "from": "Von",
        "description": "Beschreibung", "qty": "Menge", "price": "Einzelpreis", "discount": "Rabatt", "vat": "USt.",
        "amount": "Betrag", "subtotal": "Zwischensumme", "total": "Gesamt", "paid": "Bezahlt",
        "amount_due": "Offener Betrag", "payment": "Zahlungsinformationen", "iban": "IBAN", "bic": "BIC",
        "reference": "Verwendungszweck", "scan": "Zum Bezahlen scannen", "notes": "Hinweise",
        "page": "Seite {n} von {total}", "vat_id": "USt-IdNr.",
        "credit_for": "Gutschrift zur Rechnung {number} vom {date}.", "net": "Netto",
        "reverse_charge": "Steuerschuldnerschaft des Leistungsempfängers (Reverse Charge, Art. 196 MwStSystRL).",
        "exempt": "Steuerfreie Leistung.", "terms": "Zahlbar innerhalb von {days} Tagen ohne Abzug.",
        "paid_stamp": "BEZAHLT", "cancelled_stamp": "STORNIERT", "vat_summary": "USt.-Übersicht", "rate": "Satz",
    },
    "fr": {
        "invoice": "Facture", "quote": "Devis", "credit_note": "Avoir", "draft": "BROUILLON", "number": "Numéro",
        "date": "Date", "due": "Échéance", "valid_until": "Valable jusqu'au", "bill_to": "Facturé à", "from": "De",
        "description": "Description", "qty": "Qté", "price": "Prix unitaire", "discount": "Remise", "vat": "TVA",
        "amount": "Montant", "subtotal": "Sous-total", "total": "Total", "paid": "Payé", "amount_due": "Reste à payer",
        "payment": "Informations de paiement", "iban": "IBAN", "bic": "BIC", "reference": "Référence",
        "scan": "Scanner pour payer", "notes": "Notes", "page": "Page {n} sur {total}", "vat_id": "N° TVA",
        "credit_for": "Avoir sur la facture {number} du {date}.", "net": "HT",
        "reverse_charge": "Autoliquidation : TVA due par le preneur (article 196 de la directive 2006/112/CE).",
        "exempt": "TVA non applicable.", "terms": "Paiement à {days} jours.", "paid_stamp": "PAYÉ",
        "cancelled_stamp": "ANNULÉ", "vat_summary": "Récapitulatif TVA", "rate": "Taux",
    },
    "es": {
        "invoice": "Factura", "quote": "Presupuesto", "credit_note": "Factura rectificativa", "draft": "BORRADOR",
        "number": "Número", "date": "Fecha", "due": "Vencimiento", "valid_until": "Válido hasta",
        "bill_to": "Facturar a", "from": "De", "description": "Descripción", "qty": "Cant.", "price": "Precio unit.",
        "discount": "Dto.", "vat": "IVA", "amount": "Importe", "subtotal": "Subtotal", "total": "Total",
        "paid": "Pagado", "amount_due": "Importe pendiente", "payment": "Datos de pago", "iban": "IBAN", "bic": "BIC",
        "reference": "Referencia", "scan": "Escanee para pagar", "notes": "Notas", "page": "Página {n} de {total}",
        "vat_id": "NIF-IVA", "credit_for": "Rectifica la factura {number} del {date}.", "net": "Base",
        "reverse_charge": "Inversión del sujeto pasivo (art. 196 de la Directiva 2006/112/CE).",
        "exempt": "Operación exenta de IVA.", "terms": "Pago a {days} días.", "paid_stamp": "PAGADA",
        "cancelled_stamp": "ANULADA", "vat_summary": "Resumen de IVA", "rate": "Tipo",
    },
    "et": {
        "invoice": "Arve", "quote": "Hinnapakkumine", "credit_note": "Kreeditarve", "draft": "MUSTAND",
        "number": "Number", "date": "Kuupäev", "due": "Maksetähtaeg", "valid_until": "Kehtib kuni",
        "bill_to": "Maksja", "from": "Müüja", "description": "Kirjeldus", "qty": "Kogus", "price": "Ühiku hind",
        "discount": "Allah.", "vat": "KM", "amount": "Summa", "subtotal": "Vahesumma", "total": "Kokku",
        "paid": "Tasutud", "amount_due": "Tasuda", "payment": "Makseandmed", "iban": "IBAN", "bic": "BIC",
        "reference": "Viitenumber", "scan": "Skanni ja maksa", "notes": "Märkused", "page": "Lk {n} / {total}",
        "vat_id": "KMKR", "credit_for": "Kreeditarve arvele {number} ({date}).", "net": "Neto",
        "reverse_charge": "Pöördmaksustamine: käibemaksu tasub saaja (direktiivi 2006/112/EÜ art 196).",
        "exempt": "Käibemaksust vabastatud.", "terms": "Maksetähtaeg {days} päeva.", "paid_stamp": "TASUTUD",
        "cancelled_stamp": "TÜHISTATUD", "vat_summary": "Käibemaks määrade kaupa", "rate": "Määr",
    },
}
SEPARATORS = {"en": (",", "."), "de": (".", ","), "fr": (" ", ","), "es": (".", ","), "et": (" ", ",")}
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def lang(code: str) -> str:
    code = (code or "en").lower()[:2]
    return code if code in LABELS else "en"


def label(language: str, key: str, **values) -> str:
    text = LABELS[lang(language)].get(key) or LABELS["en"][key]
    return text.format(**values) if values else text


def fmt_date(value, language: str) -> str:
    if not value:
        return ""
    day = value if isinstance(value, datetime.date) else datetime.date.fromisoformat(str(value)[:10])
    code = lang(language)
    if code == "en":
        return f"{day.day} {MONTHS[day.month - 1]} {day.year}"
    if code in ("fr", "es"):
        return day.strftime("%d/%m/%Y")
    return day.strftime("%d.%m.%Y")


def fmt_number(value: Decimal, language: str, places: int = 2) -> str:
    thousands, point = SEPARATORS[lang(language)]
    text = f"{abs(value):,.{places}f}"
    whole, _, frac = text.partition(".")
    whole = whole.replace(",", thousands)
    sign = "-" if value < 0 and any(ch not in "0.," for ch in text) else ""
    return sign + whole + (point + frac if frac else "")


def fmt_money(value: Decimal, currency: str, language: str, code: bool = True) -> str:
    amount = fmt_number(round_money(Decimal(value), currency), language, decimals(currency))
    return f"{amount} {currency}" if code else amount


def fmt_qty(value: Decimal, language: str) -> str:
    places = max(0, -Decimal(value).normalize().as_tuple().exponent)
    return fmt_number(Decimal(value), language, min(places, 4))


def fmt_rate(value: Decimal, language: str) -> str:
    return fmt_qty(value, language) + "%"
