"""What an invoice shows, worked out once for both the PDF and the HTML preview: title, parties, dates, rows, totals, VAT notes, payment details and the GiroCode payload, all formatted in the document's language."""

import datetime
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional

from . import iban as bank
from .girocode import epc_payload
from .labels import fmt_date, fmt_money, fmt_number, fmt_qty, fmt_rate, label
from .money import ZERO, dec, decimals


def hex_color(text: str, default=(0.12, 0.37, 0.75)):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(text or "").strip())
    if not m:
        return default
    v = m.group(1)
    return tuple(int(v[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _lines(text: str) -> List[str]:
    return [ln.strip() for ln in str(text or "").replace(",\n", "\n").splitlines() if ln.strip()]


def build_view(doc: Dict[str, Any], business: Dict[str, Any], accent: str = "", today: Optional[datetime.date] = None) -> dict:
    lang = doc["language"]
    cur = doc["currency"]
    places = decimals(cur)
    biz = business
    client = doc.get("client_data") or {}
    totals = doc["totals"]
    kind = doc["kind"]
    state = doc.get("state", doc["status"])
    issue = doc.get("issue_date") or (today or datetime.date.today()).isoformat()
    meta = [(label(lang, "number"), doc.get("number") or "—"), (label(lang, "date"), fmt_date(issue, lang))]
    if kind == "invoice" and doc.get("due_date"):
        meta.append((label(lang, "due"), fmt_date(doc["due_date"], lang)))
    elif kind == "invoice":
        due = datetime.date.fromisoformat(issue[:10]) + datetime.timedelta(days=int(doc.get("due_days") or 0))
        meta.append((label(lang, "due"), fmt_date(due, lang)))
    elif kind == "quote":
        due = doc.get("due_date") or (datetime.date.fromisoformat(issue[:10])
                                      + datetime.timedelta(days=int(doc.get("due_days") or 0))).isoformat()
        meta.append((label(lang, "valid_until"), fmt_date(due, lang)))
    if kind == "invoice" and doc.get("reference"):
        meta.append((label(lang, "reference"), bank.format_rf(doc["reference"])))
    standard = doc["vat_mode"] == "standard"
    any_discount = any(dec(ln["discount"]) != 0 for ln in doc["lines"])
    rows = []
    for ln, net in zip(doc["lines"], totals["lines"]):
        qty = fmt_qty(dec(ln["qty"]), lang) + (" " + ln["unit"] if ln.get("unit") else "")
        price_places = max(places, min(4, -dec(ln["price"]).normalize().as_tuple().exponent))
        rows.append({"description": ln["description"], "qty": qty,
                     "price": fmt_number(dec(ln["price"]), lang, max(0, price_places)),
                     "discount": fmt_rate(dec(ln["discount"]), lang) if dec(ln["discount"]) else "",
                     "vat": fmt_rate(dec(ln["vat_rate"]) if standard else ZERO, lang),
                     "amount": fmt_number(dec(net), lang, places)})
    sums = [(label(lang, "subtotal"), fmt_money(dec(totals["net"]), cur, lang), False)]
    for group in totals["vat_groups"]:
        if not standard:
            continue
        rate = dec(group["rate"])
        sums.append((f"{label(lang, 'vat')} {fmt_rate(rate, lang)} ({fmt_number(dec(group['net']), lang, places)})",
                     fmt_money(dec(group["vat"]), cur, lang), False))
    if not standard:
        sums.append((f"{label(lang, 'vat')} 0%", fmt_money(ZERO, cur, lang), False))
    sums.append((label(lang, "total"), fmt_money(dec(totals["gross"]), cur, lang), True))
    paid = dec(doc.get("paid") or 0)
    balance = dec(doc.get("balance") or 0) if doc.get("number") else dec(totals["gross"])
    if kind == "invoice" and paid > 0:
        sums.append((label(lang, "paid"), fmt_money(-paid, cur, lang), False))
        sums.append((label(lang, "amount_due"), fmt_money(dec(totals["gross"]) - paid, cur, lang), True))
    notes = []
    if doc["vat_mode"] == "reverse_charge":
        notes.append(label(lang, "reverse_charge"))
    elif doc["vat_mode"] == "exempt":
        notes.append(label(lang, "exempt"))
    if kind == "credit_note" and doc.get("ref_number"):
        notes.append(label(lang, "credit_for", number=doc["ref_number"], date=fmt_date(doc.get("ref_date") or issue, lang)))
    if doc.get("notes"):
        notes.append(doc["notes"])
    if kind == "invoice":
        notes.append(biz.get("terms") or label(lang, "terms", days=doc.get("due_days", 14)))
    payment = None
    qr = None
    if kind == "invoice" and biz.get("iban"):
        payment = {"rows": [(label(lang, "iban"), bank.format_iban(biz["iban"]))]}
        if biz.get("bic"):
            payment["rows"].append((label(lang, "bic"), biz["bic"]))
        if biz.get("bank"):
            payment["rows"].append(("", biz["bank"]))
        if doc.get("reference"):
            payment["rows"].append((label(lang, "reference"), bank.format_rf(doc["reference"])))
        due_now = balance if doc.get("number") else dec(totals["gross"])
        if (cur == "EUR" and state not in ("paid", "cancelled") and due_now > 0 and bank.valid_iban(biz["iban"])
                and bank.is_sepa(biz["iban"])):
            try:
                qr = epc_payload(biz.get("name", ""), biz["iban"], due_now, bic=biz.get("bic", ""),
                                 reference=doc.get("reference", ""), text=doc.get("number") or "")
            except ValueError:
                qr = None
    stamp = ""
    if state == "draft":
        stamp = label(lang, "draft")
    elif state == "paid":
        stamp = label(lang, "paid_stamp")
    elif state == "cancelled":
        stamp = label(lang, "cancelled_stamp")
    footer_bits = [biz.get("name", "")]
    if biz.get("vat_id"):
        footer_bits.append(f"{label(lang, 'vat_id')} {biz['vat_id']}")
    for key in ("reg_no", "email", "phone", "website"):
        if biz.get(key):
            footer_bits.append(str(biz[key]))
    client_lines = _lines(client.get("address", ""))
    if client.get("vat_id"):
        client_lines.append(f"{label(lang, 'vat_id')} {client['vat_id']}")
    if client.get("email"):
        client_lines.append(client["email"])
    biz_lines = _lines(biz.get("address", ""))
    if biz.get("vat_id"):
        biz_lines.append(f"{label(lang, 'vat_id')} {biz['vat_id']}")
    if biz.get("email"):
        biz_lines.append(biz["email"])
    return {
        "language": lang, "title": label(lang, kind), "stamp": stamp, "stamp_kind": state if stamp else "", "number": doc.get("number") or "",
        "logo": biz.get("logo") or "", "accent": hex_color(accent), "accent_hex": accent or "#1f5fbf",
        "from_label": label(lang, "from"), "to_label": label(lang, "bill_to"),
        "business": {"name": biz.get("name", ""), "lines": biz_lines},
        "client": {"name": client.get("name", ""), "lines": client_lines},
        "meta": meta, "show_discount": any_discount, "show_vat": standard,
        "columns": {k: label(lang, k) for k in ("description", "qty", "price", "discount", "vat", "amount")},
        "rows": rows, "sums": sums, "notes": notes, "notes_label": label(lang, "notes"),
        "payment": payment, "payment_label": label(lang, "payment"), "qr": qr, "scan_label": label(lang, "scan"),
        "footer": " · ".join(b for b in footer_bits if b) + (f" · {biz['footer']}" if biz.get("footer") else ""),
        "page_label": label(lang, "page", n="{n}", total="{total}"),
        "info": {"title": f"{label(lang, kind)} {doc.get('number') or ''}".strip(), "author": biz.get("name", ""),
                 "subject": client.get("name", "")},
    }
